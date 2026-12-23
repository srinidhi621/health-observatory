import contextvars
import hmac
import logging
from threading import Thread
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from starlette.responses import JSONResponse

from .analytics import READS, query
from .credentials import read
from .workouts import OPS, perform

scope = contextvars.ContextVar("health_scope", default="read")
DESCRIPTIONS = {
    "get_workout_candidates": "List nearby Garmin elliptical/treadmill pairs and local workout notes for the given workout day.",
    "save_workout_note": "Keep a local Dot, Grok or manual note pending for review. Supply the workout date, original text and source.",
    "confirm_workout_note": "Attach a reviewed note to a selected Garmin warmup and cooldown and record its reported exercises.",
    "get_health_summary": "Summarize available daily health measures, units and sample counts.",
    "get_sleep_summary": "Read sleep duration, score and stage totals over a local calendar window.",
    "get_heart_rate_summary": "Read heart-rate and resting-heart-rate daily means and sample counts.",
    "get_hrv_trends": "Read nightly HRV summaries in milliseconds.",
    "get_recovery_metrics": "Review sleep, HRV, resting HR, stress and Body Battery trends.",
    "get_activity_history": "List Garmin activity start and end times.",
    "get_workout_session": "Inspect a composite workout, exercise sequence, intervals and physiological evidence.",
    "get_exercise_history": "Read reported sets, repetitions, holds and load convention.",
    "get_strength_progression": "Compare compatible set loads, hold durations and training volume.",
    "compare_workouts": "Compare two explicitly selected sessions and their set evidence.",
    "get_metric_timeseries": "Read a bounded metric series in reverse chronological order.",
    "analyze_health_correlations": "Calculate descriptive Pearson correlation between daily metric means at a specified lag.",
    "get_data_availability": "List metric coverage, interior daily gaps and ingestion outcomes.",
    "get_sync_status": "Read recent job states, pending activity files and per-stream watermarks.",
    "get_pending_reconciliations": "Find recent sessions with unresolved or unconfirmed intervals.",
    "get_personal_goals": "Read current versioned personal goals.",
    "preview_workout_reconciliation": "Preview proposed intervals and evidence without modifying a workout.",
    "get_job_status": "Poll a durable job ID.",
    "start_workout_session": "Create a gym session with an offset-aware start time.",
    "record_exercise": "Append an ordered exercise, optionally in a circuit or round.",
    "record_exercise_set": "Append one set to its exercise and session.",
    "record_workout_marker": "Record the actual occurrence time; the server separately records arrival.",
    "finish_workout_session": "Set the session end using the expected revision.",
    "submit_workout_narration": "Save original narration and validated sets. AI disclosure requires explicit opt-in.",
    "correct_exercise_record": "Apply a partial correction to an existing set at the stated revision.",
    "record_body_measurement": "Record weight, waist or body fat with its unit and timestamp.",
    "record_health_observation": "Record a user-reported timestamped observation.",
    "set_personal_goal": "Create a goal or update it using its ID and expected revision.",
    "confirm_workout_reconciliation": "Confirm a reviewed interval and preserve the reason and previous revision.",
    "sync_garmin": "Queue the Garmin sync worker and return its durable job ID.",
}


def build(store, transport="stdio", local_write=False):
    app = FastMCP(
        "Personal Health Observatory",
        host="127.0.0.1",
        port=8765,
        json_response=True,
        stateless_http=True,
        log_level="ERROR",
    )

    def register(name, model, write):
        if write:

            def handler(payload, idempotency_key: str) -> dict[str, Any]:
                if not (
                    (transport == "stdio" and local_write)
                    or (transport == "http" and scope.get() == "write")
                ):
                    raise ValueError("Write authorization required")
                result = perform(
                    store, name, payload.model_dump(exclude_unset=True), idempotency_key, "mcp"
                )
                if name == "sync_garmin":
                    from .operations import worker

                    Thread(target=worker, args=(store,), daemon=True).start()
                return result
        else:

            def handler(payload) -> dict[str, Any]:
                return query(store, name, payload.model_dump(exclude_none=True))

        handler.__annotations__["payload"] = model
        app.tool(
            name=name,
            description=DESCRIPTIONS[name],
            annotations=ToolAnnotations(
                readOnlyHint=not write,
                destructiveHint=False,
                idempotentHint=True,
                openWorldHint=name in ("sync_garmin", "submit_workout_narration"),
            ),
            structured_output=True,
        )(handler)

    for name, model in READS.items():
        register(name, model, False)
    for name, model in OPS.items():
        register(name, model, True)
    return app


class BearerGate:
    def __init__(self, app, reader, writer):
        if not reader or not writer or min(len(reader), len(writer)) < 32 or reader == writer:
            raise ValueError("Configure two distinct MCP tokens of at least 32 characters")
        self.app, self.reader, self.writer = app, reader, writer

    async def __call__(self, env, receive, send):
        if env["type"] != "http":
            return await self.app(env, receive, send)
        headers = dict(env["headers"])
        presented = headers.get(b"authorization", b"")
        role = next(
            (
                role
                for role, secret in (("read", self.reader), ("write", self.writer))
                if hmac.compare_digest(presented, ("Bearer " + secret).encode())
            ),
            None,
        )
        if role is None:
            return await JSONResponse(
                {"error": "unauthorized"}, status_code=401, headers={"WWW-Authenticate": "Bearer"}
            )(env, receive, send)
        token = scope.set(role)
        try:
            return await self.app(env, receive, send)
        finally:
            scope.reset(token)


def serve(store, http=False, write=False):
    logging.getLogger("httpx").setLevel(logging.WARNING)
    app = build(store, "http" if http else "stdio", write)
    if http:
        import uvicorn

        gate = BearerGate(app.streamable_http_app(), read("mcp_read"), read("mcp_write"))
        uvicorn.run(gate, host="127.0.0.1", port=8765, access_log=False)
    else:
        app.run(transport="stdio")
