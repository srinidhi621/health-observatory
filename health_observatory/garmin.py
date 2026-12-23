"""Personal API only. Validate the selected operations against Garmin's published live contract."""

import ast
import io
import json
import os
import re
import time
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime

import httpx

from . import credentials
from .ingest import Importer
from .store import atomic, digest, now, packed, tz

HOST = "https://personal.connectapi.garmin.com"
TOKEN = "/personalapitoken-service/personal-api/personal-api-key/token"
DOC_HOST = "https://developer.garmin.com"
DOC_PAGE = "/gc-developer-program/personal/swagger-docs/"
# One local calendar day per request keeps replay and checkpoint boundaries identical.
STREAMS = {
    "daily": ("/usersummary-service/usersummary/daily", {"calendarDate": "day"}),
    "hr": ("/wellness-service/wellness/dailyHeartRate", {"date": "day"}),
    "sleep": ("/sleep-service/sleep/dailySleep", {"date": "day"}),
    "hrv": ("/hrv-service/hrv/{calendarDate}", {}),
    "body_battery": (
        "/wellness-service/wellness/bodyBattery/reports/daily",
        {"startDate": "day", "endDate": "day"},
    ),
    "spo2": ("/wellness-service/wellness/daily/spo2acclimation/{calendarDate}", {}),
    "fitness_age": ("/fitnessage-service/fitnessage/v2/{calendarDate}", {}),
    "vo2": ("/metrics-service/metrics/maxmet/daily/{startDate}/{endDate}", {}),
    "weight": ("/weight-service/weight/all/{startDate}/{endDate}", {}),
    "activities": (
        "/activitylist-service/activities/search/activities",
        {"startDate": "day", "endDate": "day", "start": 0, "limit": 100},
    ),
}
DETAIL = "/activity-service/activity/{activityId}"
ORIGINAL = "/download-service/files/activity/{activityId}"


def contract(store, client):
    path = store.root / "state/garmin-openapi.json"
    if path.exists() and time.time() - path.stat().st_mtime < 86400:
        return json.loads(path.read_text())
    page = client.get(DOC_HOST + DOC_PAGE)
    page.raise_for_status()
    bundle = re.search(
        r"/component---src-pages-gc-developer-program-personal-swagger-docs-js-[0-9a-f]+\.js", page.text
    )
    if not bundle:
        raise ValueError("Official Garmin schema bundle unavailable")
    response = client.get(DOC_HOST + bundle[0])
    response.raise_for_status()
    for match in re.finditer(r"""JSON\.parse\(('(?:\\.|[^'\\])*')\)""", response.text):
        if "openapi" in match[1][:200]:
            try:
                spec = json.loads(ast.literal_eval(match[1]).replace("\\/", "/"))
            except (SyntaxError, ValueError, TypeError):
                continue
            if (
                isinstance(spec, dict)
                and (spec.get("info") or {}).get("title") == "Garmin Connect Personal API"
            ):
                atomic(path, packed(spec).encode())
                return spec
    raise ValueError("Official Personal API schema missing")


class Garmin:
    def __init__(self, client=None, secret=None, sleep=time.sleep, cache=None):
        self.client = client or httpx.Client(timeout=45, follow_redirects=False)
        self.key = secret or credentials.read("garmin")
        if not self.key:
            raise ValueError("Configure the Garmin Personal API key")
        self.sleep = sleep
        self.cache = cache
        self.token = ""
        self.expires = 0
        try:
            cached = cache if cache is not None else json.loads(credentials.read("garmin_token") or "{}")
        except (RuntimeError, OSError, ValueError):
            # A token cache is an optimization. An environment-supplied key must
            # continue to work when the host keychain is absent or unavailable.
            cached = {}
        if not isinstance(cached, dict):
            cached = {}
        if cached.get("key_hash") == digest(self.key):
            self.token = cached.get("token", "")
            self.expires = cached.get("expires", 0)

    def authorize(self):
        r = self.client.post(HOST + TOKEN, headers={"Authorization": "ApiKey " + self.key})
        r.raise_for_status()
        token = r.text.strip()
        try:
            data = r.json()
            token = data if isinstance(data, str) else data["access_token"]
        except ValueError:
            pass
        if not isinstance(token, str) or not token or any(c.isspace() for c in token):
            raise ValueError("Invalid Garmin token response")
        self.token = token
        self.expires = time.time() + 86400 - 300
        cached = {"key_hash": digest(self.key), "token": token, "expires": self.expires}
        if self.cache is None:
            try:
                credentials.save("garmin_token", packed(cached))
            except (ImportError, RuntimeError):
                pass
        else:
            self.cache.update(cached)

    def get(self, path, params=None):
        for n in range(4):
            try:
                if not self.token or time.time() >= self.expires:
                    self.authorize()
                accept = (
                    "application/zip, application/x-zip-compressed, application/octet-stream"
                    if path.startswith("/download-service/files/activity/")
                    else "application/json"
                )
                r = self.client.get(
                    HOST + path,
                    params=params,
                    headers={"Authorization": "Bearer " + self.token, "Accept": accept},
                )
                if r.status_code == 401 and n == 0:
                    self.token = ""
                    continue
                if r.status_code != 429 and r.status_code < 500:
                    r.raise_for_status()
                    return r
                if n == 3:
                    r.raise_for_status()
                delay = r.headers.get("Retry-After")
                if delay is None and r.status_code == 429:
                    try:
                        delay = r.json().get("retryInSeconds")
                    except (ValueError, AttributeError):
                        pass
                if delay is not None:
                    try:
                        wait = float(delay)
                    except (TypeError, ValueError):
                        try:
                            wait = parsedate_to_datetime(delay).timestamp() - time.time()
                        except (TypeError, ValueError, OverflowError):
                            wait = 2**n
                    if wait > 120:
                        r.raise_for_status()
                else:
                    wait = 2**n
                self.sleep(max(0, wait))
            except httpx.TransportError:
                if n == 3:
                    raise
                self.sleep(2**n)
        raise RuntimeError("Retry limit")


def supports(spec, path, params):
    op = spec.get("paths", {}).get(path, {}).get("get")
    if op is None:
        return False
    fields = {p["name"] for p in op.get("parameters", []) if p.get("in") == "query"}
    required = {p["name"] for p in op.get("parameters", []) if p.get("in") == "query" and p.get("required")}
    return set(params) <= fields and required <= set(params)


def sync(store, job, api=None, spec=None, today=None, streams=None):
    with store.lock("sync"):
        return _sync(store, job, api, spec, today, streams)


def _sync(store, job, api, spec, today, streams):
    store.status(job, "running")
    failures = []
    try:
        if store.synthetic and (api is None or isinstance(api, Garmin)):
            raise ValueError("Live Garmin sync is disabled for synthetic data stores")
        api = api or Garmin()
        spec = spec or contract(store, api.client)
        today = today or datetime.now(tz()).date()
        overlap = max(1, min(28, int(os.getenv("HEALTH_LOOKBACK_DAYS", "3"))))
        loader = Importer(store, job, "garmin_api")
        for stream in streams or STREAMS:
            path, template = STREAMS[stream]
            if not supports(spec, path, template):
                failures.append([stream, "contract_unsupported"])
                continue
            with store.db() as db:
                last = db.execute("SELECT day FROM watermarks WHERE stream=?", (stream,)).fetchone()
            day = (date.fromisoformat(last[0]) if last else today) - timedelta(days=overlap - 1)
            while day <= today:
                d = day.isoformat()
                url = path.format(calendarDate=d, startDate=d, endDate=d)
                params = {k: d if v == "day" else v for k, v in template.items()}
                try:
                    count = 0
                    while True:
                        res = api.get(url, params)
                        if res.status_code == 204 or not res.content:
                            break
                        data = res.json()
                        if data is None:
                            break
                        loader.scan(io.BytesIO(res.content), f"{stream}/{d}/{count}.json", day=d)
                        if stream != "activities":
                            break
                        if not isinstance(data, list):
                            raise TypeError("Unrecognized page")
                        with store.db(True) as db:
                            for a in data:
                                aid = str(int(a["activityId"]))
                                db.execute(
                                    "INSERT OR IGNORE INTO pending_files(activity_id,day,status) VALUES(?,?,'pending')",
                                    (aid, d),
                                )
                        if len(data) < params["limit"]:
                            break
                        count += 1
                        if count >= 100:
                            raise ValueError("Activity pagination limit")
                        params["start"] += len(data)
                    with store.db(True) as db:
                        db.execute(
                            "INSERT INTO watermarks VALUES(?,?) ON CONFLICT(stream) DO UPDATE SET day=max(day,excluded.day)",
                            (stream, d),
                        )
                        db.execute(
                            "INSERT OR REPLACE INTO attempts VALUES(?,?,?,?)", (stream, d, "ok", now())
                        )
                except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
                    status = getattr(getattr(exc, "response", None), "status_code", None)
                    failures.append([stream, d, status or type(exc).__name__])
                    with store.db(True) as db:
                        db.execute(
                            "INSERT OR REPLACE INTO attempts VALUES(?,?,?,?)", (stream, d, "failed", now())
                        )
                    break
                day += timedelta(days=1)
        with store.db() as db:
            waiting = db.execute(
                "SELECT * FROM pending_files WHERE status!='complete' ORDER BY attempts,day LIMIT 100"
            ).fetchall()
        for row in waiting:
            aid = row["activity_id"]
            state = "pending"
            detail_ok = False
            fit_ok = False
            if not all(supports(spec, p, {}) for p in (DETAIL, ORIGINAL)):
                failures.append(["activity", aid, "contract_unsupported"])
            else:
                try:
                    res = api.get(DETAIL.format(activityId=aid))
                    if res.content:
                        loader.scan(
                            io.BytesIO(res.content), f"activities/{aid}/summary.json", day=row["day"]
                        )
                    detail_ok = True
                except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
                    failures.append(
                        [
                            "activity_detail",
                            aid,
                            getattr(getattr(exc, "response", None), "status_code", None)
                            or type(exc).__name__,
                        ]
                    )
                try:
                    res = api.get(ORIGINAL.format(activityId=aid))
                    if res.status_code == 200 and res.content:
                        loader.scan(io.BytesIO(res.content), f"activities/{aid}/original.fit", activity=aid)
                        with store.db() as db:
                            parsed = db.execute(
                                "SELECT 1 FROM files WHERE job=? AND path LIKE ? AND format='fit' AND status IN ('processed','partial') LIMIT 1",
                                (job, f"activities/{aid}/original.fit%"),
                            ).fetchone()
                        fit_ok = bool(parsed)
                except (httpx.HTTPError, ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
                    failures.append(
                        [
                            "activity_file",
                            aid,
                            getattr(getattr(exc, "response", None), "status_code", None)
                            or type(exc).__name__,
                        ]
                    )
                if detail_ok and fit_ok:
                    state = "complete"
            with store.db(True) as db:
                db.execute(
                    "UPDATE pending_files SET status=?,attempts=attempts+1 WHERE activity_id=?",
                    (state, aid),
                )
        with store.db() as db:
            issues = db.execute("SELECT count(*) FROM issues WHERE job=?", (job,)).fetchone()[0]
            pending = db.execute("SELECT count(*) FROM pending_files WHERE status!='complete'").fetchone()[
                0
            ]
        detail = {"failures": failures, "issues": issues, "pending_activity_files": pending}
        store.status(job, "partial" if failures or issues or pending else "complete", detail)
        return detail
    except Exception as exc:
        store.status(job, "failed", {"error": type(exc).__name__})
        raise
