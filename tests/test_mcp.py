from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import anyio
from mcp import ClientSession, StdioServerParameters, stdio_client

from health_observatory.analytics import READS
from health_observatory.normalize import insert, obs
from health_observatory.store import Store
from health_observatory.workouts import OPS


def test_stdio_mcp_sdk_lists_and_calls_every_tool_with_structured_results(tmp_path):
    root = tmp_path / "mcp-observatory"
    seeded = Store(root)
    (root / "state" / "SYNTHETIC").write_text("synthetic fixture data\n")
    project = Path(__file__).resolve().parents[1]
    python = project / ".venv" / "bin" / "python"
    # Stub only the worker entrypoint so the sync tool stays synthetic and cannot read
    # credentials or contact Garmin. The MCP server still runs as a separate stdio process.
    server_bootstrap = (
        "import health_observatory.operations as operations; "
        "operations.worker = lambda store: None; "
        "from health_observatory.cli import main; main()"
    )
    server = StdioServerParameters(
        command=str(python),
        args=["-c", server_bootstrap, "--data-dir", str(root), "mcp", "--write"],
        cwd=project,
        env={"PYTHONPATH": str(project), "HEALTH_TIMEZONE": "Asia/Kolkata"},
    )
    at = datetime.now(UTC).replace(microsecond=0)
    start = at - timedelta(minutes=20)
    finish = at - timedelta(minutes=5)
    interval_start = start + timedelta(seconds=30)
    interval_end = interval_start + timedelta(seconds=20)
    visit = datetime.fromisoformat("2025-04-20T16:30:00+05:30")
    with seeded.db(True) as db:
        for machine, minute in (("treadmill", 0), ("elliptical", 40)):
            begin = visit + timedelta(minutes=minute)
            item = obs("activity", machine, begin, until=begin + timedelta(minutes=5), activity=machine)
            insert(db, item, "synthetic-fit", machine, "garmin_api")
    called: set[str] = set()

    async def exercise_mcp():
        stderr_path = tmp_path / "mcp-stderr.txt"
        with stderr_path.open("w+") as stderr:
            async with (
                stdio_client(server, errlog=stderr) as (read_stream, write_stream),
                ClientSession(read_stream, write_stream) as client,
            ):
                await client.initialize()
                tools = await client.list_tools()
                by_name = {tool.name: tool for tool in tools.tools}
                expected = set(READS) | set(OPS)
                assert set(by_name) == expected
                assert all(tool.outputSchema for tool in tools.tools)
                for name in READS:
                    assert by_name[name].annotations.readOnlyHint is True
                for name in OPS:
                    assert by_name[name].annotations.readOnlyHint is False

                async def call(name, payload, key=None):
                    arguments = {"payload": payload}
                    if key is not None:
                        arguments["idempotency_key"] = key
                    result = await client.call_tool(name, arguments)
                    assert not result.isError, f"{name}: {result.content}"
                    assert result.structuredContent is not None, f"{name} omitted structuredContent"
                    called.add(name)
                    return result.structuredContent

                created = await call(
                    "start_workout_session",
                    {"at": start.isoformat(), "name": "MCP synthetic workout", "zone": "Asia/Kolkata"},
                    "mcp-session",
                )
                session_id = created["id"]
                exercise = await call(
                    "record_exercise",
                    {"session": session_id, "name": "Deadlift", "order": 1},
                    "mcp-exercise",
                )
                first_set = await call(
                    "record_exercise_set",
                    {
                        "session": session_id,
                        "exercise": exercise["id"],
                        "order": 1,
                        "reps": 5,
                        "kg": 70,
                        "convention": "total",
                    },
                    "mcp-set",
                )
                await call(
                    "record_workout_marker",
                    {"session": session_id, "at": interval_start.isoformat(), "label": "MCP marker"},
                    "mcp-marker",
                )
                finished = await call(
                    "finish_workout_session",
                    {"session": session_id, "until": finish.isoformat(), "expected_revision": 1},
                    "mcp-finish",
                )
                assert finished["revision"] == 2
                narrated = await call(
                    "submit_workout_narration",
                    {"session": session_id, "text": "Dead Hang 20 sec"},
                    "mcp-narration",
                )
                assert narrated["sets"]
                corrected = await call(
                    "correct_exercise_record",
                    {"id": first_set["id"], "expected_revision": 1, "changes": {"reps": 6}},
                    "mcp-correction",
                )
                assert corrected["revision"] == 2
                await call(
                    "record_body_measurement",
                    {"at": at.isoformat(), "metric": "weight", "value": 70, "unit": "kg"},
                    "mcp-body",
                )
                await call(
                    "record_health_observation",
                    {"at": at.isoformat(), "text": "Synthetic fixture observation"},
                    "mcp-observation",
                )
                goal = await call(
                    "set_personal_goal",
                    {
                        "metric": "weight",
                        "target": 68,
                        "unit": "kg",
                        "due": (at + timedelta(days=30)).isoformat(),
                    },
                    "mcp-goal",
                )
                assert goal["revision"] == 1
                confirmation = await call(
                    "confirm_workout_reconciliation",
                    {
                        "session": session_id,
                        "set_id": first_set["id"],
                        "start": interval_start.isoformat(),
                        "end": interval_end.isoformat(),
                        "expected_revision": 2,
                        "reason": "Synthetic SDK review",
                    },
                    "mcp-confirm",
                )
                assert confirmation["revision"] == 3
                sync = await call("sync_garmin", {}, "mcp-sync")
                job_id = sync["job_id"]

                day = at.date().isoformat()
                window = {"start": day, "end": day, "limit": 20}
                await call("get_health_summary", window)
                await call("get_sleep_summary", window)
                await call("get_heart_rate_summary", window)
                await call("get_hrv_trends", window)
                await call("get_recovery_metrics", window)
                await call("get_activity_history", window)
                await call("get_workout_session", {"session": session_id})
                await call("get_exercise_history", window)
                await call("get_strength_progression", window)
                await call("compare_workouts", {"first": session_id, "second": session_id})
                await call("get_metric_timeseries", {"metric": "heart_rate", **window})
                await call(
                    "analyze_health_correlations", {"first": "heart_rate", "second": "stress", **window}
                )
                await call("get_data_availability", {})
                await call("get_sync_status", {})
                await call("get_pending_reconciliations", {})
                await call("get_personal_goals", {})
                await call("preview_workout_reconciliation", {"session": session_id})
                await call("get_job_status", {"job_id": job_id})
                note_day = visit.date().isoformat()
                note = await call(
                    "save_workout_note",
                    {"day": note_day, "source": "dot", "text": "Cable row 1x6 at 10 kg machine"},
                    "mcp-note",
                )
                pair = (await call("get_workout_candidates", {"day": note_day}))["data"]["candidates"][0]
                attached = await call(
                    "confirm_workout_note",
                    {
                        "note_id": note["id"],
                        "expected_revision": note["revision"],
                        "warmup_id": pair["warmup"]["id"],
                        "cooldown_id": pair["cooldown"]["id"],
                    },
                    "mcp-note-review",
                )
                assert len(attached["sets"]) == 1

                assert called == expected
                assert seeded.synthetic
            stderr.flush()
            stderr.seek(0)
            assert "Traceback" not in stderr.read()

    anyio.run(exercise_mcp)
