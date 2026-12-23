import httpx
import pytest

from health_observatory.authcheck import check


def test_key_exchange_and_bearer_read(monkeypatch):
    monkeypatch.setattr("health_observatory.authcheck.read", lambda _: "synthetic-key")

    def route(request):
        assert request.url.host == "personal.connectapi.garmin.com"
        if request.method == "POST":
            assert request.headers["authorization"] == "ApiKey synthetic-key"
            return httpx.Response(200, text="synthetic-token")
        assert request.headers["authorization"] == "Bearer synthetic-token"
        assert request.url.params["limit"] == "1"
        return httpx.Response(200, json=[])

    with httpx.Client(transport=httpx.MockTransport(route)) as client:
        assert check(client, True) == {"status": "valid", "key_valid": True, "authenticated_read": True}


@pytest.mark.parametrize(
    "code,status,valid",
    [
        (401, "credentials_rejected", False),
        (403, "access_denied", None),
        (429, "rate_limited", None),
        (500, "http_error", None),
    ],
)
def test_key_exchange_failure(monkeypatch, code, status, valid):
    monkeypatch.setattr("health_observatory.authcheck.read", lambda _: "synthetic-key")
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(code))) as client:
        assert check(client) == {
            "status": status,
            "stage": "token_exchange",
            "http_status": code,
            "key_valid": valid,
        }


def test_successful_exchange_survives_read_denial(monkeypatch):
    monkeypatch.setattr("health_observatory.authcheck.read", lambda _: "synthetic-key")

    def route(request):
        return (
            httpx.Response(200, text="synthetic-token") if request.method == "POST" else httpx.Response(403)
        )

    with httpx.Client(transport=httpx.MockTransport(route)) as client:
        assert check(client, True) == {
            "status": "access_denied",
            "stage": "authenticated_read",
            "http_status": 403,
            "key_valid": True,
        }
