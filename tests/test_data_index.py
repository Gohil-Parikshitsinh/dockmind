"""Tests for data/index.py: build a SQLite index from the generated day1 data
and run the exact "must-work queries" from SCHEMA.md.

Building a Frame (raw + fusion + detections) from a RawFrame is core/fusion.py's
job in Phase 3, which doesn't exist yet. The tiny pairing helper below (nearest
telemetry by ts, zone_id taken from the parser's own detection) is test glue
only, so data/index.py itself stays pure storage/query code.
"""
import tempfile
from pathlib import Path

import pytest

from data.generator import load_scenario
from data.index import get_frame, init_db, query_frames, write_detections, write_frame, write_telemetry
from data.parser import parse_frame
from shared.models import Frame

FRAMES, TELEMETRY, _ = load_scenario()
TELEM_BY_FRAME_SEQ = {int(t.telemetry_id.split("-")[1]): t for t in TELEMETRY}


def _build_frame(raw_frame, detections) -> Frame:
    """Minimal frame+fusion stand-in for test purposes only (see module docstring):
    zone_id from the first detection if any, else None; telemetry_id is the
    same-seq telemetry point (every frame has exactly one, ts-aligned, so the
    nearest-in-time pairing is trivially itself)."""
    zone_id = detections[0].zone_id if detections else None
    telemetry = TELEM_BY_FRAME_SEQ.get(raw_frame.seq)
    return Frame(
        frame_id=raw_frame.frame_id,
        seq=raw_frame.seq,
        ts=raw_frame.ts,
        mission_id=raw_frame.mission_id,
        description=raw_frame.description,
        source=raw_frame.source,
        zone_id=zone_id,
        telemetry_id=telemetry.telemetry_id if telemetry else None,
        detections=detections,
    )


@pytest.fixture(scope="module")
def conn():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "day1_test.db"
        c = init_db(db_path)
        for tp in TELEMETRY:
            write_telemetry(c, tp)
        for raw_frame in FRAMES:
            detections = parse_frame(raw_frame)
            frame = _build_frame(raw_frame, detections)
            write_frame(c, frame)
            write_detections(c, frame.frame_id, detections)
        yield c
        c.close()


def test_init_db_creates_all_tables(conn):
    cur = conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")
    names = {row[0] for row in cur.fetchall()}
    for table in ["telemetry", "frames", "detections", "entities", "events", "alerts", "logs", "summaries", "frames_fts"]:
        assert table in names


def test_wal_mode_enabled(conn):
    mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert mode.lower() == "wal"


def test_all_frames_and_telemetry_written(conn):
    assert conn.execute("SELECT COUNT(*) FROM frames").fetchone()[0] == len(FRAMES)
    assert conn.execute("SELECT COUNT(*) FROM telemetry").fetchone()[0] == len(TELEMETRY)


def test_get_frame_returns_frame_with_detections(conn):
    truck_frame = next(f for f in FRAMES if "Ford F150" in f.description)
    row = get_frame(conn, truck_frame.frame_id)
    assert row is not None
    assert row["frame_id"] == truck_frame.frame_id
    assert len(row["detections"]) == 1
    assert row["detections"][0]["cls"] == "truck"


def test_get_frame_missing_id_returns_none(conn):
    assert get_frame(conn, "F-999999") is None


def test_must_work_query_show_all_truck_events(conn):
    rows = query_frames(conn, object="truck")
    assert len(rows) >= 2  # the two F150 sightings, at minimum
    tss = [r["ts"] for r in rows]
    assert tss == sorted(tss)
    descriptions = " ".join(r["description"] for r in rows).lower()
    assert "f150" in descriptions or "f-150" in descriptions


def test_must_work_query_gate_after_2300(conn):
    rows = query_frames(conn, zone="main_gate", start="2026-12-28T23:00:00+05:30")
    assert len(rows) >= 1
    for r in rows:
        assert r["zone_id"] == "main_gate"
        assert r["ts"] >= "2026-12-28T23:00:00+05:30"
    first3 = [(r["frame_id"], r["ts"]) for r in rows[:3]]
    assert all(fid.startswith("F-") for fid, _ in first3)


def test_must_work_query_fts_fence(conn):
    rows = query_frames(conn, text="fence")
    assert len(rows) >= 1
    for r in rows:
        assert "fence" in r["description"].lower()


def test_write_frame_bad_record_does_not_raise(conn):
    class NotAFrame:
        frame_id = "F-BAD"
        seq = "not-an-int"  # malformed on purpose

    # write_frame must log and return False, never raise
    result = write_frame(conn, NotAFrame())
    assert result is False


def test_write_telemetry_bad_record_does_not_raise(conn):
    class NotATelemetry:
        telemetry_id = None

    result = write_telemetry(conn, NotATelemetry())
    assert result is False
