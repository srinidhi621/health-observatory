import asyncio
import secrets

import httpx

from health_observatory.mcp_server import BearerGate, build
from health_observatory.store import Store


def test_streamable_http_authorization_and_revision(tmp_path):
    async def scenario():
        store = Store(tmp_path / "private")
        server = build(store, transport="http")
        reader, writer = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        gate = BearerGate(server.streamable_http_app(), reader, writer)
        async with (
            server.session_manager.run(),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=gate),
                base_url="http://127.0.0.1:8765",
                headers={"Accept": "application/json, text/event-stream"},
            ) as client,
        ):

            async def call(name, arguments, token=None):
                headers = {"Authorization": "Bearer " + token} if token is not None else {}
                return await client.post(
                    "/mcp",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": name, "arguments": arguments},
                    },
                )

            args = {"payload": {"at": "2026-01-01T07:00:00+05:30"}, "idempotency_key": "http-test-1"}
            assert (await call("start_workout_session", args)).status_code == 401
            denied = await call("start_workout_session", args, reader)
            assert denied.json()["result"]["isError"]
            allowed = await call("start_workout_session", args, writer)
            assert not allowed.json()["result"]["isError"]
            record_id = allowed.json()["result"]["structuredContent"]["id"]
            read = await call("get_workout_session", {"payload": {"session": record_id}}, reader)
            assert read.json()["result"]["structuredContent"]["data"]["session"] == record_id
            assert (await call("get_sync_status", {"payload": {}}, "incorrect")).status_code == 401
            with store.db() as db:
                assert db.execute("SELECT count(*) FROM revisions").fetchone()[0] == 1

    asyncio.run(scenario())
