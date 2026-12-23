"""Command line entry points for the observatory."""

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

from .store import Store, packed


def main(argv=None):
    parser = argparse.ArgumentParser(prog="observatory")
    parser.add_argument(
        "--data-dir", help="Private data directory (default: personal-data in this project)"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name in (
        "setup",
        "doctor",
        "quality",
        "status",
        "sync",
        "poll",
        "worker",
        "snapshot",
        "export-overview",
        "export-progress",
        "relay",
        "backup",
        "inbox",
    ):
        commands.add_parser(name)
    auth = commands.add_parser("auth-check", help="Check the configured key with Garmin")
    auth.add_argument(
        "--check-read",
        action="store_true",
        help="Also verify the returned bearer token against the activities endpoint",
    )
    commands.add_parser("demo").add_argument("destination", help="New private synthetic-only directory")
    commands.add_parser("import").add_argument("archive", type=Path)
    commands.add_parser("reconcile").add_argument("session")
    ai = commands.add_parser("ai", help="Send an explicitly selected excerpt to your configured provider")
    ai.add_argument(
        "task", choices=("narration", "normalization", "ambiguity", "interpretation", "weekly", "monthly")
    )
    ai.add_argument(
        "--allow-external",
        action="store_true",
        required=True,
        help="Authorize sending the text on standard input to this provider",
    )
    commands.add_parser("credential").add_argument(
        "name", choices=("garmin", "backup", "mcp_read", "mcp_write", "openai", "anthropic", "compatible")
    )
    mcp = commands.add_parser("mcp")
    mcp.add_argument("--http", action="store_true")
    mcp.add_argument("--write", action="store_true", help="Allow local stdio writes")
    dashboard = commands.add_parser("dashboard")
    dashboard.add_argument("--port", type=int, default=8501)
    restore = commands.add_parser("restore")
    restore.add_argument("archive")
    restore.add_argument("destination")
    scheduler = commands.add_parser("scheduler")
    scheduler.add_argument("action", choices=("install", "remove"))
    scheduler.add_argument(
        "services", nargs="+", choices=("sync", "dashboard", "snapshot", "mcp", "backup", "inbox", "portal")
    )
    for name in ("read", "write"):
        cmd = commands.add_parser(name)
        cmd.add_argument("operation")
        cmd.add_argument("--payload", default="{}", help="JSON object, or '-' to read stdin")
        if name == "write":
            cmd.add_argument("--key", required=True)
    args = parser.parse_args(argv)
    if args.data_dir:
        os.environ["HEALTH_DATA_DIR"] = args.data_dir
    try:
        result = run(args)
    except (ValueError, RuntimeError, OSError, KeyError) as exc:
        # Pydantic error strings may contain the original private input.
        from pydantic import ValidationError

        message = (
            "Invalid input for the selected operation" if isinstance(exc, ValidationError) else str(exc)
        )
        parser.exit(1, message + "\n")
    if result is not None:
        print(packed(result))
    if args.command == "auth-check" and result.get("status") != "valid":
        raise SystemExit(1)
    if args.command in ("sync", "poll", "import") and result and result["status"] in ("failed", "partial"):
        raise SystemExit(1)


def run(args):
    from . import credentials

    cmd = args.command
    if cmd == "demo":
        from .demo import create_demo

        return create_demo(args.destination)
    if cmd == "auth-check":
        import httpx

        from .authcheck import check

        with httpx.Client(timeout=12, follow_redirects=False) as client:
            return check(client, args.check_read)
    if cmd == "credential":
        credentials.configure(args.name)
        return {"saved": args.name}
    from . import operations

    if cmd == "doctor":
        return operations.diagnostics()
    if cmd == "restore":
        return str(operations.restore(args.archive, args.destination))
    if cmd == "dashboard":
        from importlib.util import find_spec

        if find_spec("streamlit") is None:
            from .local_dashboard import serve

            return serve(Store(), args.port)
        file = Path(__file__).with_name("dashboard.py")
        os.execv(
            sys.executable,
            [
                sys.executable,
                "-m",
                "streamlit",
                "run",
                str(file),
                "--server.address=127.0.0.1",
                f"--server.port={args.port}",
                "--server.headless=true",
                "--browser.gatherUsageStats=false",
            ],
        )
    store = Store()
    if cmd == "relay":
        from .relay import cycle
        try:
            cycle(store)
        except Exception as exc:  # noqa: BLE001 - redact provider errors
            raise ValueError("Portal unavailable: " + type(exc).__name__) from None
        return {"status":"published"}
    if cmd == "export-progress":
        from .progress import export
        return {"file": str(export(store))}
    if cmd == "export-overview":
        from .overview import export_overview

        return {"file": str(export_overview(store))}
    if cmd in ("setup", "snapshot"):
        return {"directory": str(store.root), "snapshot": store.publish()}
    if cmd == "import":
        from .ingest import historical

        job = historical(store, args.archive)
        with store.db() as db:
            status = db.execute("SELECT status FROM jobs WHERE id=?", (job,)).fetchone()[0]
            counts = db.execute(
                """SELECT count(*) AS files,coalesce(sum(inserted),0) AS new_observations,
                coalesce(sum(duplicates),0) AS duplicate_encounters FROM files WHERE job=?""",
                (job,),
            ).fetchone()
            issues = db.execute("SELECT count(*) FROM issues WHERE job=?", (job,)).fetchone()[0]
        return {"job_id": job, "status": status, **dict(counts), "issues": issues}
    if cmd == "backup":
        return str(operations.backup(store))
    if cmd == "scheduler":
        return operations.launchd(store, args.action, args.services)
    if cmd == "ai":
        from .models import Draft
        from .providers import Answer, generate

        excerpt = sys.stdin.read(8001)
        if not excerpt.strip() or len(excerpt) > 8000:
            raise ValueError("Provide an excerpt of 1 to 8000 characters on standard input")
        with store.db(True) as db:
            response = generate(args.task, excerpt, db, Draft if args.task == "narration" else Answer)
        return response.model_dump()
    if cmd == "inbox":
        from .inbox import poll

        return poll(store)
    if cmd == "mcp":
        from .mcp_server import serve

        return serve(store, args.http, args.write)
    from .analytics import query
    from .workouts import perform

    if cmd in ("sync", "poll", "worker"):
        if cmd != "worker":
            job = perform(store, "sync_garmin", {}, str(uuid.uuid4()))["job_id"]
        operations.worker(store)
        if cmd != "worker":
            return query(store, "get_job_status", {"job_id": job})["data"]
    elif cmd in ("quality", "status"):
        return query(store, "get_data_availability" if cmd == "quality" else "get_sync_status")
    elif cmd == "reconcile":
        return query(store, "preview_workout_reconciliation", {"session": args.session})
    else:
        payload = json.loads(sys.stdin.read() if args.payload == "-" else args.payload)
        if cmd == "read":
            return query(store, args.operation, payload)
        return perform(store, args.operation, payload, args.key)
