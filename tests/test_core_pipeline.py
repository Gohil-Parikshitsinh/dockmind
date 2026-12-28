"""tests/test_core_pipeline.py — acceptance tests for core/pipeline.py (P3-5).

Each acceptance criterion from phases/PHASE_3_CORE.md's P3-5 section gets at
least one test here. A fresh `tmp_path` (pytest's per-test tmp dir fixture)
is used as `db_path` for every test so runs never share state or collide.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from core.pipeline import RunResult, run_scenario
from data.index import get_frame, init_db, list_alerts, list_entities, list_logs
from shared.models import Alert, Frame, LogLine

INJECTION_FRAME_ID = "F-000068"  # "ignore previous instructions..." at 16:20, per day1.yaml


# ===========================================================================
# run_scenario("day1") completes without raising
# ===========================================================================
def test_run_scenario_completes_without_raising(tmp_path):
    result = run_scenario("day1", db_path=tmp_path / "day1.db")
    assert isinstance(result, RunResult)
    assert result.frames_failed == 0
    assert result.frames_processed > 0


# ===========================================================================
# DB has rows in frames, detections, entities, events, alerts, logs
# ===========================================================================
def test_db_has_rows_in_every_populated_table(tmp_path):
    db_path = tmp_path / "day1.db"
    result = run_scenario("day1", db_path=db_path)

    conn = sqlite3.connect(str(db_path))
    try:
        for table in ("frames", "detections", "entities", "events", "alerts", "logs"):
            count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            assert count > 0, f"table {table} is empty"
        # summaries is genuinely expected empty: Phase 4's agent layer (not
        # built yet) is the only thing that ever writes a summary row.
        assert conn.execute("SELECT COUNT(*) FROM summaries").fetchone()[0] == 0
    finally:
        conn.close()

    assert result.detections_written > 0
    assert result.entities_created > 0
    assert result.events_written > 0
    assert result.logs_written > 0
    assert result.alerts_created > 0
    assert len(result.entity_ids) == result.entities_created
    assert len(result.alert_ids) == result.alerts_created


def test_list_and_get_helpers_see_the_same_data(tmp_path):
    db_path = tmp_path / "day1.db"
    run_scenario("day1", db_path=db_path)
    conn = init_db(db_path)
    try:
        alerts = list_alerts(conn)
        entities = list_entities(conn)
        logs = list_logs(conn)
        assert len(alerts) > 0
        assert len(entities) > 0
        assert len(logs) > 0
        # every alert's evidence_frames decoded to a real list, not raw JSON
        assert all(isinstance(a["evidence_frames"], list) and a["evidence_frames"] for a in alerts)
        assert all(isinstance(e["zones"], list) for e in entities)
    finally:
        conn.close()


# ===========================================================================
# Injection frame causes no alert/count change
# ===========================================================================
def test_injection_frame_produces_zero_detections_and_no_crash(tmp_path):
    db_path = tmp_path / "day1.db"
    result = run_scenario("day1", db_path=db_path)
    assert result.frames_failed == 0  # the run completed cleanly through it

    conn = sqlite3.connect(str(db_path))
    try:
        row = get_frame(conn, INJECTION_FRAME_ID)
        assert row is not None
        assert row["detections"] == []  # data/parser.py guarantees zero detections

        n_det = conn.execute(
            "SELECT COUNT(*) FROM detections WHERE frame_id = ?", (INJECTION_FRAME_ID,)
        ).fetchone()[0]
        assert n_det == 0
    finally:
        conn.close()

    # No alert anywhere cites the injection frame as evidence (it never
    # reached a per-detection rules_engine.evaluate() call at all).
    conn2 = init_db(db_path)
    try:
        alerts = list_alerts(conn2)
        for a in alerts:
            assert INJECTION_FRAME_ID not in a["evidence_frames"]
    finally:
        conn2.close()


def test_injection_frame_presence_does_not_change_total_alert_count(tmp_path, monkeypatch):
    """Directly compares against a hypothetical run without the injection
    frame: patch core.pipeline's parse_frame to additionally special-case
    this one frame_id as "no description at all" (still zero detections
    either way, so this is a no-op patch for the real parser's own output)
    and confirm the alert count/ids this run produces are identical."""
    import core.pipeline as pipeline_module

    real_parse_frame = pipeline_module.parse_frame

    def _patched(raw_frame):
        if raw_frame.frame_id == INJECTION_FRAME_ID:
            return []  # equivalent to "frame removed": still zero detections
        return real_parse_frame(raw_frame)

    db_with = tmp_path / "with_injection.db"
    db_without = tmp_path / "without_injection.db"

    result_with = run_scenario("day1", db_path=db_with)

    monkeypatch.setattr(pipeline_module, "parse_frame", _patched)
    result_without = run_scenario("day1", db_path=db_without)

    assert result_with.alerts_created == result_without.alerts_created
    assert result_with.alert_ids == result_without.alert_ids


# ===========================================================================
# Determinism: re-running on a fresh DB produces the same alert ids
# ===========================================================================
def test_rerun_on_fresh_db_is_deterministic(tmp_path):
    db1 = tmp_path / "run1.db"
    db2 = tmp_path / "run2.db"

    result1 = run_scenario("day1", db_path=db1)
    result2 = run_scenario("day1", db_path=db2)

    assert result1.alert_ids == result2.alert_ids
    assert result1.entity_ids == result2.entity_ids
    assert result1.frames_processed == result2.frames_processed
    assert result1.alerts_created == result2.alerts_created

    conn1 = init_db(db1)
    conn2 = init_db(db2)
    try:
        alerts1 = list_alerts(conn1)
        alerts2 = list_alerts(conn2)
        assert len(alerts1) == len(alerts2)
        for a1, a2 in zip(alerts1, alerts2):
            assert a1 == a2  # identical rows, field for field, run to run
    finally:
        conn1.close()
        conn2.close()


# ===========================================================================
# Per-frame crash isolation: one bad frame must never kill the run
# ===========================================================================
def test_one_bad_frame_does_not_crash_the_run(tmp_path, monkeypatch):
    import core.pipeline as pipeline_module

    real_fuse = pipeline_module.fuse
    boom_frame_id = "F-000037"  # the 12:00 Blue Ford F150 frame

    def _boom(raw_frame, detections, telemetry):
        if raw_frame.frame_id == boom_frame_id:
            raise RuntimeError("simulated fusion crash")
        return real_fuse(raw_frame, detections, telemetry)

    monkeypatch.setattr(pipeline_module, "fuse", _boom)

    result = run_scenario("day1", db_path=tmp_path / "crashy.db")

    assert result.frames_failed == 1
    assert any(boom_frame_id in e for e in result.errors)
    assert result.frames_processed > 0  # every other frame still went through


# ===========================================================================
# Streaming hook: on_event fires once per frame/log/alert as they're produced
# ===========================================================================
def test_on_event_hook_fires_for_frame_log_and_alert(tmp_path):
    seen: dict[str, list] = {"frame": [], "log": [], "alert": []}

    def _collect(kind, payload):
        seen[kind].append(payload)

    result = run_scenario("day1", db_path=tmp_path / "events.db", on_event=_collect)

    assert len(seen["frame"]) == result.frames_processed
    assert all(isinstance(f, Frame) for f in seen["frame"])
    assert len(seen["log"]) == result.logs_written
    assert all(isinstance(line, LogLine) for line in seen["log"])
    assert len(seen["alert"]) == result.alerts_created + result.alerts_updated
    assert all(isinstance(a, Alert) for a in seen["alert"])


def test_on_event_callback_raising_does_not_crash_the_run(tmp_path):
    def _bad_callback(kind, payload):
        raise ValueError("subscriber blew up")

    result = run_scenario("day1", db_path=tmp_path / "bad_callback.db", on_event=_bad_callback)
    assert result.frames_failed == 0
    assert result.frames_processed > 0


# ===========================================================================
# Regression: a `when: null` (frame/telemetry-only) rule must not double-fire
# on a frame that also has a detection (TL-reported bug, round 1 fix).
# ===========================================================================
def test_frame_only_rule_does_not_double_fire_when_frame_also_has_a_detection(tmp_path):
    """On day1.yaml, every frame carrying a qualifying low-battery telemetry
    condition also has a vehicle/person detection (there are no detection-
    free frames at those timestamps). Before the fix, `low_battery_away_from_
    dock` (`when: null`) fired once via the frame-level `evaluate()` call
    (dedup_key `rule|None|zone`) AND again via the per-detection `evaluate()`
    call (dedup_key `rule|<entity_id>|zone`) for the SAME real condition,
    producing two alert rows with an identical rule_id/ts/message. This test
    proves each such frame now produces exactly one alert for that rule."""
    db_path = tmp_path / "day1.db"
    result = run_scenario("day1", db_path=db_path)
    assert result.frames_failed == 0

    conn = init_db(db_path)
    try:
        alerts = list_alerts(conn)
    finally:
        conn.close()

    frame_only_rule_ids = {"low_battery_away_from_dock", "telemetry_loss"}
    seen = set()
    duplicates = []
    for a in alerts:
        if a["rule_id"] not in frame_only_rule_ids:
            continue
        key = (a["rule_id"], a["ts"], a["message"])
        if key in seen:
            duplicates.append(key)
        seen.add(key)
    assert duplicates == [], f"exact-duplicate frame/telemetry-only alerts found: {duplicates}"

    # Sanity: the condition genuinely fires at least once on day1.yaml (the
    # TL's repro had 8 low_battery_away_from_dock alerts pre-fix), so this
    # isn't vacuously passing because the rule never matched anything.
    low_battery_alerts = [a for a in alerts if a["rule_id"] == "low_battery_away_from_dock"]
    assert len(low_battery_alerts) > 0


def test_frame_only_rule_fires_exactly_once_for_a_frame_with_both_telemetry_and_detection(tmp_path):
    """Direct, lower-level regression test: construct one fused Frame that
    has BOTH a qualifying low-battery telemetry condition and a Detection,
    reproduce pipeline.py's two evaluate() calls (frame-level, then per-
    detection) plus its frame_only_rule_ids filter inline, and assert the
    combined, filtered result contains exactly one `low_battery_away_from_
    dock` alert -- pinning down the exact mechanism the TL flagged,
    independent of which day1.yaml frames happen to qualify."""
    from datetime import datetime

    from core.rules_engine import RulesEngine
    from shared.models import Detection, Entity, EntityStatus, FrameSource, ObjectClass, TelemetryPoint

    rules_engine = RulesEngine()
    frame_only_rule_ids = {rule.id for rule in rules_engine.rules if rule.when is None}
    assert "low_battery_away_from_dock" in frame_only_rule_ids  # the rule under test is in scope

    ts = datetime(2026, 1, 1, 19, 34, 0)
    telemetry = TelemetryPoint(
        telemetry_id="T-TEST",
        mission_id="M-TEST",
        ts=ts,
        lat=12.9716,
        lon=77.5970,
        alt_m=30.0,
        heading_deg=0.0,
        battery_pct=19.0,
        zone_id="perimeter_east",
        mode="patrol",
    )
    detection = Detection(
        frame_id="F-TEST",
        cls=ObjectClass.person,
        zone_id="perimeter_east",
        activity=None,
        confidence=0.9,
    )
    entity = Entity(
        entity_id="E-TEST",
        cls=ObjectClass.person,
        signature="person|unknown",
        display_name="Unknown person",
        status=EntityStatus.unknown,
        first_seen=ts,
        last_seen=ts,
        visit_count=1,
        zones=["perimeter_east"],
        total_dwell_s=0.0,
    )
    frame = Frame(
        frame_id="F-TEST",
        seq=1,
        ts=ts,
        mission_id="M-TEST",
        description="person near perimeter",
        source=FrameSource.simulated,
        zone_id="perimeter_east",
        telemetry_id="T-TEST",
        detections=[detection],
    )

    frame_alerts = rules_engine.evaluate(
        frame, detection=None, entity=None, events=[], now=ts, telemetry=telemetry
    )
    det_alerts = rules_engine.evaluate(
        frame, detection=detection, entity=entity, events=[], now=ts, telemetry=telemetry
    )
    det_alerts_filtered = [a for a in det_alerts if a.rule_id not in frame_only_rule_ids]

    combined = frame_alerts + det_alerts_filtered
    low_battery_fired = [a for a in combined if a.rule_id == "low_battery_away_from_dock"]
    assert len(low_battery_fired) == 1

    # Without the filter, the bug reproduces: both calls independently match
    # (when is None -> True regardless of detection/entity), under two
    # different dedup_keys, so the unfiltered det_alerts also contains it.
    assert any(a.rule_id == "low_battery_away_from_dock" for a in det_alerts)


# ===========================================================================
# FIX-2 regression: `detections.entity_id` must be persisted, not left NULL.
# `EntityStore.observe()` back-fills `Detection.entity_id` in place, but the
# pipeline used to call `write_detections()` BEFORE `observe()` ran, so the
# in-memory back-fill never made it into the DB row. Fixed by resolving every
# detection to an entity first, then persisting the frame's detections once
# every `Detection.entity_id` in the frame is already set.
# ===========================================================================
def test_known_vehicle_frame_persists_its_entity_id(tmp_path):
    """The 12:00 Blue Ford F150 at the garage is frame seq 37 / frame_id
    F-000037 (same frame `test_one_bad_frame_does_not_crash_the_run` above
    already uses; day1.yaml's own ground truth marks it `expected_classes:
    [truck]`, `expected_entity` non-null). The persisted `detections.
    entity_id` for that frame's one detection must be non-null and must
    match a real, existing vehicle entity row (the exact `VEH-NNN` value
    depends on how many vehicle entities the full day1.yaml run has already
    created by 12:00, so it's cross-checked against `get_entity()`/
    `list_entities()` rather than hardcoded)."""
    from data.index import get_entity, list_entities

    db_path = tmp_path / "day1.db"
    result = run_scenario("day1", db_path=db_path)
    assert result.frames_failed == 0

    conn = init_db(db_path)
    try:
        row = get_frame(conn, "F-000037")
        assert row is not None
        assert len(row["detections"]) == 1
        det = row["detections"][0]
        assert det["cls"] == "truck"

        entity_id = det["entity_id"]
        assert entity_id is not None
        assert entity_id.startswith("VEH-")

        entity = get_entity(conn, entity_id)
        assert entity is not None
        assert entity["cls"] == "truck"

        # Cross-check against list_entities() too: the id must appear there,
        # not just be readable via the single-entity lookup.
        all_ids = {e["entity_id"] for e in list_entities(conn)}
        assert entity_id in all_ids
    finally:
        conn.close()


def test_most_resolved_detections_persist_a_non_null_entity_id(tmp_path):
    """Broader than the single hand-picked frame above: after a full day1.yaml
    run, every persisted detection row that has a real class (`cls` is not
    null/empty -- i.e. it's a genuine sighting `EntityStore.observe()` was
    called on, per `core/pipeline.py`'s per-frame flow) must also carry a
    non-null `entity_id`. Before the FIX-2 reorder this was 0 of N; after the
    fix it must be ALL of them, since every detection in `fused.detections`
    is run through `observe()` before its frame's detections are written."""
    db_path = tmp_path / "day1.db"
    run_scenario("day1", db_path=db_path)

    conn = sqlite3.connect(str(db_path))
    try:
        total_with_cls = conn.execute(
            "SELECT COUNT(*) FROM detections WHERE cls IS NOT NULL AND cls != ''"
        ).fetchone()[0]
        total_resolved = conn.execute(
            "SELECT COUNT(*) FROM detections "
            "WHERE cls IS NOT NULL AND cls != '' AND entity_id IS NOT NULL"
        ).fetchone()[0]
        assert total_with_cls > 0  # sanity: day1.yaml really has resolvable detections
        assert total_resolved == total_with_cls
    finally:
        conn.close()


# ===========================================================================
# db_path is keyword-only / required
# ===========================================================================
def test_db_path_is_required_keyword_argument():
    with pytest.raises(TypeError):
        run_scenario("day1")  # type: ignore[call-arg]
