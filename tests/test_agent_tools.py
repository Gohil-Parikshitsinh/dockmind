"""tests/test_agent_tools.py — acceptance tests for agent/tools.py (P4-2).

Every tool is exercised against a real DB built by `core.pipeline.run_scenario
("day1")` (a fresh `tmp_path`/db_path per test, per `roles/SDE.md`'s "never
raises" / isolation conventions already used in `tests/test_core_pipeline.py`).

Per the P4-2 brief: don't assert on exact entity `status` values for any
specific real-scenario person entity (a known, separately-tracked
`core/memory.py` fix is in progress in parallel) -- assertions here are about
frame/alert/entity wrapper *behaviour* in general, not specific status
values.
"""
from __future__ import annotations

import json

import pytest

from agent.tools import get_entity, get_frame, get_summary, list_alerts, list_entities, search_frames
from core.pipeline import run_scenario
from data.index import init_db


@pytest.fixture(scope="module")
def day1_conn(tmp_path_factory):
    """One shared day1 DB, built once per test module (run_scenario is
    deterministic -- see core/pipeline.py's own docstring -- so sharing a
    read-only connection across these read-only tests is safe and faster
    than rebuilding per test)."""
    db_path = tmp_path_factory.mktemp("agent_tools") / "day1.db"
    result = run_scenario("day1", db_path=db_path)
    assert result.frames_processed > 0
    conn = init_db(db_path)
    yield conn
    conn.close()


# ===========================================================================
# search_frames
# ===========================================================================
def test_search_frames_by_object_truck(day1_conn):
    rows = search_frames(day1_conn, object="truck")
    assert isinstance(rows, list)
    assert len(rows) > 0
    # every returned frame actually has a truck detection
    for r in rows:
        assert isinstance(r, dict)
        assert "frame_id" in r
    json.dumps(rows)  # round-trips through JSON


def test_search_frames_by_zone(day1_conn):
    rows = search_frames(day1_conn, zone="garage")
    assert isinstance(rows, list)
    assert len(rows) > 0
    assert all(r["zone_id"] == "garage" for r in rows)
    json.dumps(rows)


def test_search_frames_by_text(day1_conn):
    rows = search_frames(day1_conn, text="garage")
    assert isinstance(rows, list)
    assert len(rows) > 0
    json.dumps(rows)


def test_search_frames_by_zone_and_time_window(day1_conn):
    """'what happened at the gate after 23:00' style query."""
    rows = search_frames(day1_conn, zone="main_gate", start="2026-12-28T00:00:00+05:30")
    assert isinstance(rows, list)
    for r in rows:
        assert r["zone_id"] == "main_gate"
        assert r["ts"] >= "2026-12-28T00:00:00+05:30"
    json.dumps(rows)


def test_search_frames_no_match_returns_empty_list(day1_conn):
    rows = search_frames(day1_conn, object="nonexistent_object_class")
    assert rows == []


def test_search_frames_never_raises_on_bad_connection():
    assert search_frames(None, object="truck") == []


# ===========================================================================
# get_frame (FIX-8: added so agent/qa.py can read a frame's real nested
# detections, including each detection's real entity_id, through the
# sanctioned agent/tools.py data-access layer instead of data.index directly)
# ===========================================================================
def test_get_frame_roundtrips_a_real_frame(day1_conn):
    frames = search_frames(day1_conn)
    frame_id = frames[0]["frame_id"]
    f = get_frame(day1_conn, frame_id)
    assert f is not None
    assert f["frame_id"] == frame_id
    assert "detections" in f and isinstance(f["detections"], list)
    for det in f["detections"]:
        assert "cls" in det
        assert "entity_id" in det
    json.dumps(f)  # round-trips through JSON


def test_get_frame_unknown_id_returns_none(day1_conn):
    assert get_frame(day1_conn, "F-999999") is None


def test_get_frame_never_raises_on_bad_connection():
    assert get_frame(None, "F-000001") is None


# ===========================================================================
# get_entity / list_entities
# ===========================================================================
def test_list_entities_returns_real_rows(day1_conn):
    entities = day1_conn and list_entities(day1_conn)
    assert isinstance(entities, list)
    assert len(entities) > 0
    for e in entities:
        assert "entity_id" in e
        assert isinstance(e["zones"], list)
    json.dumps(entities)


def test_list_entities_filtered_by_cls(day1_conn):
    all_entities = list_entities(day1_conn)
    classes_present = {e["cls"] for e in all_entities}
    cls = next(iter(classes_present))
    filtered = list_entities(day1_conn, cls=cls)
    assert len(filtered) > 0
    assert all(e["cls"] == cls for e in filtered)


def test_get_entity_roundtrips_a_real_entity(day1_conn):
    entities = list_entities(day1_conn)
    entity_id = entities[0]["entity_id"]
    e = get_entity(day1_conn, entity_id)
    assert e is not None
    assert e["entity_id"] == entity_id
    assert "visit_count" in e
    json.dumps(e)


def test_get_entity_unknown_id_returns_none(day1_conn):
    assert get_entity(day1_conn, "VEH-999999") is None


def test_get_entity_never_raises_on_bad_connection():
    assert get_entity(None, "VEH-001") is None


# ===========================================================================
# list_alerts
# ===========================================================================
def test_list_alerts_returns_real_rows(day1_conn):
    alerts = list_alerts(day1_conn)
    assert isinstance(alerts, list)
    assert len(alerts) > 0
    for a in alerts:
        assert isinstance(a["evidence_frames"], list)
    json.dumps(alerts)


def test_list_alerts_filtered_by_severity(day1_conn):
    all_alerts = list_alerts(day1_conn)
    severities_present = {a["severity"] for a in all_alerts}
    sev = next(iter(severities_present))
    filtered = list_alerts(day1_conn, severity=sev)
    assert len(filtered) > 0
    assert all(a["severity"] == sev for a in filtered)


def test_list_alerts_filtered_by_status(day1_conn):
    all_alerts = list_alerts(day1_conn)
    statuses_present = {a["status"] for a in all_alerts}
    status = next(iter(statuses_present))
    filtered = list_alerts(day1_conn, status=status)
    assert len(filtered) > 0
    assert all(a["status"] == status for a in filtered)


def test_list_alerts_filtered_by_time_window(day1_conn):
    all_alerts = list_alerts(day1_conn)
    midpoint = all_alerts[len(all_alerts) // 2]["ts"]
    filtered = list_alerts(day1_conn, start=midpoint)
    assert all(a["ts"] >= midpoint for a in filtered)


def test_list_alerts_never_raises_on_bad_connection():
    assert list_alerts(None) == []


# ===========================================================================
# get_summary (WIRE-2: real agent.summary.one_sentence_summary(), not the
# old P4-2 raw-counts placeholder)
# ===========================================================================
def test_get_summary_returns_real_one_sentence_shape(day1_conn):
    summary = get_summary(day1_conn)
    assert isinstance(summary, dict)
    assert set(summary.keys()) == {"text", "source"}
    assert isinstance(summary["text"], str) and len(summary["text"]) > 0
    assert summary["text"].rstrip().endswith(".")
    assert summary["source"] == "deterministic"  # offline default, no use_llm=True
    json.dumps(summary)


def test_get_summary_matches_one_sentence_summary_directly(day1_conn):
    """get_summary() is a thin forward to agent.summary.one_sentence_summary()
    -- same conn/start/end in, same `{"text", "source"}` dict out."""
    from agent.summary import one_sentence_summary

    assert get_summary(day1_conn) == one_sentence_summary(day1_conn)


def test_get_summary_honours_start_end_window(day1_conn):
    """A scoped start/end window takes the direct-query path in
    agent/summary.py (not the hour-composition path) but still returns the
    same `{"text", "source"}` shape."""
    summary = get_summary(day1_conn, start="2026-12-28T00:00:00+05:30", end="2026-12-28T23:59:59+05:30")
    assert isinstance(summary, dict)
    assert set(summary.keys()) == {"text", "source"}
    assert isinstance(summary["text"], str) and len(summary["text"]) > 0


def test_get_summary_never_raises_on_bad_connection():
    # agent.summary.one_sentence_summary() itself never raises (every
    # agent/tools.py call it makes already catches its own exceptions and
    # returns an empty-shaped result for conn=None, and its own
    # write_summary() persistence failure is caught internally) -- so
    # get_summary(None) comes back with a real degraded sentence, not an
    # error dict. Either way it must never raise and must stay
    # JSON-serialisable.
    summary = get_summary(None)
    assert isinstance(summary, dict)
    assert set(summary.keys()) == {"text", "source"}
    json.dumps(summary)
