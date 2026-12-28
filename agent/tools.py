"""agent/tools.py — Agent tools (P4-2).

Thin, read-only wrapper functions over `data/index.py`'s existing query
functions. Per ARCHITECTURE.md §5 and CLAUDE.md's "Every LLM call goes
through `agent/llm.py`" / "rules own alerts" rules, these wrappers are the
ONLY way the agent layer (Q&A, summaries, recommendations) reads the index --
nothing in `agent/` talks to `data/index.py` or sqlite directly except this
module.

Every function here:
  * takes an already-open `sqlite3.Connection` (however the caller obtained
    it, e.g. `data.index.init_db(db_path)`);
  * never raises -- a bad/missing argument or a query failure returns a
    safe, JSON-serialisable empty/error-shaped value, matching how
    `data/index.py`'s own functions already behave (never-raise, log-and-
    return-empty);
  * returns only plain JSON-serialisable Python types (str/int/float/bool/
    list/dict/None) -- every `data/index.py` query function already returns
    plain dicts (ISO-8601 string timestamps, JSON already decoded into
    lists), so each wrapper here just passes that straight through, round-
    tripping cleanly through `json.dumps()`.

These wrappers never write to the DB.
"""
from __future__ import annotations

import logging
import sqlite3

from data.index import (
    get_entity as _get_entity,
    list_alerts as _list_alerts,
    list_entities as _list_entities,
    query_frames as _query_frames,
)

logger = logging.getLogger(__name__)


def search_frames(
    conn: sqlite3.Connection,
    start: str | None = None,
    end: str | None = None,
    object: str | None = None,
    zone: str | None = None,
    text: str | None = None,
) -> list[dict]:
    """Search indexed frames by time range / object class / zone / full-text.

    Thin wrapper over `data.index.query_frames()` -- same parameter names and
    order (`conn, start, end, object, zone, text`). Answers queries like
    "show all truck events" (`object="truck"`), "what happened at the gate
    after 23:00" (`zone="main_gate", start=...`) and "anything near the
    fence" (`text="fence"`), per SCHEMA.md's "Must-work queries" table.

    Returns a list of plain frame dicts (each with a `"detections"` list
    missing -- `query_frames()` returns frame rows only, not nested
    detections; use `data.index.get_frame()` for that), ordered by `ts`.
    Never raises -- returns `[]` on any error (e.g. a closed/invalid `conn`).
    """
    try:
        return _query_frames(conn, start=start, end=end, object=object, zone=zone, text=text)
    except Exception:
        logger.exception(
            "search_frames: query failed (start=%r end=%r object=%r zone=%r text=%r)",
            start, end, object, zone, text,
        )
        return []


def get_entity(conn: sqlite3.Connection, entity_id: str) -> dict | None:
    """Return one entity (e.g. "how many times did the F150 visit" ->
    `entities.visit_count`) as a plain dict, or `None` if `entity_id` is not
    found. Thin wrapper over `data.index.get_entity()`. Never raises."""
    try:
        return _get_entity(conn, entity_id)
    except Exception:
        logger.exception("get_entity: failed for entity_id=%r", entity_id)
        return None


def list_entities(conn: sqlite3.Connection, cls: str | None = None) -> list[dict]:
    """List known entities, optionally filtered by `cls` (an `ObjectClass`
    value, e.g. `"truck"`). Thin wrapper over `data.index.list_entities()`.
    Never raises -- returns `[]` on error."""
    try:
        return _list_entities(conn, cls=cls)
    except Exception:
        logger.exception("list_entities: failed for cls=%r", cls)
        return []


def list_alerts(
    conn: sqlite3.Connection,
    severity: str | None = None,
    status: str | None = None,
    start: str | None = None,
    end: str | None = None,
) -> list[dict]:
    """List alerts, optionally filtered by `severity`/`status` (passed
    through to `data.index.list_alerts()`, which supports both natively) and
    by an inclusive `start`/`end` ISO-8601 `ts` range (NOT supported by
    `data.index.list_alerts()`'s current signature -- filtered client-side
    here, since adding start/end there would mean changing an existing
    `data/index.py` function signature, which is off-limits per
    `roles/SDE.md`'s ownership rules; `data/index.py` already returns rows
    ordered by `ts`, so this is a cheap in-memory slice, not a re-sort).

    Never raises -- returns `[]` on error.
    """
    try:
        rows = _list_alerts(conn, severity=severity, status=status)
    except Exception:
        logger.exception(
            "list_alerts: query failed (severity=%r status=%r start=%r end=%r)",
            severity, status, start, end,
        )
        return []

    try:
        if start:
            rows = [r for r in rows if r.get("ts") and r["ts"] >= start]
        if end:
            rows = [r for r in rows if r.get("ts") and r["ts"] <= end]
        return rows
    except Exception:
        logger.exception("list_alerts: client-side start/end filtering failed")
        return []


def get_summary(conn: sqlite3.Connection, start: str | None = None, end: str | None = None) -> dict:
    """Best-effort summary stand-in until P4-3 (`agent/summary.py`) lands and
    starts populating the `summaries` table. There is no backing
    `data/index.py` function yet for this task, so this computes a
    JSON-serialisable dict of real, currently-queryable counts -- never
    invented/fake data -- from `search_frames()`/`list_alerts()`/
    `list_entities()` over the same optional `start`/`end` window:

      {
        "frame_count": int,                     # frames in [start, end]
        "detection_object_counts": {cls: int},   # across those frames
        "entity_count": int,                     # total known entities
        "alert_count": int,                      # alerts in [start, end]
        "alert_count_by_severity": {sev: int},
        "start": start, "end": end,
        "source": "placeholder",                 # stand-in, not P4-3's real summary
      }

    `detection_object_counts` is derived by calling `search_frames()` once
    per frame in range and counting... deliberately NOT done that way (would
    be O(frames) extra queries); instead this counts detections directly via
    `data.index.query_frames(object=<cls>)` once per known `ObjectClass`
    value, intersected with the frame set in range. Never raises -- returns
    an error-shaped dict (`{"error": ..., "source": "placeholder"}`) on
    failure rather than raising.
    """
    try:
        frames = search_frames(conn, start=start, end=end)
        frame_ids_in_range = {f["frame_id"] for f in frames}

        from shared.models import ObjectClass

        detection_object_counts: dict[str, int] = {}
        for cls in ObjectClass:
            cls_frames = search_frames(conn, start=start, end=end, object=cls.value)
            count = len(cls_frames)
            if count:
                detection_object_counts[cls.value] = count

        entities = list_entities(conn)
        alerts = list_alerts(conn, start=start, end=end)
        alert_count_by_severity: dict[str, int] = {}
        for a in alerts:
            sev = a.get("severity")
            if sev:
                alert_count_by_severity[sev] = alert_count_by_severity.get(sev, 0) + 1

        return {
            "frame_count": len(frame_ids_in_range),
            "detection_object_counts": detection_object_counts,
            "entity_count": len(entities),
            "alert_count": len(alerts),
            "alert_count_by_severity": alert_count_by_severity,
            "start": start,
            "end": end,
            "source": "placeholder",
        }
    except Exception:
        logger.exception("get_summary: failed to compute placeholder summary (start=%r end=%r)", start, end)
        return {"error": "get_summary failed", "source": "placeholder", "start": start, "end": end}
