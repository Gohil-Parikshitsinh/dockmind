"""tests/test_agent_baseline.py — acceptance tests for agent/baseline.py (P4-8).

Each acceptance criterion from phases/PHASE_4_AGENT.md's P4-8 section gets at least one test:
  * the 01:30 unknown-vehicle-at-loading-dock alert (day1.yaml, SPEC.md §4 row 7) gets the
    pattern-of-life anomaly note, built against a real `run_scenario("day1")` DB's real alert.
  * a daytime delivery van at the same zone (loading_dock, SPEC.md §4 row 2, 09:15) does NOT
    get the note, because the 7-day baseline has routine loading_dock activity in that hour.
Plus unit tests for `generate_normal_days()` / `build_baseline()` determinism and shape.
"""
from __future__ import annotations

from datetime import datetime

import pytest

from agent.baseline import (
    Baseline,
    SEED,
    anomaly_notes,
    build_baseline,
    generate_normal_days,
)
from core.pipeline import run_scenario
from data.index import list_alerts
from shared.models import Alert, Severity


# ===========================================================================
# generate_normal_days() / build_baseline() -- determinism, shape, routine-only
# ===========================================================================
def test_generate_normal_days_is_deterministic():
    """Same seed -> byte-identical output, every time (phase brief: "seeded (deterministic)")."""
    first = generate_normal_days()
    second = generate_normal_days()
    assert first == second
    assert first == generate_normal_days(seed=SEED)


def test_generate_normal_days_has_no_night_hour_activity():
    """Routine-traffic-only: no (zone, hour) tuple falls in the night window (21:00-06:59) --
    "nothing at 01:30 unmarked/no-lights" per the task brief."""
    activity = generate_normal_days()
    night_hours = set(range(21, 24)) | set(range(0, 7))
    hours_seen = {hour for _zone, hour in activity}
    assert not (hours_seen & night_hours), f"unexpected night-hour activity: {hours_seen & night_hours}"


def test_generate_normal_days_covers_every_daytime_hour_for_every_zone():
    activity = generate_normal_days()
    zones_hours = {(zone, hour) for zone, hour in activity}
    for hour in range(7, 21):
        assert ("loading_dock", hour) in zones_hours
        assert ("main_gate", hour) in zones_hours


def test_build_baseline_returns_baseline_with_expected_shape():
    baseline = build_baseline()
    assert isinstance(baseline, Baseline)
    assert baseline.num_days == 7
    # loading_dock has routine daytime activity (used by the 09:15 case below).
    assert baseline.counts.get(("loading_dock", 9), 0) > 0
    # loading_dock has NO activity at 01:00 (used by the 01:30 case below).
    assert baseline.counts.get(("loading_dock", 1), 0) == 0


def test_build_baseline_is_deterministic_across_calls():
    assert build_baseline().counts == build_baseline().counts


# ===========================================================================
# anomaly_notes() -- unit tests against hand-built Alert objects
# ===========================================================================
def _make_alert(*, rule_id: str, zone_id: str | None, ts: datetime, severity: Severity = Severity.medium) -> Alert:
    return Alert(
        alert_id="A-TEST",
        ts=ts,
        rule_id=rule_id,
        severity=severity,
        category="security",
        entity_id=None,
        zone_id=zone_id,
        message="test alert",
        explanation="test",
        recommendation="test",
        evidence_frames=["F-000001"],
        telemetry_id=None,
        confidence=0.8,
        dedup_key=f"{rule_id}|None|{zone_id}",
    )


def test_anomaly_notes_none_when_zone_id_is_none():
    baseline = build_baseline()
    alert = _make_alert(rule_id="unknown_vehicle_night", zone_id=None, ts=datetime(2026, 12, 29, 1, 30))
    assert anomaly_notes(alert, baseline) is None


def test_anomaly_notes_flags_night_loading_dock_as_anomalous():
    baseline = build_baseline()
    alert = _make_alert(
        rule_id="unknown_vehicle_night", zone_id="loading_dock", ts=datetime(2026, 12, 29, 1, 30)
    )
    note = anomaly_notes(alert, baseline)
    assert note is not None
    assert "loading dock" in note
    assert "01:00-04:00" in note
    assert "7 days" in note
    assert "vehicle" in note


def test_anomaly_notes_none_for_routine_daytime_loading_dock():
    baseline = build_baseline()
    alert = _make_alert(rule_id="repeat_vehicle", zone_id="loading_dock", ts=datetime(2026, 12, 28, 9, 15))
    assert anomaly_notes(alert, baseline) is None


# ===========================================================================
# Acceptance: real alerts from a real run_scenario("day1") run
# ===========================================================================
def test_01_30_unknown_vehicle_alert_gets_the_anomaly_note(tmp_path):
    """SPEC.md §4 row 7 / phase brief acceptance: the 01:30 unknown vehicle at loading_dock
    gets the pattern-of-life note. Built against a real run_scenario("day1") DB's real alert,
    reading its real zone_id/ts (not a hand-built fixture)."""
    db_path = tmp_path / "day1.db"
    run_scenario("day1", db_path=db_path)

    import sqlite3

    conn = sqlite3.connect(str(db_path))
    try:
        rows = list_alerts(conn)
    finally:
        conn.close()

    # day1.yaml fires unknown_vehicle_night twice: a grey sedan at main_gate (22:35, ground
    # truth frame seq 114) and the unmarked van at loading_dock (01:30, ground truth frame
    # seq 139, SPEC.md §4 row 7 -- the one this test is about). Select by zone_id, not just
    # by index, so this test is unambiguous about which of the two real alerts it checks.
    night_vehicle_alerts = [
        r for r in rows if r["rule_id"] == "unknown_vehicle_night" and r["zone_id"] == "loading_dock"
    ]
    assert night_vehicle_alerts, "expected an unknown_vehicle_night alert at loading_dock from day1"

    alert_row = night_vehicle_alerts[0]
    alert = Alert(**alert_row)
    assert alert.zone_id == "loading_dock"
    assert alert.ts.hour == 1  # 01:30 -> hour 1
    assert alert.ts.minute == 30

    baseline = build_baseline()
    note = anomaly_notes(alert, baseline)

    assert note is not None
    assert note == "First vehicle at loading dock between 01:00-04:00 in 7 days."


def test_09_15_daytime_delivery_van_does_not_get_the_note():
    """SPEC.md §4 row 2: 09:15 delivery van at loading_dock, during a baseline-normal hour.
    day1.yaml's own ground truth for this frame (seq 15) has expected_alert_rule: null -- the
    rules engine never fires an alert for it at all -- so this is checked by constructing an
    Alert with this case's real zone_id/ts (loading_dock, 09:15) rather than pulling a row that
    does not exist in the alerts table; the whole point of this test is that pattern-of-life
    annotation would correctly say "routine" for this zone-hour even if a caller asked."""
    alert = _make_alert(
        rule_id="unknown_vehicle_night",  # rule_id irrelevant here; only zone/hour matter
        zone_id="loading_dock",
        ts=datetime(2026, 12, 28, 9, 15),
    )
    baseline = build_baseline()
    assert anomaly_notes(alert, baseline) is None


def test_anomaly_notes_never_mutates_the_alert():
    baseline = build_baseline()
    alert = _make_alert(
        rule_id="unknown_vehicle_night", zone_id="loading_dock", ts=datetime(2026, 12, 29, 1, 30)
    )
    before = alert.model_dump()
    anomaly_notes(alert, baseline)
    assert alert.model_dump() == before
