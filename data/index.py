"""data/index.py — SQLite frame/telemetry/detection index. Table DDL copied
verbatim from SCHEMA.md's "SQLite tables" section. Only telemetry/frames/
detections/frames_fts are populated in this phase; entities/events/alerts/
logs/summaries are created empty here so Phase 3/4 never need to touch this
module's DDL.

Hardening (ARCHITECTURE.md §8):
  * `PRAGMA journal_mode=WAL` is set immediately after connecting.
  * Each write_* function wraps a single record in try/except: a bad/malformed
    record is logged and skipped, never raised, so a batch ingest loop calling
    these in sequence can't be killed by one bad row.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path

from shared.models import Detection, Frame, TelemetryPoint

logger = logging.getLogger(__name__)

DDL = """
CREATE TABLE IF NOT EXISTS telemetry (telemetry_id TEXT PRIMARY KEY, mission_id TEXT, ts TEXT, lat REAL, lon REAL,
  alt_m REAL, heading_deg REAL, battery_pct REAL, zone_id TEXT, mode TEXT);
CREATE TABLE IF NOT EXISTS frames (frame_id TEXT PRIMARY KEY, seq INTEGER, ts TEXT, mission_id TEXT, description TEXT,
  source TEXT, zone_id TEXT, telemetry_id TEXT, image_uri TEXT);
CREATE TABLE IF NOT EXISTS detections (det_id INTEGER PRIMARY KEY, frame_id TEXT, cls TEXT, attributes_json TEXT,
  zone_id TEXT, activity TEXT, confidence REAL, entity_id TEXT);
CREATE TABLE IF NOT EXISTS entities (entity_id TEXT PRIMARY KEY, cls TEXT, signature TEXT, display_name TEXT, status TEXT,
  first_seen TEXT, last_seen TEXT, visit_count INTEGER, zones_json TEXT, total_dwell_s REAL);
CREATE TABLE IF NOT EXISTS events (event_id INTEGER PRIMARY KEY, ts TEXT, entity_id TEXT, type TEXT, zone_id TEXT,
  frame_id TEXT, payload_json TEXT);
CREATE TABLE IF NOT EXISTS alerts (alert_id TEXT PRIMARY KEY, ts TEXT, rule_id TEXT, severity TEXT, category TEXT,
  entity_id TEXT, zone_id TEXT, message TEXT, explanation TEXT, recommendation TEXT,
  evidence_frames_json TEXT, telemetry_id TEXT, confidence REAL, dedup_key TEXT, occurrences INTEGER, status TEXT);
CREATE TABLE IF NOT EXISTS logs (id INTEGER PRIMARY KEY, ts TEXT, frame_id TEXT, entity_id TEXT, message TEXT);
CREATE TABLE IF NOT EXISTS summaries (id INTEGER PRIMARY KEY, scope TEXT, start_ts TEXT, end_ts TEXT, text TEXT, source TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS frames_fts USING fts5(frame_id UNINDEXED, description);
CREATE INDEX IF NOT EXISTS idx_frames_ts ON frames(ts);
CREATE INDEX IF NOT EXISTS idx_det_cls ON detections(cls);
CREATE INDEX IF NOT EXISTS idx_det_entity ON detections(entity_id);
CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(ts);
"""


def init_db(db_path: str | Path) -> sqlite3.Connection:
    """Open (creating if needed) the SQLite index at db_path, set WAL mode, and
    create every table/index from SCHEMA.md if not already present."""
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.executescript(DDL)
    conn.commit()
    return conn


def write_telemetry(conn: sqlite3.Connection, tp: TelemetryPoint) -> bool:
    """Insert one TelemetryPoint. Never raises: logs and returns False on a
    bad/malformed record so a batch loop can continue."""
    try:
        conn.execute(
            "INSERT OR REPLACE INTO telemetry "
            "(telemetry_id, mission_id, ts, lat, lon, alt_m, heading_deg, battery_pct, zone_id, mode) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                tp.telemetry_id,
                tp.mission_id,
                tp.ts.isoformat(),
                tp.lat,
                tp.lon,
                tp.alt_m,
                tp.heading_deg,
                tp.battery_pct,
                tp.zone_id,
                tp.mode,
            ),
        )
        conn.commit()
        return True
    except Exception:
        logger.exception("write_telemetry: failed to write record %r", getattr(tp, "telemetry_id", "<unknown>"))
        return False


def write_frame(conn: sqlite3.Connection, frame: Frame) -> bool:
    """Insert one indexed Frame (raw + fusion zone/telemetry, detections written
    separately via write_detections). Never raises."""
    try:
        conn.execute(
            "INSERT OR REPLACE INTO frames "
            "(frame_id, seq, ts, mission_id, description, source, zone_id, telemetry_id, image_uri) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                frame.frame_id,
                frame.seq,
                frame.ts.isoformat(),
                frame.mission_id,
                frame.description,
                frame.source.value if hasattr(frame.source, "value") else frame.source,
                frame.zone_id,
                frame.telemetry_id,
                getattr(frame, "image_uri", None),
            ),
        )
        conn.commit()
        return True
    except Exception:
        logger.exception("write_frame: failed to write record %r", getattr(frame, "frame_id", "<unknown>"))
        return False


def write_detections(conn: sqlite3.Connection, frame_id: str, detections: list[Detection]) -> int:
    """Insert each Detection for frame_id, then (re)populate frames_fts for
    that frame's description (looked up from the frames table, which must
    already have been written via write_frame). Call this once per frame, even
    with an empty detections list, so every frame -- including ones with zero
    detections -- is still full-text searchable.

    Returns the number of detection rows successfully written. A single bad
    detection is logged and skipped; it never aborts the rest of the batch or
    the frames_fts write.
    """
    written = 0
    for det in detections:
        try:
            conn.execute(
                "INSERT INTO detections (frame_id, cls, attributes_json, zone_id, activity, confidence, entity_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    frame_id,
                    det.cls.value if hasattr(det.cls, "value") else det.cls,
                    json.dumps(det.attributes or {}),
                    det.zone_id,
                    det.activity,
                    det.confidence,
                    det.entity_id,
                ),
            )
            written += 1
        except Exception:
            logger.exception("write_detections: failed to write a detection for frame_id=%r", frame_id)

    try:
        cur = conn.execute("SELECT description FROM frames WHERE frame_id = ?", (frame_id,))
        row = cur.fetchone()
        if row is not None:
            conn.execute("DELETE FROM frames_fts WHERE frame_id = ?", (frame_id,))
            conn.execute("INSERT INTO frames_fts (frame_id, description) VALUES (?, ?)", (frame_id, row[0]))
        conn.commit()
    except Exception:
        logger.exception("write_detections: failed to populate frames_fts for frame_id=%r", frame_id)

    return written


def get_frame(conn: sqlite3.Connection, frame_id: str) -> dict | None:
    """Return the frame row (plus its detections) as a plain dict, or None if
    not found. Never raises."""
    try:
        cur = conn.execute(
            "SELECT frame_id, seq, ts, mission_id, description, source, zone_id, telemetry_id, image_uri "
            "FROM frames WHERE frame_id = ?",
            (frame_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        cols = ["frame_id", "seq", "ts", "mission_id", "description", "source", "zone_id", "telemetry_id", "image_uri"]
        result = dict(zip(cols, row))
        det_cur = conn.execute(
            "SELECT cls, attributes_json, zone_id, activity, confidence, entity_id "
            "FROM detections WHERE frame_id = ?",
            (frame_id,),
        )
        result["detections"] = [
            {
                "cls": r[0],
                "attributes": json.loads(r[1]) if r[1] else {},
                "zone_id": r[2],
                "activity": r[3],
                "confidence": r[4],
                "entity_id": r[5],
            }
            for r in det_cur.fetchall()
        ]
        return result
    except Exception:
        logger.exception("get_frame: failed to read frame_id=%r", frame_id)
        return None


def query_frames(
    conn: sqlite3.Connection,
    start: str | None = None,
    end: str | None = None,
    object: str | None = None,
    zone: str | None = None,
    text: str | None = None,
) -> list[dict]:
    """Query frames by time range / object class / zone / full-text search.
    `start`/`end` are ISO-8601 strings (inclusive), compared lexically against
    the stored ISO-8601 `ts` (safe since all timestamps share the same offset).
    Returns a list of plain dict rows ordered by ts. Never raises -- returns []
    on error.
    """
    try:
        if text:
            sql = (
                "SELECT DISTINCT f.frame_id, f.seq, f.ts, f.mission_id, f.description, f.source, "
                "f.zone_id, f.telemetry_id, f.image_uri "
                "FROM frames_fts ft JOIN frames f ON f.frame_id = ft.frame_id "
                "WHERE frames_fts MATCH ?"
            )
            params: list = [text]
            if start:
                sql += " AND f.ts >= ?"
                params.append(start)
            if end:
                sql += " AND f.ts <= ?"
                params.append(end)
            if zone:
                sql += " AND f.zone_id = ?"
                params.append(zone)
            if object:
                sql += " AND EXISTS (SELECT 1 FROM detections d WHERE d.frame_id = f.frame_id AND d.cls = ?)"
                params.append(object)
            sql += " ORDER BY f.ts"
        elif object:
            sql = (
                "SELECT DISTINCT f.frame_id, f.seq, f.ts, f.mission_id, f.description, f.source, "
                "f.zone_id, f.telemetry_id, f.image_uri "
                "FROM frames f JOIN detections d ON d.frame_id = f.frame_id "
                "WHERE d.cls = ?"
            )
            params = [object]
            if start:
                sql += " AND f.ts >= ?"
                params.append(start)
            if end:
                sql += " AND f.ts <= ?"
                params.append(end)
            if zone:
                sql += " AND f.zone_id = ?"
                params.append(zone)
            sql += " ORDER BY f.ts"
        else:
            sql = (
                "SELECT frame_id, seq, ts, mission_id, description, source, zone_id, telemetry_id, image_uri "
                "FROM frames WHERE 1=1"
            )
            params = []
            if start:
                sql += " AND ts >= ?"
                params.append(start)
            if end:
                sql += " AND ts <= ?"
                params.append(end)
            if zone:
                sql += " AND zone_id = ?"
                params.append(zone)
            sql += " ORDER BY ts"

        cur = conn.execute(sql, params)
        cols = ["frame_id", "seq", "ts", "mission_id", "description", "source", "zone_id", "telemetry_id", "image_uri"]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception:
        logger.exception("query_frames: query failed (start=%r end=%r object=%r zone=%r text=%r)", start, end, object, zone, text)
        return []


# ---------------------------------------------------------------------------
# Phase 3 (core/pipeline.py, P3-5) append-only additions below this line.
# Column mapping follows the `entities`/`events`/`alerts`/`logs` DDL created
# (empty) by init_db() above -- see SCHEMA.md's "SQLite tables" section.
# Nothing above this line is modified; these are new functions only.
# ---------------------------------------------------------------------------
from shared.models import Alert, AlertStatus, Entity, Event, LogLine  # noqa: E402


def write_entity(conn: sqlite3.Connection, entity: Entity) -> bool:
    """Insert or replace one Entity row, keyed by `entity_id` -- re-writing an
    already-known entity after a later observation simply updates it in
    place (visit_count/last_seen/zones/etc. reflect the latest state).
    Never raises: logs and returns False on a bad/malformed record."""
    try:
        conn.execute(
            "INSERT OR REPLACE INTO entities "
            "(entity_id, cls, signature, display_name, status, first_seen, last_seen, "
            "visit_count, zones_json, total_dwell_s) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                entity.entity_id,
                entity.cls.value if hasattr(entity.cls, "value") else entity.cls,
                entity.signature,
                entity.display_name,
                entity.status.value if hasattr(entity.status, "value") else entity.status,
                entity.first_seen.isoformat(),
                entity.last_seen.isoformat(),
                entity.visit_count,
                json.dumps(entity.zones or []),
                entity.total_dwell_s,
            ),
        )
        conn.commit()
        return True
    except Exception:
        logger.exception("write_entity: failed to write record %r", getattr(entity, "entity_id", "<unknown>"))
        return False


def write_event(conn: sqlite3.Connection, event: Event) -> bool:
    """Insert one Event row (enter/seen/dwell/exit). `events.event_id` is
    always left to SQLite's own rowid auto-assignment (the `Event` model's
    own `event_id` is `None` until persisted, per shared/models.py) -- the
    caller's in-memory `Event` object is not mutated. Never raises."""
    try:
        conn.execute(
            "INSERT INTO events (ts, entity_id, type, zone_id, frame_id, payload_json) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                event.ts.isoformat(),
                event.entity_id,
                event.type.value if hasattr(event.type, "value") else event.type,
                event.zone_id,
                event.frame_id,
                json.dumps(event.payload or {}),
            ),
        )
        conn.commit()
        return True
    except Exception:
        logger.exception("write_event: failed to write event for entity_id=%r", getattr(event, "entity_id", "<unknown>"))
        return False


def write_alert(conn: sqlite3.Connection, alert: Alert) -> bool:
    """Insert or replace one Alert row, keyed by `alert_id`. Used for both a
    brand-new alert and an already-open alert `core.rules_engine.RulesEngine`
    mutated in place (same `alert_id`, bumped `occurrences`/`severity`/`ts`/
    `evidence_frames` -- see that module's "Return / cooldown contract"):
    `INSERT OR REPLACE` makes writing either case a single idempotent call,
    so the pipeline never needs to track insert-vs-update itself. Never
    raises."""
    try:
        conn.execute(
            "INSERT OR REPLACE INTO alerts "
            "(alert_id, ts, rule_id, severity, category, entity_id, zone_id, message, explanation, "
            "recommendation, evidence_frames_json, telemetry_id, confidence, dedup_key, occurrences, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                alert.alert_id,
                alert.ts.isoformat(),
                alert.rule_id,
                alert.severity.value if hasattr(alert.severity, "value") else alert.severity,
                alert.category,
                alert.entity_id,
                alert.zone_id,
                alert.message,
                alert.explanation,
                alert.recommendation,
                json.dumps(alert.evidence_frames or []),
                alert.telemetry_id,
                alert.confidence,
                alert.dedup_key,
                alert.occurrences,
                alert.status.value if hasattr(alert.status, "value") else alert.status,
            ),
        )
        conn.commit()
        return True
    except Exception:
        logger.exception("write_alert: failed to write record %r", getattr(alert, "alert_id", "<unknown>"))
        return False


def update_alert_status(conn: sqlite3.Connection, alert_id: str, status: "AlertStatus | str") -> bool:
    """Update just the `status` column of one existing alert row -- the
    narrow write the Phase 5 `POST /api/alerts/{id}/status` endpoint needs
    for an operator to ack/resolve/mark-false-positive an alert without
    touching any other column. Never raises; returns False if no row with
    `alert_id` exists, or on any other failure."""
    try:
        value = status.value if hasattr(status, "value") else status
        cur = conn.execute("UPDATE alerts SET status = ? WHERE alert_id = ?", (value, alert_id))
        conn.commit()
        return cur.rowcount > 0
    except Exception:
        logger.exception("update_alert_status: failed to update alert_id=%r", alert_id)
        return False


def write_log(conn: sqlite3.Connection, log: LogLine) -> bool:
    """Insert one LogLine row. Never raises."""
    try:
        conn.execute(
            "INSERT INTO logs (ts, frame_id, entity_id, message) VALUES (?, ?, ?, ?)",
            (log.ts.isoformat(), log.frame_id, log.entity_id, log.message),
        )
        conn.commit()
        return True
    except Exception:
        logger.exception("write_log: failed to write log for frame_id=%r", getattr(log, "frame_id", "<unknown>"))
        return False


def list_alerts(conn: sqlite3.Connection, severity: str | None = None, status: str | None = None) -> list[dict]:
    """Return alert rows as plain dicts (`evidence_frames` decoded from JSON
    into a list, replacing the raw `evidence_frames_json` column), ordered by
    `ts`, optionally filtered by `severity`/`status` -- matches
    ARCHITECTURE.md's `GET /api/alerts?severity=&status=`. Never raises --
    returns `[]` on error."""
    try:
        sql = "SELECT * FROM alerts WHERE 1=1"
        params: list = []
        if severity:
            sql += " AND severity = ?"
            params.append(severity)
        if status:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY ts"
        cur = conn.execute(sql, params)
        cols = [d[0] for d in cur.description]
        rows = []
        for row in cur.fetchall():
            d = dict(zip(cols, row))
            d["evidence_frames"] = json.loads(d.pop("evidence_frames_json") or "[]")
            rows.append(d)
        return rows
    except Exception:
        logger.exception("list_alerts: query failed (severity=%r status=%r)", severity, status)
        return []


def list_entities(conn: sqlite3.Connection, cls: str | None = None) -> list[dict]:
    """Return entity rows as plain dicts (`zones` decoded from JSON,
    replacing `zones_json`), ordered by `last_seen`, optionally filtered by
    `cls` -- matches ARCHITECTURE.md §5's `list_entities(cls)` agent tool /
    `GET /api/entities`. Never raises -- returns `[]` on error."""
    try:
        sql = "SELECT * FROM entities WHERE 1=1"
        params: list = []
        if cls:
            sql += " AND cls = ?"
            params.append(cls)
        sql += " ORDER BY last_seen"
        cur = conn.execute(sql, params)
        cols = [d[0] for d in cur.description]
        rows = []
        for row in cur.fetchall():
            d = dict(zip(cols, row))
            d["zones"] = json.loads(d.pop("zones_json") or "[]")
            rows.append(d)
        return rows
    except Exception:
        logger.exception("list_entities: query failed (cls=%r)", cls)
        return []


def list_logs(conn: sqlite3.Connection, start: str | None = None, end: str | None = None) -> list[dict]:
    """Return log rows as plain dicts ordered by `ts`, optionally filtered by
    an inclusive ISO-8601 `start`/`end` range -- matches `GET /api/logs`.
    Never raises -- returns `[]` on error."""
    try:
        sql = "SELECT id, ts, frame_id, entity_id, message FROM logs WHERE 1=1"
        params: list = []
        if start:
            sql += " AND ts >= ?"
            params.append(start)
        if end:
            sql += " AND ts <= ?"
            params.append(end)
        sql += " ORDER BY ts"
        cur = conn.execute(sql, params)
        cols = ["id", "ts", "frame_id", "entity_id", "message"]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception:
        logger.exception("list_logs: query failed (start=%r end=%r)", start, end)
        return []


def get_entity(conn: sqlite3.Connection, entity_id: str) -> dict | None:
    """Return one entity row as a plain dict (`zones` decoded from JSON), or
    `None` if not found -- matches ARCHITECTURE.md §5's `get_entity(entity_id)`
    agent tool. Never raises."""
    try:
        cur = conn.execute("SELECT * FROM entities WHERE entity_id = ?", (entity_id,))
        row = cur.fetchone()
        if row is None:
            return None
        cols = [d[0] for d in cur.description]
        d = dict(zip(cols, row))
        d["zones"] = json.loads(d.pop("zones_json") or "[]")
        return d
    except Exception:
        logger.exception("get_entity: failed to read entity_id=%r", entity_id)
        return None


# ---------------------------------------------------------------------------
# Phase 4 (agent/summary.py, P4-3) append-only addition below this line.
# Column mapping follows the `summaries` DDL created (empty) by init_db()
# above -- see SCHEMA.md's "SQLite tables" section. Nothing above this line
# is modified; this is a new function only (same append-only style as the
# P3-5 section above).
# ---------------------------------------------------------------------------


def write_summary(
    conn: sqlite3.Connection,
    *,
    scope: str,
    start_ts: str | None,
    end_ts: str | None,
    text: str,
    source: str,
) -> bool:
    """Insert one `summaries` row -- `scope` is a free-form label
    (`agent/summary.py` uses `"hour"` for a per-hour summary and `"day"` for
    the day-level summary composed from the hours), `start_ts`/`end_ts` are
    ISO-8601 strings (or `None` when the summary spans "whatever is in the
    DB", matching `agent.tools.get_summary()`'s own optional `start`/`end`).
    `summaries.id` is left to SQLite's own rowid auto-assignment, so calling
    this more than once (e.g. regenerating the day's hourly summaries) simply
    appends new rows rather than requiring an upsert key -- `summaries` is a
    log of generated summaries, not a single canonical row per scope/range.
    Never raises: logs and returns False on a bad/malformed write."""
    try:
        conn.execute(
            "INSERT INTO summaries (scope, start_ts, end_ts, text, source) VALUES (?, ?, ?, ?, ?)",
            (scope, start_ts, end_ts, text, source),
        )
        conn.commit()
        return True
    except Exception:
        logger.exception("write_summary: failed to write scope=%r start_ts=%r end_ts=%r", scope, start_ts, end_ts)
        return False


def list_summaries(conn: sqlite3.Connection, scope: str | None = None) -> list[dict]:
    """Return summary rows as plain dicts, ordered by `start_ts` (then `id`
    to keep insertion order stable for same-`start_ts` rows), optionally
    filtered by `scope` (e.g. `"hour"` or `"day"`). Never raises -- returns
    `[]` on error."""
    try:
        sql = "SELECT id, scope, start_ts, end_ts, text, source FROM summaries WHERE 1=1"
        params: list = []
        if scope:
            sql += " AND scope = ?"
            params.append(scope)
        sql += " ORDER BY start_ts, id"
        cur = conn.execute(sql, params)
        cols = ["id", "scope", "start_ts", "end_ts", "text", "source"]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    except Exception:
        logger.exception("list_summaries: query failed (scope=%r)", scope)
        return []
