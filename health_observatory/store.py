from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def data_directory(root=None):
    personal = PROJECT_ROOT / "personal-data"
    target = Path(root or os.environ.get("HEALTH_DATA_DIR") or personal).expanduser().resolve()
    if (
        target.is_relative_to(PROJECT_ROOT)
        and target != personal
        and not target.is_relative_to(PROJECT_ROOT / ".runtime")
    ):
        raise ValueError("Use personal-data for live records or .runtime for a separate local store")
    return target


SCHEMA = """
CREATE TABLE IF NOT EXISTS observations(
 id TEXT PRIMARY KEY, kind TEXT NOT NULL, metric TEXT NOT NULL, at TEXT NOT NULL, until TEXT,
 value REAL, unit TEXT, activity TEXT, device TEXT, original TEXT, zone TEXT, granularity TEXT,
 basis TEXT NOT NULL, extra TEXT NOT NULL, available TEXT, ingested TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS obs_time ON observations(metric,at);
CREATE INDEX IF NOT EXISTS obs_measurement_at ON observations(at) WHERE kind IN ('daily','sample','body','reported_body');
CREATE INDEX IF NOT EXISTS obs_activity_start ON observations(at) WHERE kind='activity';
CREATE INDEX IF NOT EXISTS obs_marker_at ON observations(at) WHERE kind='marker';
CREATE INDEX IF NOT EXISTS obs_activity_link ON observations(activity) WHERE activity IS NOT NULL;
CREATE INDEX IF NOT EXISTS obs_daily_date ON observations(metric,unit,json_extract(extra,'$.calendar_date')) WHERE kind='daily';
CREATE TABLE IF NOT EXISTS provenance(
 observation TEXT NOT NULL REFERENCES observations(id), blob TEXT NOT NULL, locator TEXT NOT NULL,
 source TEXT NOT NULL, seen TEXT NOT NULL, PRIMARY KEY(observation,blob,locator,source));
CREATE TABLE IF NOT EXISTS files(
 job TEXT, path TEXT, sha TEXT, bytes INTEGER, format TEXT, adapter TEXT, status TEXT,
 inserted INTEGER DEFAULT 0, duplicates INTEGER DEFAULT 0, reason TEXT);
CREATE TABLE IF NOT EXISTS issues(job TEXT, path TEXT, locator TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS records(
 id TEXT PRIMARY KEY, kind TEXT NOT NULL, session TEXT, at TEXT NOT NULL,
 revision INTEGER NOT NULL, payload TEXT NOT NULL, updated TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS record_session ON records(session,kind);
CREATE TABLE IF NOT EXISTS revisions(
 id TEXT, revision INTEGER, operation TEXT, actor TEXT, received TEXT, payload TEXT,
 PRIMARY KEY(id,revision));
CREATE TABLE IF NOT EXISTS requests(key TEXT PRIMARY KEY,digest TEXT NOT NULL,result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,kind TEXT,status TEXT,created TEXT,updated TEXT,detail TEXT);
CREATE TABLE IF NOT EXISTS watermarks(stream TEXT PRIMARY KEY,day TEXT);
CREATE TABLE IF NOT EXISTS attempts(stream TEXT,day TEXT,status TEXT,at TEXT,PRIMARY KEY(stream,day));
CREATE TABLE IF NOT EXISTS pending_files(activity_id TEXT PRIMARY KEY,day TEXT,status TEXT,attempts INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS ai_usage(at TEXT,task TEXT,provider TEXT,model TEXT,input_tokens INTEGER,output_tokens INTEGER,cost_usd REAL);
CREATE INDEX IF NOT EXISTS record_body_at ON records(at) WHERE kind='body';
-- Match column affinities so SQLite can merge ordered streams and stop at LIMIT.
CREATE VIEW IF NOT EXISTS metric_values AS
 SELECT id,kind,metric,at,value,unit,basis,device,granularity FROM observations
 UNION ALL SELECT id,CAST('reported_body' AS TEXT),CAST(json_extract(payload,'$.metric') AS TEXT),at,
 CAST(json_extract(payload,'$.value') AS REAL),CAST(json_extract(payload,'$.unit') AS TEXT),
 CAST('user_reported' AS TEXT),CAST(NULL AS TEXT),CAST('manual' AS TEXT)
 FROM records WHERE kind='body';
PRAGMA user_version=1;
"""
TABLES = (
    "observations",
    "provenance",
    "records",
    "revisions",
    "issues",
    "jobs",
    "files",
    "watermarks",
    "attempts",
    "pending_files",
    "ai_usage",
)


def now():
    return datetime.now(UTC).isoformat(timespec="microseconds")


def tz():
    return ZoneInfo(os.getenv("HEALTH_TIMEZONE", "Asia/Kolkata"))


def stamp(value):
    if isinstance(value, (float, int)):
        value = datetime.fromtimestamp(value / 1000 if abs(value) > 10**11 else value, UTC)
    elif isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("Include a UTC offset in the timestamp")
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def packed(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"), default=str)


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else packed(value).encode()).hexdigest()


def atomic(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


class Store:
    def __init__(self, root=None):
        self.root = data_directory(root)
        os.umask(0o077)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.stat().st_mode & 0o077:
            raise ValueError("Private data directory must have mode 0700")
        for folder in ("raw", "db", "snapshots", "state", "backups", "logs", "quarantine"):
            (self.root / folder).mkdir(mode=0o700, exist_ok=True)
        self.path = self.root / "db/observatory.sqlite"
        with contextlib.closing(sqlite3.connect(self.path, timeout=30)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            if db.execute("PRAGMA user_version").fetchone()[0] > 1:
                raise ValueError("This database needs a newer application")
            db.executescript(SCHEMA)

    @contextlib.contextmanager
    def db(self, write=False):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        finally:
            db.close()

    @contextlib.contextmanager
    def lock(self, name, blocking=True):
        with (self.root / "state" / (name + ".lock")).open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
            yield

    @property
    def synthetic(self):
        return (self.root / "state/SYNTHETIC").exists()

    def publish(self):
        import pyarrow as pa
        import pyarrow.parquet as pq

        snapshots = self.root / "snapshots"
        pointer = self.root / "state/current.json"
        with self.lock("publish"):
            version = uuid.uuid4().hex
            folder = snapshots / version
            folder.mkdir()
            (folder / ".lease").touch()
            types = {"TEXT": pa.string(), "INTEGER": pa.int64(), "REAL": pa.float64()}
            try:
                with self.db() as db:
                    for table in TABLES:
                        cols = db.execute(f"PRAGMA table_info({table})").fetchall()
                        schema = pa.schema([(c[1], types[c[2]]) for c in cols])
                        cur = db.execute(f'SELECT * FROM "{table}"')
                        with pq.ParquetWriter(
                            folder / (table + ".parquet"), schema, compression="zstd"
                        ) as writer:
                            while batch := cur.fetchmany(8192):
                                writer.write_table(
                                    pa.Table.from_pylist([dict(row) for row in batch], schema)
                                )
            except BaseException:
                shutil.rmtree(folder)
                raise
            with self.lock("snapshot-selector"):
                previous = json.loads(pointer.read_text())["version"] if pointer.exists() else None
                atomic(pointer, packed({"version": version, "at": now()}).encode())
                for old in snapshots.iterdir():
                    if old.name in (version, previous) or not (old / ".lease").is_file():
                        continue
                    with (old / ".lease").open() as lease:
                        try:
                            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            continue
                        shutil.rmtree(old)
            return version

    def job(self, kind, detail=None):
        job = uuid.uuid4().hex
        with self.db(True) as db:
            db.execute(
                "INSERT INTO jobs VALUES(?,?,?,?,?,?)",
                (job, kind, "queued", now(), now(), packed(detail or {})),
            )
        return job

    def status(self, job, state, detail=None):
        with self.db(True) as db:
            db.execute(
                "UPDATE jobs SET status=?,updated=?,detail=COALESCE(?,detail) WHERE id=?",
                (state, now(), None if detail is None else packed(detail), job),
            )


def save_record(db, kind, payload, operation, actor, record_id=None, expected=None):
    record_id = record_id or uuid.uuid4().hex
    old = db.execute("SELECT revision,kind FROM records WHERE id=?", (record_id,)).fetchone()
    if old and (old["revision"] != expected or old["kind"] != kind):
        raise ValueError("Record changed; read its latest revision")
    if not old and expected is not None:
        raise ValueError("Unknown record")
    revision = old["revision"] + 1 if old else 1
    encoded = packed(payload)
    received = now()
    db.execute(
        "INSERT OR REPLACE INTO records VALUES(?,?,?,?,?,?,?)",
        (record_id, kind, payload.get("session"), payload.get("at", received), revision, encoded, received),
    )
    db.execute(
        "INSERT INTO revisions VALUES(?,?,?,?,?,?)",
        (record_id, revision, operation, actor, received, encoded),
    )
    return {"id": record_id, "revision": revision}


def record(db, record_id, kind=None):
    row = db.execute("SELECT * FROM records WHERE id=?", (record_id,)).fetchone()
    if not row or (kind and row["kind"] != kind):
        raise ValueError("Unknown record of requested type")
    return dict(row) | {"payload": json.loads(row["payload"])}
