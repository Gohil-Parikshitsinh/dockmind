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
