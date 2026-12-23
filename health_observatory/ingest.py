import csv
import hashlib
import json
import os
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from .normalize import fit_records, insert, normalize, normalize_export

MAX_MEMBER = 128 * 1024**2
MAX_EXPANDED = 8 * 1024**3
MAX_MEMBERS = 100000


def raw_copy(store, stream):
    h = hashlib.sha256()
    fd, tmp = tempfile.mkstemp(dir=store.root / "raw")
    try:
        with os.fdopen(fd, "wb") as out:
            while chunk := stream.read(1024 * 1024):
                h.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        sha = h.hexdigest()
        path = store.root / "raw" / sha
        if not path.exists():
            os.chmod(tmp, 0o400)
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass
        return sha, path
    finally:
        Path(tmp).unlink(missing_ok=True)


def safe_member(name):
    p = PurePosixPath(name)
    return (
        bool(name) and not p.is_absolute() and ".." not in p.parts and "\\" not in name and ":" not in name
    )


def json_rows(data):
    if isinstance(data, dict):
        for field in ("observations", "summarizedActivitiesExport", "hrvSummaries", "dailyWeightSummaries", "data"):
            if isinstance(data.get(field), list):
                data = data[field]
                break
    for index, row in enumerate(data if isinstance(data, list) else [data]):
        if isinstance(row, dict) and isinstance(row.get("summarizedActivitiesExport"), list):
            for child_index, activity in enumerate(row["summarizedActivitiesExport"]):
                yield f"{index}/summarizedActivitiesExport/{child_index}", activity
        else:
            yield index, row


class Importer:
    def __init__(self, store, job, source="garmin_export"):
        self.store = store
        self.job = job
        self.source = source
        self.expanded = self.members = 0

    def note(self, name, sha, size, fmt, status, counts=(0, 0), reason=None, adapter=None):
        with self.store.db(True) as db:
            db.execute(
                "INSERT INTO files VALUES(?,?,?,?,?,?,?,?,?,?)",
                (self.job, name, sha, size, fmt, adapter, status, *counts, reason),
            )
            if reason:
                db.execute("INSERT INTO issues VALUES(?,?,?,?)", (self.job, name, "file", reason))

    def scan(self, stream, name, depth=0, day=None, activity=None):
        sha, path = raw_copy(self.store, stream)
        size = path.stat().st_size
        fmt = Path(name).suffix.lower().strip(".")
        try:
            if zipfile.is_zipfile(path):
                if depth >= 5:
                    raise ValueError("Nesting limit")
                with zipfile.ZipFile(path) as z:
                    for m in z.infolist():
                        if m.is_dir():
                            continue
                        self.members += 1
                        self.expanded += m.file_size
                        if self.members > MAX_MEMBERS or self.expanded > MAX_EXPANDED:
                            raise ValueError("Archive expansion limit")
                        child = name + "!/" + m.filename
                        if (
                            not safe_member(m.filename)
                            or m.file_size > MAX_MEMBER
                            or m.flag_bits & 1
                            or stat.S_ISLNK(m.external_attr >> 16)
                        ):
                            self.note(
                                child,
                                sha,
                                m.file_size,
                                "member",
                                "quarantined",
                                reason="Unsafe or oversized member",
                            )
                            continue
                        with z.open(m) as fh:
                            self.scan(fh, child, depth + 1, day, activity)
                self.note(name, sha, size, "zip", "archived", adapter="zip/1")
                return
            if size > MAX_MEMBER:
                raise ValueError("Member too large for adapter")
            if fmt not in ("fit", "csv", "json"):
                self.note(name, sha, size, fmt, "unsupported", reason="Unknown file format")
                return
            if fmt == "fit":
                rows = fit_records(path.read_bytes(), activity)
            elif fmt == "csv":
                with path.open(encoding="utf-8-sig", newline="") as fh:
                    rows = list(enumerate(csv.DictReader(fh)))
            else:
                rows = json_rows(json.loads(path.read_bytes()))
            added = dups = bad = unmapped = 0
            with self.store.db(True) as db:
                for idx, row in rows:
                    try:
                        if fmt == "fit" and row is None:
                            unmapped += 1
                            continue
                        if fmt == "fit":
                            entries = [row]
                        elif fmt == "json" and self.source == "garmin_export":
                            entries = list(normalize_export(row, day, sleep_file=name.endswith("sleepData.json")))
                        else:
                            entries = list(normalize(row, day))
                        for j, item in enumerate(entries):
                            n = insert(db, item, sha, f"{idx}/{j}", self.source)
                            added += n
                            dups += 1 - n
                    except (ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
                        bad += 1
                        db.execute(
                            "INSERT INTO issues VALUES(?,?,?,?)",
                            (self.job, name, str(idx), "Unsupported or invalid row: " + type(exc).__name__),
                        )
            status = "partial" if bad or unmapped else "processed"
            self.note(
                name,
                sha,
                size,
                fmt,
                status,
                (added, dups),
                f"{bad} invalid rows, {unmapped} unmodeled FIT messages" if bad or unmapped else None,
                fmt + "/1",
            )
        except (
            ValueError,
            OSError,
            ImportError,
            RuntimeError,
            UnicodeError,
            csv.Error,
            zipfile.BadZipFile,
            EOFError,
        ) as exc:
            self.note(name, sha, size, fmt, "quarantined", reason=type(exc).__name__)
            pointer = self.store.root / "quarantine" / (sha + ".ref")
            pointer.write_text(sha)


def historical(store, path):
    path = Path(path).expanduser().resolve(strict=True)
    if path == store.root or path.is_relative_to(store.root) or store.root.is_relative_to(path):
        raise ValueError("Select a dedicated export path outside operational storage")
    job = store.job("import")
    store.status(job, "running")
    loader = Importer(store, job)
    try:
        for f in sorted(path.rglob("*")) if path.is_dir() else [path]:
            if f.is_file() and not f.is_symlink():
                with f.open("rb") as stream:
                    loader.scan(stream, str(f.relative_to(path)) if path.is_dir() else f.name)
        with store.db() as db:
            issues = db.execute("SELECT count(*) FROM issues WHERE job=?", (job,)).fetchone()[0]
        store.status(job, "partial" if issues else "complete", {"issues": issues})
    except Exception as exc:
        store.status(job, "failed", {"error": type(exc).__name__})
        raise
    return job
