import statistics
from datetime import date, datetime, time, timedelta
from itertools import islice

from pydantic import Field, model_validator

from .bookends import day_view
from .models import InSession, Model, Short, WorkoutDay
from .store import now, stamp, tz
from .workouts import preview


class Window(Model):
    start: date | None = None
    end: date | None = None
    limit: int = Field(default=100, ge=1, le=500)

    @model_validator(mode="after")
    def bounds(self):
        if self.start and self.end and self.start > self.end:
            raise ValueError("Invalid date range")
        return self


class Series(Window):
    metric: Short


class ExerciseWindow(Window):
    exercise: Short | None = None


class Pair(Window):
    first: Short
    second: Short
    lag_days: int = Field(default=0, ge=-90, le=90)


class Compare(Model):
    first: Short
    second: Short


class Job(Model):
    job_id: Short


class Empty(Model):
    pass


READS = {
    "get_workout_candidates": WorkoutDay,
    "get_health_summary": Window,
    "get_sleep_summary": Window,
    "get_heart_rate_summary": Window,
    "get_hrv_trends": Window,
    "get_recovery_metrics": Window,
    "get_activity_history": Window,
    "get_workout_session": InSession,
    "get_exercise_history": ExerciseWindow,
    "get_strength_progression": ExerciseWindow,
    "compare_workouts": Compare,
    "get_metric_timeseries": Series,
    "analyze_health_correlations": Pair,
    "get_data_availability": Empty,
    "get_sync_status": Empty,
    "get_pending_reconciliations": Empty,
    "get_personal_goals": Empty,
    "get_job_status": Job,
    "preview_workout_reconciliation": InSession,
}

FILTERS = {
    "get_sleep_summary": [
        "sleep_duration",
        "sleep_score",
        "sleep_deep",
        "sleep_rem",
        "sleep_light",
        "sleep_awake",
        "sleep",
    ],
    "get_heart_rate_summary": ["heart_rate", "resting_hr"],
    "get_hrv_trends": ["hrv"],
    "get_recovery_metrics": ["hrv", "resting_hr", "body_battery", "stress", "sleep_score"],
}


def rows(conn, sql, args=()):
    return [dict(row) for row in conn.execute(sql, args)]


def daily(conn, first, last, metrics=()):
    """Use local midnights as UTC index bounds, including on 23/25-hour days."""
    zone = tz()
    sql = """SELECT metric,unit,avg(value) AS value,count(*) AS samples,kind AS source_kind
             FROM metric_values WHERE at>=? AND at<? AND value IS NOT NULL
             AND kind IN ('daily','sample','body','reported_body')"""
    if metrics:
        sql += " AND metric IN (" + ",".join("?" * len(metrics)) + ")"
    sql += """ GROUP BY metric,unit,kind ORDER BY metric,unit,
               CASE kind WHEN 'daily' THEN 1 WHEN 'sample' THEN 2 WHEN 'body' THEN 3 ELSE 4 END"""
    day = last
    end = stamp(datetime.combine(last + timedelta(days=1), time.min, zone))
    while day >= first:
        start = stamp(datetime.combine(day, time.min, zone))
        seen = set()
        for row in conn.execute(sql, (start, end, *metrics)):
            key = row["metric"], row["unit"]
            if key not in seen:
                seen.add(key)
                yield dict(row) | {"day": day}
        end = start
        day -= timedelta(days=1)


def chart_window(store, start, end, metrics=()):
    """One local read transaction for a complete chart, independent of API pagination."""
    if not 0 <= (end - start).days <= 3660:
        raise ValueError("Date range must be at most ten years")
    with store.db() as conn:
        return list(daily(conn, start, end, metrics))


def correlation(conn, obj, first, last):
    lag = timedelta(days=obj.lag_days)
    values = {}
    for row in daily(conn, min(first, first + lag), max(last, last + lag), (obj.first, obj.second)):
        key = row["day"], row["metric"]
        # More than one unit on a day makes that metric ambiguous.
        values[key] = None if key in values else row["value"]
    pairs = []
    for (day, metric), x in values.items():
        if metric == obj.first and first <= day <= last and x is not None:
            y = values.get((day + lag, obj.second))
            if y is not None:
                pairs.append((x, y))
    r = None
    if len(pairs) >= 3:
        try:
            r = statistics.correlation(*zip(*pairs))
        except statistics.StatisticsError:
            pass  # Constant series.
    return {
        "paired_days": len(pairs),
        "pearson_r": r,
        "lag_days": obj.lag_days,
        "missing_pairs": (last - first).days + 1 - len(pairs),
    }


def query(store, op, params=None):
    obj = READS[op].model_validate(params or {})
    result = {"tool": op, "synthetic": store.synthetic, "timezone": str(tz())}
    with store.db() as conn:
        result["as_of"] = now()
        return result | read(conn, op, obj)


def read(conn, op, obj):
    if isinstance(obj, WorkoutDay):
        data = day_view(conn, obj.day)
    elif isinstance(obj, InSession):
        data = preview(conn, obj.session)
    elif isinstance(obj, Compare):
        data = [preview(conn, s) for s in (obj.first, obj.second)]
    elif isinstance(obj, Job):
        j = conn.execute("SELECT * FROM jobs WHERE id=?", (obj.job_id,)).fetchone()
        if not j:
            raise ValueError("Unknown job")
        data = dict(j)
    elif op == "get_sync_status":
        data = {
            "jobs": rows(conn, "SELECT * FROM jobs ORDER BY created DESC LIMIT 30"),
            "watermarks": rows(conn, "SELECT * FROM watermarks"),
            "pending_files": conn.execute(
                "SELECT count(*) FROM pending_files WHERE status!='complete'"
            ).fetchone()[0],
        }
    elif op == "get_pending_reconciliations":
        data = []
        for s in conn.execute("SELECT id FROM records WHERE kind='session' ORDER BY at DESC LIMIT 50"):
            p = preview(conn, s[0])
            pending = [r["set_id"] for r in p["sets"] if r["confidence"] != "confirmed"]
            if pending:
                data.append({"session": s[0], "sets": pending[:100]})
    else:
        return analytics(conn, op, obj)
    return {"source": "SQLite observations and versioned events", "data": data}


def analytics(conn, op, obj):
    if op == "get_data_availability":
        data = rows(
            conn,
            """SELECT kind,metric,unit,count(*) AS samples,min(observations.at) AS earliest,max(observations.at) AS latest,
                     count(DISTINCT substring(observations.at,1,10)) AS utc_days FROM observations GROUP BY kind,metric,unit ORDER BY kind,metric,unit LIMIT 500""",
        )
        zone = tz()
        conn.create_function(
            "local_day", 1, lambda at: datetime.fromisoformat(at).astimezone(zone).date().isoformat()
        )
        gaps = rows(
            conn,
            """WITH days AS (SELECT DISTINCT metric,local_day(at) AS d
            FROM observations WHERE kind='daily'), spans AS (
            SELECT metric,d,lag(d) OVER(PARTITION BY metric ORDER BY d) AS prev FROM days)
            SELECT metric,date(prev,'+1 day') AS missing_start,date(d,'-1 day') AS missing_end,
            CAST(julianday(d)-julianday(prev)-1 AS INTEGER) AS days FROM spans
            WHERE julianday(d)-julianday(prev)>1 ORDER BY d DESC,metric LIMIT 100""",
        )
        for gap in gaps:
            for key in ("missing_start", "missing_end"):
                gap[key] = date.fromisoformat(gap[key])
        counts = rows(
            conn,
            "SELECT status,count(*) AS files,sum(inserted) AS inserts,sum(duplicates) AS duplicate_encounters FROM files GROUP BY status",
        )
        issues = rows(
            conn, "SELECT job,path,locator,reason FROM issues ORDER BY job,path,locator LIMIT 100"
        )
        return {
            "source": "Garmin manifests and observations",
            "data": data,
            "gaps": gaps,
            "files": counts,
            "issues": issues,
        }
    if op == "get_personal_goals":
        data = rows(
            conn,
            "SELECT id,revision,payload FROM records WHERE kind='goal' ORDER BY updated DESC LIMIT 100",
        )
        return {"source": "User-reported goals", "data": data}
    last = obj.end or datetime.now(tz()).date()
    first = obj.start or last - timedelta(days=29)
    if not 0 <= (last - first).days <= 3660:
        raise ValueError("Date range must be at most ten years")
    a = stamp(datetime.combine(first, time.min, tz()))
    b = stamp(datetime.combine(last + timedelta(days=1), time.min, tz()))
    source = "Garmin and user-reported measurements"
    if isinstance(obj, Pair):
        data = [correlation(conn, obj, first, last)]
    elif isinstance(obj, ExerciseWindow):
        sql = """SELECT s.id,s.revision,se.at AS session_start,json_extract(e.payload,'$.name') AS exercise,
              json_extract(s.payload,'$.convention') AS convention, json_extract(s.payload,'$.reps') AS reps,
              json_extract(s.payload,'$.kg') AS kg,json_extract(s.payload,'$.hold_s') AS hold_s,
              json_extract(s.payload,'$.implements') AS implements, s.session
              FROM records s JOIN records e ON e.id=(json_extract(s.payload,'$.exercise'))
              JOIN records se ON se.id=s.session WHERE s.kind='set' AND se.at>=? AND se.at<?"""
        args = [a, b]
        if obj.exercise:
            conn.create_function("casefold", 1, str.casefold)
            sql += " AND casefold(json_extract(e.payload,'$.name'))=?"
            args.append(obj.exercise.casefold())
        if op == "get_strength_progression":
            sql = (
                """SELECT exercise,session_start,convention,count(*) AS sets,sum(reps) AS repetitions,max(kg) AS peak_load_kg,
             max(hold_s) AS longest_hold_s,sum(hold_s) AS total_hold_s,
             sum(CASE WHEN convention IN ('total','machine') THEN reps*kg
                 WHEN convention='per_dumbbell' AND implements IS NOT NULL THEN reps*kg*implements END) AS volume_kg_reps
             FROM ("""
                + sql
                + ") GROUP BY exercise,session_start,convention ORDER BY session_start DESC,exercise,convention LIMIT ?"
            )
        else:
            sql += " ORDER BY se.at DESC,s.id LIMIT ?"
        data = rows(conn, sql, [*args, obj.limit])
        source = "User-reported sets and latest revisions"
    elif op == "get_activity_history":
        data = rows(
            conn,
            "SELECT id,metric AS activity,observations.at,until,device FROM observations WHERE kind='activity' AND observations.at>=? AND observations.at<? ORDER BY observations.at DESC LIMIT ?",
            [a, b, obj.limit],
        )
    elif isinstance(obj, Series):
        data = rows(
            conn,
            "SELECT id,m.at,metric,value,unit,basis,device,granularity FROM metric_values m WHERE metric=? AND m.at>=? AND m.at<? ORDER BY m.at DESC LIMIT ?",
            [obj.metric, a, b, obj.limit],
        )
    else:
        data = list(islice(daily(conn, first, last, FILTERS.get(op, ())), obj.limit))
    return {
        "start": str(first),
        "end": str(last),
        "limit": obj.limit,
        "source": source,
        "data": data,
        "returned_rows": len(data),
    }
