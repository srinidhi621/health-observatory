"""Fresh credential verification, with no persistent token cache or health-data writes."""

from datetime import datetime

import httpx

from .credentials import read
from .garmin import HOST, STREAMS, Garmin
from .store import tz


def check(client, check_read=False):
    try:
        key = read("garmin")
    except (OSError, RuntimeError):
        return {"status": "credential_unavailable"}
    if not key:
        return {"status": "missing_key"}

    stage = "token_exchange"
    key_valid = None
    try:
        api = Garmin(client=client, secret=key, cache={})
        api.authorize()
        key_valid = True
        if check_read:
            stage = "authenticated_read"
            day = datetime.now(tz()).date().isoformat()
            with client.stream(
                "GET",
                HOST + STREAMS["activities"][0],
                params={"start": 0, "limit": 1, "startDate": day, "endDate": day},
                headers={"Authorization": "Bearer " + api.token, "Accept": "application/json"},
            ) as response:
                response.raise_for_status()
                if (
                    response.status_code != 204
                    and "json" not in response.headers.get("content-type", "").lower()
                ):
                    return {"status": "unexpected_response", "stage": stage, "key_valid": True}
        return {"status": "valid", "key_valid": True, "authenticated_read": check_read}
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if code == 401 and stage == "token_exchange":
            key_valid = False
        status = {401: "credentials_rejected", 403: "access_denied", 429: "rate_limited"}.get(
            code, "http_error"
        )
        return {"status": status, "stage": stage, "http_status": code, "key_valid": key_valid}
    except httpx.TransportError:
        return {"status": "unreachable", "stage": stage, "key_valid": key_valid}
    except (ValueError, KeyError, TypeError):
        return {"status": "unexpected_response", "stage": stage, "key_valid": key_valid}
