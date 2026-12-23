import contextlib
import os
import plistlib
import sqlite3
import subprocess
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path

import httpx
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .credentials import read
from .ingest import safe_member
from .store import PROJECT_ROOT, Store, data_directory

MAGIC = b"HOBS1\x00"
BLOCK = 1024 * 1024


def worker(store):
    from .garmin import sync

    try:
        with store.lock("worker", False):
            with store.db(True) as db:
                db.execute("UPDATE jobs SET status='queued' WHERE kind='sync' AND status='running'")
                jobs = [
                    r[0]
                    for r in db.execute(
                        "SELECT id FROM jobs WHERE kind='sync' AND status='queued' ORDER BY created LIMIT 20"
                    )
                ]
            for jid in jobs:
                try:
                    sync(store, jid)
                except (ValueError, RuntimeError, OSError, httpx.HTTPError):
                    continue
    except BlockingIOError:
        return


def data_key(password, salt):
    if not password or len(password) < 12:
        raise ValueError("Provide a backup passphrase of at least 12 characters")
    return Scrypt(salt=salt, length=32, n=2**17, r=8, p=1).derive(password.encode())


def backup(store, password=None):
    password = password or read("backup")
    key_salt = os.urandom(16)
    encryption_key = data_key(password, key_salt)
    dest = store.root / "backups" / (uuid.uuid4().hex + ".hobs")
    with tempfile.TemporaryDirectory(dir=store.root / "state") as tmp:
        tmp = Path(tmp)
        with (
            contextlib.closing(sqlite3.connect(store.path)) as src,
            contextlib.closing(sqlite3.connect(tmp / "database")) as dst,
        ):
            src.backup(dst)
        with zipfile.ZipFile(tmp / "bundle", "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            z.write(tmp / "database", "db/observatory.sqlite")
            for f in (store.root / "raw").iterdir():
                if f.is_file() and len(f.name) == 64:
                    z.write(f, "raw/" + f.name)
            for name in ("SYNTHETIC", "exercises.json"):
                f = store.root / "state" / name
                if f.exists():
                    z.write(f, "state/" + name)
        salt, iv = key_salt, os.urandom(12)
        cipher = Cipher(algorithms.AES(encryption_key), modes.GCM(iv)).encryptor()
        cipher.authenticate_additional_data(MAGIC)
        with (tmp / "bundle").open("rb") as src, (tmp / "encrypted").open("wb") as out:
            out.write(MAGIC + salt + iv)
            while chunk := src.read(BLOCK):
                out.write(cipher.update(chunk))
            out.write(cipher.finalize() + cipher.tag)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp / "encrypted", dest)
    return dest


def restore(archive, destination, password=None):
    import hashlib
    import shutil

    destination = data_directory(destination)
    if destination.exists():
        raise ValueError("Restore requires a new destination")
    destination.parent.mkdir(parents=True, exist_ok=True)
    stage_parent = destination.parent
    if stage_parent == PROJECT_ROOT:
        # Stage the decrypted backup on the same volume in a Git-ignored directory.
        stage_parent = PROJECT_ROOT / ".runtime"
        stage_parent.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=stage_parent) as directory:
        tmp = Path(directory)
        with Path(archive).open("rb") as src:
            if src.read(len(MAGIC)) != MAGIC:
                raise ValueError("Invalid backup")
            salt, iv = src.read(16), src.read(12)
            start = src.tell()
            end = src.seek(-16, 2)
            tag = src.read(16)
            src.seek(start)
            decrypt = Cipher(
                algorithms.AES(data_key(password or read("backup"), salt)), modes.GCM(iv, tag)
            ).decryptor()
            decrypt.authenticate_additional_data(MAGIC)
            with (tmp / "bundle").open("wb") as out:
                while src.tell() < end:
                    out.write(decrypt.update(src.read(min(BLOCK, end - src.tell()))))
                out.write(decrypt.finalize())
        root = tmp / "restore"
        root.mkdir(mode=0o700)
        with zipfile.ZipFile(tmp / "bundle") as z:
            for m in z.infolist():
                if not safe_member(m.filename) or not (
                    m.filename.startswith("raw/")
                    or m.filename in ("db/observatory.sqlite", "state/SYNTHETIC", "state/exercises.json")
                ):
                    raise ValueError("Unexpected backup entry")
                path = root / m.filename
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with z.open(m) as src, path.open("xb") as out:
                    shutil.copyfileobj(src, out)
                if m.filename.startswith("raw/"):
                    with path.open("rb") as fh:
                        if hashlib.file_digest(fh, "sha256").hexdigest() != path.name:
                            raise ValueError("Raw checksum mismatch")
                    path.chmod(0o400)
        if not (root / "db/observatory.sqlite").is_file():
            raise ValueError("Missing database")
        store = Store(root)
        with store.db() as db:
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Invalid database")
        store.publish()
        root.rename(destination)
    return destination


def launchd(store, action, services):
    if sys.platform != "darwin":
        raise ValueError("launchd requires macOS")
    entries = {
        "sync": (["poll"], int(os.getenv("HEALTH_POLL_MINUTES", "30")) * 60),
        "inbox": (["inbox"], 300),
        "portal": (["relay"], 900),
        "snapshot": (["snapshot"], 3600),
        "mcp": (["mcp", "--http"], 0),
        "dashboard": (["dashboard"], 0),
        "backup": (["backup"], 86400),
    }
    target = Path.home() / "Library/LaunchAgents"
    target.mkdir(parents=True, exist_ok=True)
    domain = "gui/" + str(os.getuid())
    for name in services:
        if name not in entries:
            raise ValueError("Unknown service")
        label = "local.health-observatory." + name
        path = target / (label + ".plist")
        if action == "remove":
            subprocess.run(["launchctl", "bootout", domain + "/" + label], capture_output=True, check=False)
            path.unlink(missing_ok=True)
            continue
        args, period = entries[name]
        if name == "portal" and not (store.root / "state/portal-publisher").is_file():
            raise ValueError("Provision the approved portal before scheduling")
        if name == "inbox" and os.getenv("HEALTH_INBOX_ENABLED") != "1":
            raise ValueError("Explicit inbox consent required")
        if name == "backup" and not read("backup"):
            raise ValueError("Configure backup passphrase in Keychain first")
        if name == "mcp" and not all(read(k) for k in ("mcp_read", "mcp_write")):
            raise ValueError("Configure both MCP credentials first")
        if period < 0 or name == "sync" and period < 60:
            raise ValueError("Invalid interval")
        env = {
            "HEALTH_DATA_DIR": str(store.root),
            "HEALTH_TIMEZONE": os.getenv("HEALTH_TIMEZONE", "Asia/Kolkata"),
        }
        if name == "portal":
            env["PATH"] = os.environ["PATH"]
        for k in (
            "HEALTH_INBOX_ENABLED",
            "HEALTH_GH",
            "HEALTH_INBOX_OWNER",
            "HEALTH_INBOX_ACTOR_ID",
            "HEALTH_LOOKBACK_DAYS",
        ):
            if k in os.environ:
                env[k] = os.environ[k]
        config = {
            "Label": label,
            "ProgramArguments": [sys.executable, "-m", "health_observatory", *args],
            "WorkingDirectory": str(Path(__file__).resolve().parents[1]),
            "RunAtLoad": True,
            "EnvironmentVariables": env,
            "Umask": 0o077,
            "StandardErrorPath": str(store.root / "logs" / (name + ".log")),
        }
        if period:
            config["StartInterval"] = period
        else:
            config["KeepAlive"] = True
        from .store import atomic

        atomic(path, plistlib.dumps(config))
        subprocess.run(["launchctl", "bootout", domain + "/" + label], capture_output=True, check=False)
        subprocess.run(["launchctl", "bootstrap", domain, str(path)], check=True)


def diagnostics():
    import importlib.util

    checks = {
        m: bool(importlib.util.find_spec(m))
        for m in ("pyarrow", "streamlit", "garmin_fit_sdk", "mcp", "plotly")
    }
    enc = (
        subprocess.run(["fdesetup", "status"], capture_output=True, text=True, check=False)
        if sys.platform == "darwin"
        else None
    )
    return {
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "dependencies": checks,
        "filevault": enc.stdout.strip() if enc and enc.returncode == 0 else "unverified",
    }
