"""tests/test_core_rules.py — acceptance tests for core/rules_engine.py (P3-3).

Style mirrors tests/test_core_memory.py: Detection/Entity/Event/Frame/
TelemetryPoint objects are constructed directly (no dependency on the
concurrently-built core/logger.py or the not-yet-built core/pipeline.py),
and the rules under test are the actual shipped `core/rules/*.yaml` files
loaded through `load_rules()` unless a test needs a single isolated rule, in
which case a `RuleSpec` list is handed to `RulesEngine(rules=...)` directly.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.rules_engine import (
    RuleSpec,
    RulesEngine,
    TimeWindowSpec,
    _ordinal,
    load_rules,
    time_in_window,
)
from shared.models import (
    AlertStatus,
    Detection,
    Entity,
    EntityStatus,
    Frame,
    FrameSource,
    ObjectClass,
    Severity,
    TelemetryPoint,
)

TZ = timezone(timedelta(hours=5, minutes=30))
ALL_RULES = load_rules()
RULES_BY_ID = {r.id: r for r in ALL_RULES}


def _ts(hh, mm, day=28, ss=0):
    return datetime(2026, 12, day, hh, mm, ss, tzinfo=TZ)


def _frame(frame_id="F-000001", ts=None, zone_id=None, telemetry_id=None, mission_id="M-01") -> Frame:
    return Frame(
        frame_id=frame_id,
        seq=1,
        ts=ts or _ts(12, 0),
        mission_id=mission_id,
        description="irrelevant: rules never read frame text",
        source=FrameSource.simulated,
        zone_id=zone_id,
        telemetry_id=telemetry_id,
    )


def _det(cls, zone_id, confidence=0.9, activity=None, frame_id="F-000001") -> Detection:
    return Detection(frame_id=frame_id, cls=cls, zone_id=zone_id, confidence=confidence, activity=activity)


def _entity(cls=ObjectClass.person, status=EntityStatus.unknown, entity_id="PER-001",
            total_dwell_s=0.0, visit_count=1, first_seen=None, last_seen=None) -> Entity:
    ts0 = first_seen or _ts(0, 0)
    return Entity(
        entity_id=entity_id,
        cls=cls,
        signature=f"{cls.value}|test",
        display_name="Test Entity",
        status=status,
        first_seen=ts0,
        last_seen=last_seen or ts0,
        visit_count=visit_count,
        zones=[],
        total_dwell_s=total_dwell_s,
    )


def _telemetry(ts, battery_pct=90.0, mode="patrol", zone_id=None, telemetry_id="T-000001") -> TelemetryPoint:
    return TelemetryPoint(
        telemetry_id=telemetry_id, mission_id="M-01", ts=ts, lat=0.0, lon=0.0, alt_m=30.0,
        heading_deg=0.0, battery_pct=battery_pct, zone_id=zone_id, mode=mode,
    )


def _engine(rule_id: str) -> RulesEngine:
    """A fresh engine loaded with only the one named shipped rule, so tests
    can assert firing without cross-rule interference."""
    return RulesEngine(rules=[RULES_BY_ID[rule_id]])


# ===========================================================================
# RuleSpec / loader
# ===========================================================================
def test_load_rules_ships_exactly_nine_rules():
    ids = {r.id for r in ALL_RULES}
    assert ids == {
        "loitering_night", "restricted_zone_intrusion", "repeat_vehicle",
        "unknown_vehicle_night", "perimeter_climbing",
        "fire_smoke", "person_down", "low_battery_away_from_dock", "telemetry_loss",
    }


def test_rule_categories_split_correctly():
    security = {"loitering_night", "restricted_zone_intrusion", "repeat_vehicle",
                "unknown_vehicle_night", "perimeter_climbing"}
    safety = {"fire_smoke", "person_down", "low_battery_away_from_dock", "telemetry_loss"}
    for r in ALL_RULES:
        if r.id in security:
            assert r.category == "security"
        elif r.id in safety:
            assert r.category == "safety"


# ===========================================================================
# Midnight-crossing time_window
# ===========================================================================
def test_time_window_crosses_midnight():
    window = TimeWindowSpec(start="22:00", end="05:00")
    assert time_in_window(window, _ts(23, 50))
    assert time_in_window(window, _ts(0, 5))
    assert not time_in_window(window, _ts(12, 0))


def test_time_window_non_crossing():
    window = TimeWindowSpec(start="09:00", end="17:00")
    assert time_in_window(window, _ts(12, 0))
    assert not time_in_window(window, _ts(20, 0))


# ===========================================================================
# 1. loitering_night — fire / non-fire
# ===========================================================================
def test_loitering_night_fires():
    engine = _engine("loitering_night")
    det = _det(ObjectClass.person, "main_gate", confidence=0.9)
    entity = _entity(status=EntityStatus.unknown, total_dwell_s=610)
    frame = _frame(ts=_ts(0, 1), zone_id="main_gate")
    alerts = engine.evaluate(frame, det, entity, [], now=_ts(0, 1))
    assert len(alerts) == 1
    a = alerts[0]
    assert a.rule_id == "loitering_night"
    assert a.severity == Severity.high
    assert a.message == "Person loitering at main gate, 00:01."
    assert a.status == AlertStatus.open
    assert a.dedup_key == f"loitering_night|{entity.entity_id}|main_gate"


def test_loitering_night_does_not_fire_daytime():
    engine = _engine("loitering_night")
    det = _det(ObjectClass.person, "main_gate", confidence=0.9)
    entity = _entity(status=EntityStatus.unknown, total_dwell_s=610)
    frame = _frame(ts=_ts(12, 0), zone_id="main_gate")
    alerts = engine.evaluate(frame, det, entity, [], now=_ts(12, 0))
    assert alerts == []


def test_loitering_night_does_not_fire_under_dwell_threshold():
    engine = _engine("loitering_night")
    det = _det(ObjectClass.person, "main_gate")
    entity = _entity(status=EntityStatus.unknown, total_dwell_s=100)
    frame = _frame(ts=_ts(23, 50), zone_id="main_gate")
    assert engine.evaluate(frame, det, entity, [], now=_ts(23, 50)) == []


# ===========================================================================
# 2. restricted_zone_intrusion — fire / non-fire
# ===========================================================================
def test_restricted_zone_intrusion_fires():
    engine = _engine("restricted_zone_intrusion")
    det = _det(ObjectClass.person, "warehouse", confidence=0.95)
    entity = _entity(status=EntityStatus.unknown)
    frame = _frame(ts=_ts(2, 10), zone_id="warehouse")
    alerts = engine.evaluate(frame, det, entity, [], now=_ts(2, 10))
    assert len(alerts) == 1
    a = alerts[0]
    assert a.severity == Severity.critical
    assert a.message == "Person inside restricted warehouse, 02:10."


def test_restricted_zone_intrusion_does_not_fire_outside_warehouse():
    engine = _engine("restricted_zone_intrusion")
    det = _det(ObjectClass.person, "storage")
    entity = _entity(status=EntityStatus.unknown)
    frame = _frame(ts=_ts(2, 10), zone_id="storage")
    assert engine.evaluate(frame, det, entity, [], now=_ts(2, 10)) == []


# ===========================================================================
# 3. repeat_vehicle — fire / non-fire
# ===========================================================================
def test_repeat_vehicle_fires_on_second_visit():
    engine = _engine("repeat_vehicle")
    det = _det(ObjectClass.truck, "main_gate", confidence=0.9)
    entity = _entity(cls=ObjectClass.truck, entity_id="VEH-001", visit_count=2)
    frame = _frame(ts=_ts(14, 5), zone_id="main_gate")
    alerts = engine.evaluate(frame, det, entity, [], now=_ts(14, 5))
    assert len(alerts) == 1
    assert alerts[0].severity == Severity.info
    assert alerts[0].message == f"{entity.display_name} seen again at main gate (2nd visit today), 14:05."


def test_repeat_vehicle_message_names_entity_and_ordinal_exact_example():
    """SCHEMA.md-style exact example: a real 'Blue Ford F150' entity on its
    2nd visit at main_gate at 14:05 must render EXACTLY
    'Blue Ford F150 seen again at main gate (2nd visit today), 14:05.' — the
    string is produced by `_render()`, not hand-typed, so this fails if the
    rendering actually diverges from the example."""
    engine = _engine("repeat_vehicle")
    det = _det(ObjectClass.truck, "main_gate", confidence=0.9, frame_id="F-000052")
    entity = _entity(
        cls=ObjectClass.truck,
        entity_id="VEH-F150",
        visit_count=2,
    )
    entity.display_name = "Blue Ford F150"
    frame = _frame(frame_id="F-000052", ts=_ts(14, 5), zone_id="main_gate")
    alerts = engine.evaluate(frame, det, entity, [], now=_ts(14, 5))
    assert len(alerts) == 1
    assert alerts[0].message == "Blue Ford F150 seen again at main gate (2nd visit today), 14:05."


def test_ordinal_suffix_helper_covers_standard_edge_cases():
    cases = {
        1: "1st", 2: "2nd", 3: "3rd", 4: "4th",
        11: "11th", 12: "12th", 13: "13th",
        21: "21st", 22: "22nd", 23: "23rd",
        101: "101st", 111: "111th", 112: "112th", 113: "113th",
    }
    for n, expected in cases.items():
        assert _ordinal(n) == expected, f"_ordinal({n}) == {_ordinal(n)!r}, expected {expected!r}"


def test_repeat_vehicle_does_not_fire_on_first_visit():
    engine = _engine("repeat_vehicle")
    det = _det(ObjectClass.truck, "garage")
    entity = _entity(cls=ObjectClass.truck, entity_id="VEH-001", visit_count=1)
    frame = _frame(ts=_ts(12, 0), zone_id="garage")
    assert engine.evaluate(frame, det, entity, [], now=_ts(12, 0)) == []


# ===========================================================================
# 4. unknown_vehicle_night — fire / non-fire
# ===========================================================================
def test_unknown_vehicle_night_fires():
    engine = _engine("unknown_vehicle_night")
    det = _det(ObjectClass.van, "loading_dock", confidence=0.8)
    entity = _entity(cls=ObjectClass.van, entity_id="VEH-009", status=EntityStatus.unknown)
    frame = _frame(ts=_ts(1, 30), zone_id="loading_dock")
    alerts = engine.evaluate(frame, det, entity, [], now=_ts(1, 30))
    assert len(alerts) == 1
    assert alerts[0].severity == Severity.medium
    assert alerts[0].message == "Unknown vehicle at loading dock, 01:30."


def test_unknown_vehicle_night_does_not_fire_for_known_delivery_van_daytime():
    """Acceptance: 'delivery van daytime -> no alert'."""
    engine = _engine("unknown_vehicle_night")
    det = _det(ObjectClass.van, "loading_dock", confidence=0.9)
    entity = _entity(cls=ObjectClass.van, entity_id="VEH-000", status=EntityStatus.known)
    frame = _frame(ts=_ts(9, 15), zone_id="loading_dock")
    assert engine.evaluate(frame, det, entity, [], now=_ts(9, 15)) == []


# ===========================================================================
# 5. perimeter_climbing — fire / non-fire
# ===========================================================================
def test_perimeter_climbing_fires():
    engine = _engine("perimeter_climbing")
    det = _det(ObjectClass.person, "warehouse", confidence=0.85, activity="climbing")
    entity = _entity(status=EntityStatus.unknown)
    frame = _frame(ts=_ts(2, 10), zone_id="warehouse")
    alerts = engine.evaluate(frame, det, entity, [], now=_ts(2, 10))
    assert len(alerts) == 1
    assert alerts[0].severity == Severity.high
    assert alerts[0].message == "Person climbing at warehouse, 02:10."


def test_perimeter_climbing_does_not_fire_without_climbing_activity():
    engine = _engine("perimeter_climbing")
    det = _det(ObjectClass.person, "warehouse", activity="walking")
    entity = _entity(status=EntityStatus.unknown)
    frame = _frame(ts=_ts(2, 10), zone_id="warehouse")
    assert engine.evaluate(frame, det, entity, [], now=_ts(2, 10)) == []


# ===========================================================================
# 6. fire_smoke — fire / non-fire
# ===========================================================================
def test_fire_smoke_fires():
    engine = _engine("fire_smoke")
    det = _det(ObjectClass.smoke, "storage", confidence=0.9)
    frame = _frame(ts=_ts(3, 0), zone_id="storage")
    alerts = engine.evaluate(frame, det, None, [], now=_ts(3, 0))
    assert len(alerts) == 1
    assert alerts[0].severity == Severity.critical
    assert alerts[0].message == "Fire or smoke detected at storage area, 03:00."


def test_fire_smoke_does_not_fire_for_other_classes():
    engine = _engine("fire_smoke")
    det = _det(ObjectClass.car, "storage")
    assert engine.evaluate(_frame(ts=_ts(3, 0), zone_id="storage"), det, None, [], now=_ts(3, 0)) == []


# ===========================================================================
# 7. person_down — fire / non-fire
# ===========================================================================
def test_person_down_fires():
    engine = _engine("person_down")
    det = _det(ObjectClass.person, "parking", confidence=0.9, activity="lying")
    frame = _frame(ts=_ts(15, 0), zone_id="parking")
    alerts = engine.evaluate(frame, det, _entity(), [], now=_ts(15, 0))
    assert len(alerts) == 1
    assert alerts[0].severity == Severity.critical
    assert alerts[0].message == "Person down at parking lot, 15:00."


def test_person_down_does_not_fire_for_standing_person():
    engine = _engine("person_down")
    det = _det(ObjectClass.person, "parking", activity="standing")
    alerts = engine.evaluate(_frame(ts=_ts(15, 0), zone_id="parking"), det, _entity(), [], now=_ts(15, 0))
    assert alerts == []


# ===========================================================================
# 8. low_battery_away_from_dock — fire / non-fire (telemetry-only rule)
# ===========================================================================
def test_low_battery_away_from_dock_fires():
    engine = _engine("low_battery_away_from_dock")
    telemetry = _telemetry(_ts(19, 40), battery_pct=18.0, mode="patrol")
    frame = _frame(ts=_ts(19, 40))
    alerts = engine.evaluate(frame, None, None, [], now=_ts(19, 40), telemetry=telemetry)
    assert len(alerts) == 1
    assert alerts[0].severity == Severity.high
    assert alerts[0].message == "Drone battery low (18%) away from dock, 19:40."


def test_low_battery_away_from_dock_does_not_fire_when_docked():
    engine = _engine("low_battery_away_from_dock")
    telemetry = _telemetry(_ts(20, 15), battery_pct=15.0, mode="docked")
    frame = _frame(ts=_ts(20, 15))
    assert engine.evaluate(frame, None, None, [], now=_ts(20, 15), telemetry=telemetry) == []


def test_low_battery_away_from_dock_does_not_fire_with_healthy_battery():
    engine = _engine("low_battery_away_from_dock")
    telemetry = _telemetry(_ts(12, 0), battery_pct=80.0, mode="patrol")
    frame = _frame(ts=_ts(12, 0))
    assert engine.evaluate(frame, None, None, [], now=_ts(12, 0), telemetry=telemetry) == []


# ===========================================================================
# 9. telemetry_loss — fire / non-fire
# ===========================================================================
def test_telemetry_loss_fires_on_stale_telemetry():
    engine = _engine("telemetry_loss")
    telemetry = _telemetry(_ts(10, 0, ss=0))
    frame = _frame(ts=_ts(10, 1, ss=30))  # 90s after telemetry.ts > 60s gap
    alerts = engine.evaluate(frame, None, None, [], now=_ts(10, 1, ss=30), telemetry=telemetry)
    assert len(alerts) == 1
    assert alerts[0].severity == Severity.medium
    assert alerts[0].message == "Drone telemetry lost, 10:01."


def test_telemetry_loss_fires_when_telemetry_entirely_missing():
    engine = _engine("telemetry_loss")
    frame = _frame(ts=_ts(10, 0))
    alerts = engine.evaluate(frame, None, None, [], now=_ts(10, 0), telemetry=None)
    assert len(alerts) == 1


def test_telemetry_loss_does_not_fire_for_fresh_telemetry():
    engine = _engine("telemetry_loss")
    telemetry = _telemetry(_ts(10, 0, ss=0))
    frame = _frame(ts=_ts(10, 0, ss=30))  # 30s gap, under 60s threshold
    assert engine.evaluate(frame, None, None, [], now=_ts(10, 0, ss=30), telemetry=telemetry) == []


# ===========================================================================
# Cooldown / dedup
# ===========================================================================
def test_cooldown_merges_repeat_triggers_into_one_alert():
    engine = _engine("loitering_night")
    entity = _entity(status=EntityStatus.unknown, total_dwell_s=610)
    det = _det(ObjectClass.person, "main_gate")
    frame1 = _frame(frame_id="F-123", ts=_ts(23, 59), zone_id="main_gate")
    first = engine.evaluate(frame1, det, entity, [], now=_ts(23, 59))
    assert len(first) == 1
    assert first[0].occurrences == 1

    entity.total_dwell_s = 790
    frame2 = _frame(frame_id="F-124", ts=_ts(0, 2), zone_id="main_gate")
    second = engine.evaluate(frame2, det, entity, [], now=_ts(0, 2, day=29))
    assert len(second) == 1
    assert second[0].alert_id == first[0].alert_id  # same row, not a new one
    assert second[0].occurrences == 2
    assert len(engine.open_alerts) == 1


def test_cooldown_expired_creates_a_new_alert():
    engine = _engine("loitering_night")
    entity = _entity(status=EntityStatus.unknown, total_dwell_s=610)
    det = _det(ObjectClass.person, "main_gate")
    first = engine.evaluate(_frame(ts=_ts(23, 0), zone_id="main_gate"), det, entity, [], now=_ts(23, 0))
    second = engine.evaluate(_frame(ts=_ts(23, 20), zone_id="main_gate"), det, entity, [], now=_ts(23, 20))
    assert first[0].alert_id != second[0].alert_id
    assert second[0].occurrences == 1


# ===========================================================================
# FIX-3: drone-level ("when is None") telemetry-only rules dedup on
# rule_id+entity only (a fixed "drone" literal), NOT per-zone -- so the drone
# flying through multiple zones while its battery stays low escalates ONE
# alert instead of spawning a new one per zone crossed.
# ===========================================================================
def test_low_battery_away_from_dock_collapses_across_multiple_zones():
    """Regression test for the real bug: drone stays low-battery across 3
    different zones within the rule's cooldown_s (900s) window -- must
    produce exactly ONE alert_id, with occurrences incrementing each time,
    not 3 separate per-zone alerts."""
    engine = _engine("low_battery_away_from_dock")

    t1 = _telemetry(_ts(19, 40), battery_pct=18.0, mode="patrol", zone_id="main_gate")
    frame1 = _frame(frame_id="F-200", ts=_ts(19, 40), zone_id="main_gate")
    a1 = engine.evaluate(frame1, None, None, [], now=_ts(19, 40), telemetry=t1)
    assert len(a1) == 1
    assert a1[0].occurrences == 1

    t2 = _telemetry(_ts(19, 50), battery_pct=17.0, mode="patrol", zone_id="warehouse")
    frame2 = _frame(frame_id="F-201", ts=_ts(19, 50), zone_id="warehouse")
    a2 = engine.evaluate(frame2, None, None, [], now=_ts(19, 50), telemetry=t2)
    assert len(a2) == 1
    assert a2[0].alert_id == a1[0].alert_id
    assert a2[0].occurrences == 2

    t3 = _telemetry(_ts(20, 0), battery_pct=16.0, mode="patrol", zone_id="storage")
    frame3 = _frame(frame_id="F-202", ts=_ts(20, 0), zone_id="storage")
    a3 = engine.evaluate(frame3, None, None, [], now=_ts(20, 0), telemetry=t3)
    assert len(a3) == 1
    assert a3[0].alert_id == a1[0].alert_id
    assert a3[0].occurrences == 3

    # Exactly one alert_id ever created, and exactly one open_alerts entry
    # (the old per-zone bug would have produced 3 distinct dedup keys/rows).
    assert len({a1[0].alert_id, a2[0].alert_id, a3[0].alert_id}) == 1
    assert len(engine.open_alerts) == 1
    assert a1[0].dedup_key == a2[0].dedup_key == a3[0].dedup_key
    assert a1[0].dedup_key.endswith("|drone")


def test_telemetry_loss_also_collapses_across_multiple_zones():
    """Same fix, other affected rule: telemetry_loss (also `when: null`)."""
    engine = _engine("telemetry_loss")
    telemetry = _telemetry(_ts(10, 0, ss=0), zone_id="main_gate")

    frame1 = _frame(frame_id="F-300", ts=_ts(10, 1, ss=30), zone_id="warehouse")
    a1 = engine.evaluate(frame1, None, None, [], now=_ts(10, 1, ss=30), telemetry=telemetry)
    assert len(a1) == 1

    frame2 = _frame(frame_id="F-301", ts=_ts(10, 3, ss=0), zone_id="storage")
    a2 = engine.evaluate(frame2, None, None, [], now=_ts(10, 3, ss=0), telemetry=telemetry)
    assert len(a2) == 1
    assert a2[0].alert_id == a1[0].alert_id
    assert a2[0].occurrences == 2


def test_unknown_vehicle_night_unaffected_still_separates_by_zone():
    """Control: a real `when`-having (detection/entity-gated) rule must be
    COMPLETELY unaffected by the FIX-3 dedup-key change -- the same vehicle
    class appearing in two DIFFERENT zones at night still produces two
    separate alerts (that remains correct, zone-specific behavior)."""
    engine = _engine("unknown_vehicle_night")

    det1 = _det(ObjectClass.van, "loading_dock", confidence=0.8, frame_id="F-400")
    entity1 = _entity(cls=ObjectClass.van, entity_id="VEH-010", status=EntityStatus.unknown)
    frame1 = _frame(frame_id="F-400", ts=_ts(1, 30), zone_id="loading_dock")
    a1 = engine.evaluate(frame1, det1, entity1, [], now=_ts(1, 30))
    assert len(a1) == 1
    assert a1[0].dedup_key == "unknown_vehicle_night|VEH-010|loading_dock"

    det2 = _det(ObjectClass.van, "garage", confidence=0.8, frame_id="F-401")
    entity2 = _entity(cls=ObjectClass.van, entity_id="VEH-011", status=EntityStatus.unknown)
    frame2 = _frame(frame_id="F-401", ts=_ts(1, 35), zone_id="garage")
    a2 = engine.evaluate(frame2, det2, entity2, [], now=_ts(1, 35))
    assert len(a2) == 1
    assert a2[0].dedup_key == "unknown_vehicle_night|VEH-011|garage"

    assert a1[0].alert_id != a2[0].alert_id
    assert len(engine.open_alerts) == 2


# ===========================================================================
# FIX-3 Part 2: battery_pct_lt is strict (`<`, not `<=`) -- boundary test.
# `_matches_telemetry()` already reads `telemetry.battery_pct <
# spec.battery_pct_lt`, which is already strict; this locks that in with a
# real regression test rather than leaving it an unverified assumption.
# ===========================================================================
def test_battery_pct_lt_is_strict_not_inclusive():
    engine = _engine("low_battery_away_from_dock")

    # Exactly at the threshold (20.0 against battery_pct_lt: 20) must NOT fire.
    telemetry_at_boundary = _telemetry(_ts(19, 40), battery_pct=20.0, mode="patrol")
    frame_at_boundary = _frame(ts=_ts(19, 40))
    assert engine.evaluate(
        frame_at_boundary, None, None, [], now=_ts(19, 40), telemetry=telemetry_at_boundary
    ) == []

    # Just under the threshold must fire.
    telemetry_below = _telemetry(_ts(19, 41), battery_pct=19.99, mode="patrol")
    frame_below = _frame(ts=_ts(19, 41))
    alerts = engine.evaluate(frame_below, None, None, [], now=_ts(19, 41), telemetry=telemetry_below)
    assert len(alerts) == 1


# ===========================================================================
# Escalation
# ===========================================================================
def test_escalation_after_configured_occurrences():
    engine = _engine("loitering_night")  # escalate_after=3, escalate_to=critical
    entity = _entity(status=EntityStatus.unknown, total_dwell_s=610)
    det = _det(ObjectClass.person, "main_gate")

    a1 = engine.evaluate(_frame(ts=_ts(23, 59), zone_id="main_gate"), det, entity, [], now=_ts(23, 59))[0]
    assert a1.severity == Severity.high
    a2 = engine.evaluate(_frame(ts=_ts(0, 2, day=29), zone_id="main_gate"), det, entity, [], now=_ts(0, 2, day=29))[0]
    assert a2.severity == Severity.high  # occurrences == 2, still below escalate_after
    a3 = engine.evaluate(_frame(ts=_ts(0, 5, day=29), zone_id="main_gate"), det, entity, [], now=_ts(0, 5, day=29))[0]
    assert a3.occurrences == 3
    assert a3.severity == Severity.critical  # escalated


# ===========================================================================
# needs_review routing
# ===========================================================================
def test_low_confidence_detection_gets_needs_review_status():
    engine = _engine("restricted_zone_intrusion")
    det = _det(ObjectClass.person, "warehouse", confidence=0.4)  # below review_threshold 0.6
    entity = _entity(status=EntityStatus.unknown)
    alerts = engine.evaluate(_frame(ts=_ts(2, 10), zone_id="warehouse"), det, entity, [], now=_ts(2, 10))
    assert len(alerts) == 1
    assert alerts[0].status == AlertStatus.needs_review


def test_high_confidence_detection_gets_open_status():
    engine = _engine("restricted_zone_intrusion")
    det = _det(ObjectClass.person, "warehouse", confidence=0.9)
    entity = _entity(status=EntityStatus.unknown)
    alerts = engine.evaluate(_frame(ts=_ts(2, 10), zone_id="warehouse"), det, entity, [], now=_ts(2, 10))
    assert alerts[0].status == AlertStatus.open


# ===========================================================================
# "guard at night -> no alert" (authorised status suppresses security rules)
# ===========================================================================
def test_guard_at_night_no_alert():
    engine = RulesEngine(rules=[RULES_BY_ID["loitering_night"], RULES_BY_ID["restricted_zone_intrusion"]])
    det = _det(ObjectClass.person, "main_gate", confidence=0.9)
    entity = _entity(status=EntityStatus.authorised, total_dwell_s=900)
    alerts = engine.evaluate(_frame(ts=_ts(23, 50), zone_id="main_gate"), det, entity, [], now=_ts(23, 50))
    assert alerts == []


# ===========================================================================
# explanation / evidence_frames content sanity
# ===========================================================================
def test_explanation_names_rule_entity_dwell_and_evidence():
    engine = _engine("loitering_night")
    entity = _entity(status=EntityStatus.unknown, total_dwell_s=610, entity_id="PER-007")
    det = _det(ObjectClass.person, "main_gate")
    frame = _frame(frame_id="F-000321", ts=_ts(0, 1), zone_id="main_gate")
    alert = engine.evaluate(frame, det, entity, [], now=_ts(0, 1))[0]
    assert "loitering_night" in alert.explanation
    assert "Test Entity" in alert.explanation
    assert "610" in alert.explanation
    assert "F-000321" in alert.explanation
    assert alert.evidence_frames == ["F-000321"]


def test_recommendation_renders_zone_placeholder():
    engine = _engine("restricted_zone_intrusion")
    det = _det(ObjectClass.person, "warehouse")
    entity = _entity(status=EntityStatus.unknown)
    alert = engine.evaluate(_frame(ts=_ts(2, 10), zone_id="warehouse"), det, entity, [], now=_ts(2, 10))[0]
    assert "warehouse" in alert.recommendation


# ===========================================================================
# RuleSpec defaulting of escalate_to/escalate_after
# ===========================================================================
def test_rulespec_defaults_escalation_fields_when_omitted():
    rule = RuleSpec(
        id="minimal_rule", description="d", category="security",
        severity=Severity.low, cooldown_s=60, message="m", recommendation="r",
    )
    assert rule.escalate_to == Severity.low
    assert rule.escalate_after == 10**9
