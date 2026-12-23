"""Explicit Garmin sync and local status shared by the two dashboard entry points."""

import json
from threading import Thread

from . import operations
from .workouts import perform


def start_sync(store, key):
    if store.synthetic:
        raise ValueError("Live Garmin sync is disabled for synthetic data")
    # Serialize the check/queue across browser sessions. The worker also has its
    # own lock shared with CLI and scheduled runs; an interrupted job is resumable.
    with store.lock("dashboard-sync"):
        with store.db() as db:
            active = db.execute(
                """SELECT id FROM jobs WHERE kind='sync' AND status IN ('queued','running')
                   ORDER BY created LIMIT 1"""
            ).fetchone()
        if active:
            job = active["id"]
        else:
            job = perform(store, "sync_garmin", {}, key)["job_id"]
        with store.db() as db:
            state = db.execute("SELECT status FROM jobs WHERE id=?", (job,)).fetchone()["status"]
        if state in ("queued", "running"):
            Thread(target=operations.worker, args=(store,), name="garmin-sync", daemon=True).start()
    return job


def latest_sync(store):
    with store.db() as db:
        row = db.execute(
            "SELECT id,status,detail,updated FROM jobs WHERE kind='sync' ORDER BY created DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        inserts = db.execute(
            "SELECT coalesce(sum(inserted),0) FROM files WHERE job=?", (row["id"],)
        ).fetchone()[0]
    detail = json.loads(row["detail"] or "{}")
    state = row["status"]
    if state == "partial":
        message = (
            f"Partial sync. {inserts:,} new observations saved, {detail.get('issues', 0)} processing issues, "
            f"{len(detail.get('failures', []))} failed requests, "
            f"{detail.get('pending_activity_files', 0)} pending activity downloads."
        )
    elif state == "complete":
        message = f"Sync complete. {inserts:,} new observations saved."
    elif state == "failed":
        message = "Sync failed. Check Garmin authentication and connectivity, then retry."
    else:
        message = f"Garmin sync is {state}. Refresh to see the result."
    return {"id": row["id"], "status": state, "updated": row["updated"], "message": message}
