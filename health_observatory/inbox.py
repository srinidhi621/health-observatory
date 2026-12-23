import json
import os
import subprocess
from typing import Literal
from uuid import UUID

from .models import Model, Time
from .workouts import perform


class Event(Model):
    schema_version: Literal[1]
    event_id: UUID
    operation: Literal[
        "start_workout_session",
        "record_exercise",
        "record_exercise_set",
        "record_workout_marker",
        "finish_workout_session",
        "submit_workout_narration",
        "correct_exercise_record",
    ]
    occurred_at: Time
    payload: dict
    status: Literal["pending"] = "pending"


def accept(store, body, author_id, expected):
    if int(author_id) != int(expected) or not expected:
        raise ValueError("Unauthorized sender")
    if len(body.encode()) > 16000:
        raise ValueError("Event too large")
    event = Event.model_validate_json(body)
    payload = dict(event.payload)
    if event.operation in ("start_workout_session", "record_workout_marker", "submit_workout_narration"):
        if payload.get("at") and Time is not None:
            from .store import stamp

            if stamp(payload["at"]) != event.occurred_at:
                raise ValueError("Conflicting occurrence times")
        payload["at"] = event.occurred_at
    if event.operation == "submit_workout_narration" and payload.get("use_ai"):
        raise ValueError("External AI is disabled for inbox events")
    key = "inbox/" + str(event.event_id)
    result = perform(store, event.operation, payload, key, "github-inbox")
    perform(store, "sync_garmin", {}, key + "/sync", "github-inbox")
    return result


def poll(store):
    if os.getenv("HEALTH_INBOX_ENABLED") != "1":
        raise ValueError("Inbox disabled")
    owner = os.environ["HEALTH_INBOX_OWNER"]
    sender = int(os.environ["HEALTH_INBOX_ACTOR_ID"])
    if not owner.replace("-", "").isalnum() or sender <= 0:
        raise ValueError("Configure the private owner and numeric actor ID")
    gh = os.environ.get("HEALTH_GH")
    if not gh:
        raise ValueError("Configure HEALTH_GH as the personal GitHub CLI wrapper")
    repo = owner + "/health-observatory-inbox"

    def api(*args):
        result = subprocess.run([gh, "api", *args], capture_output=True, text=True, timeout=45, check=False)
        if result.returncode:
            raise RuntimeError("GitHub request failed")
        return json.loads(result.stdout) if result.stdout.strip() else {}

    identity = api("user")
    if identity.get("login") != owner:
        raise ValueError("The configured GitHub CLI account does not match the private inbox owner")
    meta = api("repos/" + repo)
    if not meta["private"] or meta["owner"]["type"] != "User" or meta["owner"]["login"] != owner:
        raise ValueError("A separate private personal repository is required")
    # Paginate first; closing issues while paginating would shift unread events.
    tickets = api("--paginate", "--slurp", "repos/" + repo + "/issues?state=open&per_page=100")
    for batch in tickets:
        for issue in batch:
            if "pull_request" in issue or issue["title"] != "Observatory event v1":
                continue
            number = int(issue["number"])
            if issue["user"]["id"] != sender:
                continue
            try:
                receipt = accept(store, issue["body"], issue["user"]["id"], sender)
                msg = "Processed. Local record " + str(receipt.get("id", "received"))
            except ValueError:
                msg = "Rejected. Review event schema, occurrence time and revision locally."
            path = f"repos/{repo}/issues/{number}"
            api(path + "/comments", "-f", "body=" + msg)
            api("-X", "PATCH", path, "-f", "state=closed")
    from .operations import worker

    worker(store)
