"""Opt-in encrypted phone relay. The server sees only ciphertext and scoped access tokens."""

import argparse
import base64
import gzip
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
from datetime import date, datetime
from uuid import UUID

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import Field

from .models import Model, NoteDraft, Text, Time
from .progress import export, snapshot
from .store import Store, atomic, packed, tz
from .workouts import perform


class Destination(Model):
    origin: str = Field(pattern=r"^https://[a-z0-9][a-z0-9.-]*[.][a-z]{2,63}$")
    repository: str = Field(pattern=r"^[A-Za-z0-9-]+/[A-Za-z0-9_][A-Za-z0-9_.-]*$")
    owner_id: int = Field(gt=0, strict=True)
    gh_config: str = "~/.config/gh"


def destination(store):
    path = store.root / "state" / "portal-config.json"
    if not path.is_file():
        raise ValueError("Configure this store's phone relay using docs/PHONE.md")
    return Destination.model_validate_json(path.read_text())


class Note(Model):
    event: UUID
    day: date
    created: Time
    text: Text
    draft: NoteDraft | None = None


def derive(key, purpose):
    return HKDF(
        algorithm=SHA256(), length=32, salt=None, info=("observatory-v1/" + purpose).encode()
    ).derive(key)


def seal(key, label, raw):
    nonce = os.urandom(12)
    return base64.b64encode(
        nonce + AESGCM(derive(key, "data")).encrypt(nonce, raw, label.encode())
    ).decode()


def unseal(key, label, body):
    blob = base64.b64decode(body, validate=True)
    return AESGCM(derive(key, "data")).decrypt(blob[:12], blob[12:], label.encode())


def state(store, name):
    return store.root / "state" / ("portal-" + name)


def provision(store):
    with store.lock("portal"):
        for name in ["pairing.txt", "publisher"]:
            path = state(store, name)
            if not path.exists():
                atomic(path, secrets.token_hex(32).encode())
        key = bytes.fromhex(state(store, "pairing.txt").read_text())

        def fingerprint(token):
            return hashlib.sha256(token.encode()).hexdigest()

        return {
            "reader": fingerprint(derive(key, "phone").hex()),
            "publisher": fingerprint(state(store, "publisher").read_text()),
            "synthetic": store.synthetic,
        }


def bundle(store, key, data=None):
    if data is None:
        data = snapshot(store)
    if data["synthetic"] is not store.synthetic:
        raise ValueError("Snapshot environment mismatch")
    key_digest = hashlib.sha256(key).hexdigest()
    stable = packed({k: v for k, v in data.items() if k != "asOf"}).encode()
    digest = hashlib.sha256(stable).hexdigest()
    cache = state(store, "cache")
    if cache.exists():
        previous = json.loads(cache.read_text())
        if previous["digest"] == digest and previous["key"] == key_digest:
            return previous["body"]
    body = seal(key, "progress", gzip.compress(packed(data).encode()))
    if len(body) > 850000:
        raise ValueError("Snapshot size limit")
    atomic(cache, packed({"digest": digest, "key": key_digest, "body": body}).encode())
    return body


def receive(store, key, body, event):
    note = Note.model_validate_json(unseal(key, "note/" + event, body))
    if str(note.event) != event:
        raise ValueError("Mismatched note ID")
    payload = {"source": "manual", "day": note.day.isoformat(), "text": note.text}
    if note.draft:
        payload["draft"] = note.draft.model_dump(mode="json", exclude_none=True)
    return perform(store, "save_workout_note", payload, "phone/" + event, "phone")


def mirror(store, body):
    config = destination(store)

    # Use the personal GitHub CLI profile. No GitHub credential leaves this computer.
    def api(path, payload=None):
        env = dict(os.environ, GH_CONFIG_DIR=os.path.expanduser(config.gh_config), GH_HOST="github.com")
        for k in ("GH_TOKEN", "GITHUB_TOKEN"):
            env.pop(k, None)
        cmd = [shutil.which("gh") or "gh", "api", path]
        if payload:
            cmd += ["--method", "PUT", "--input", "-"]
        result = subprocess.run(
            cmd,
            input=packed(payload) if payload else None,
            capture_output=True,
            text=True,
            env=env,
            timeout=45,
            check=True,
        )
        return json.loads(result.stdout)

    base = "repos/" + config.repository
    info = api(base)
    if (
        not info["private"]
        or info["full_name"] != config.repository
        or info["owner"]["id"] != config.owner_id
        or api("user")["id"] != config.owner_id
    ):
        raise ValueError("Wrong GitHub destination")
    name = "demo.enc" if store.synthetic else "progress.enc"
    path = base + "/contents/" + name
    current = next((x for x in api(base + "/contents") if x["name"] == name), None)
    payload = {"message": "Refresh encrypted snapshot", "content": base64.b64encode(body.encode()).decode()}
    if current:
        payload["sha"] = current["sha"]
        if base64.b64decode(api(path)["content"]).decode() == body:
            return
    api(path, payload)


def cycle(store, github=True):
    with store.lock("portal", False):
        key = bytes.fromhex(state(store, "pairing.txt").read_text())
        token = state(store, "publisher").read_text()
        with httpx.Client(
            base_url=destination(store).origin,
            headers={"Authorization": "Bearer " + token},
            timeout=25,
            follow_redirects=False,
        ) as client:
            status = client.get("/api/inbox").raise_for_status().json()
            if status["synthetic"] is not store.synthetic:
                raise ValueError("Environment mismatch")
            rejected = 0
            for event in status["events"]:
                if not re.fullmatch(r"[a-f0-9-]{36}", event):
                    raise ValueError("Unexpected event")
                path = "/api/notes/" + event
                response = client.get(path)
                if response.status_code == 404:
                    continue
                try:
                    receive(store, key, response.raise_for_status().text, event)
                except (InvalidTag, ValueError):
                    rejected += 1
                    continue
                client.delete(path).raise_for_status()
            # Read once so the phone and local export reflect the same database revision.
            data = snapshot(store)
            body = bundle(store, key, data)
            digest = hashlib.sha256(body.encode()).hexdigest()
            if status["digest"] != digest:
                client.put("/api/progress", content=body).raise_for_status()
            export(store, data)
            # Limit Git history growth to one successful publication per local day.
            today = str(datetime.now(tz()).date())
            marker = state(store, "mirrored")
            if github and (not marker.exists() or marker.read_text() != today):
                mirror(store, body)
                atomic(marker, today.encode())
            if rejected:
                raise ValueError("Invalid encrypted notes pending review")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["provision", "cycle", "check", "origin"])
    parser.add_argument("--data-dir")
    args = parser.parse_args()
    store = Store(args.data_dir)
    try:
        if args.action == "origin":
            print(destination(store).origin)
        elif args.action == "provision":
            print(packed(provision(store)))
        elif args.action == "check":
            bundle(store, bytes.fromhex(state(store, "pairing.txt").read_text()))
        else:
            cycle(store)
    except Exception as exc:  # noqa: BLE001 - keep API bodies and private inputs out of logs
        raise SystemExit("Portal operation failed: " + type(exc).__name__)
