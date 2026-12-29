"""tests/test_core_logger.py — acceptance tests for core/logger.py (P3-4).

Mirrors the style of tests/test_core_memory.py: constructs `Detection`s
directly and drives them through a real `core.memory.EntityStore`, feeding
its `(Entity, list[Event])` output into `core.logger.EntryLogger`. The first
scenario mirrors the concrete 12:00 Blue Ford F150 / garage row of
data/scenarios/day1.yaml (seq 37: "Blue Ford F150 pickup truck parked at the
garage", ts "2026-12-28T12:00:00+05:30", zone_id garage).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from core.logger import EntryLogger, format_log_message
from core.memory import VISIT_GAP_MIN, EntityStore
from shared.models import Detection, ObjectClass

TZ = timezone(timedelta(hours=5, minutes=30))


def _ts(hh, mm, day=28):
    return datetime(2026, 12, day, hh, mm, 0, tzinfo=TZ)


def _det(cls, attrs, zone_id, frame_id="F-000001", confidence=0.9) -> Detection:
    return Detection(frame_id=frame_id, cls=cls, attributes=attrs, zone_id=zone_id, confidence=confidence)


# --------------------------------------------------------------------------
# Acceptance criterion 1: exact string match for the 12:00 F150 frame.
# --------------------------------------------------------------------------
def test_f150_12_00_exact_log_message():
    store = EntityStore()
    logger = EntryLogger()

    det = _det(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}, "garage", "F-000037")
    entity, events = store.observe(det, _ts(12, 0), "F-000037")

    line = logger.log_for_observation(entity, events, "F-000037")

    assert line is not None
    assert line.message == "Blue Ford F150 spotted at garage, 12:00."
    assert line.frame_id == "F-000037"
    assert line.entity_id == entity.entity_id


def test_format_log_message_helper_directly():
    assert format_log_message("Blue Ford F150", "garage", _ts(12, 0)) == "Blue Ford F150 spotted at garage, 12:00."


# --------------------------------------------------------------------------
# Acceptance criterion 2: no duplicate log lines for consecutive frames of
# one ongoing visit (same entity, same zone, well within the visit gap).
# --------------------------------------------------------------------------
def test_no_duplicate_log_for_consecutive_sightings_of_one_visit():
    store = EntityStore()
    logger = EntryLogger()

    det1 = _det(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}, "garage", "F-1")
    det2 = _det(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}, "garage", "F-2")
    det3 = _det(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}, "garage", "F-3")

    # `EntityStore.observe()` mutates and returns the *same* Entity object
    # for repeat sightings, so each log_for_observation() call must happen
    # right after its own observe() (before last_seen/visit_count are
    # mutated further by the next sighting) — exactly how the P3-5 pipeline
    # is expected to call it, per-frame.
    e1, ev1 = store.observe(det1, _ts(12, 0), "F-1")
    line1 = logger.log_for_observation(e1, ev1, "F-1")
    e2, ev2 = store.observe(det2, _ts(12, 7), "F-2")
    line2 = logger.log_for_observation(e2, ev2, "F-2")
    e3, ev3 = store.observe(det3, _ts(12, 14), "F-3")
    line3 = logger.log_for_observation(e3, ev3, "F-3")

    lines = [line1, line2, line3]
    emitted = [l for l in lines if l is not None]

    assert len(emitted) == 1
    assert lines[0] is not None  # only the first sighting emits
    assert lines[1] is None
    assert lines[2] is None
    assert emitted[0].message == "Blue Ford F150 spotted at garage, 12:00."


# --------------------------------------------------------------------------
# A new visit (gap > VISIT_GAP_MIN) does emit a fresh log line.
# --------------------------------------------------------------------------
def test_new_visit_after_gap_emits_second_log_line():
    store = EntityStore()
    logger = EntryLogger()

    det1 = _det(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}, "garage", "F-1")
    e1, ev1 = store.observe(det1, _ts(12, 0), "F-1")
    line1 = logger.log_for_observation(e1, ev1, "F-1")

    det2 = _det(ObjectClass.truck, {"color": "blue", "model": "f150"}, "main_gate", "F-2")
    ts2 = _ts(12, 0) + timedelta(minutes=VISIT_GAP_MIN + 5)
    e2, ev2 = store.observe(det2, ts2, "F-2")
    line2 = logger.log_for_observation(e2, ev2, "F-2")

    assert line1 is not None
    assert line2 is not None
    assert e1.entity_id == e2.entity_id  # same entity, new visit
    assert e2.visit_count == 2
    assert line2.message == "Blue Ford F150 spotted at main gate, 12:35."


# --------------------------------------------------------------------------
# Zone move within the SAME visit (> ZONE_EXIT_GAP_S but <= VISIT_GAP_MIN)
# still must not re-log: visit_count is unchanged even though memory emits
# exit+enter events (see tests/test_core_memory.py
# ::test_zone_exit_after_long_absence_same_zone for the underlying event
# behaviour this guards against).
# --------------------------------------------------------------------------
def test_zone_move_within_same_visit_does_not_duplicate_log():
    from core.memory import ZONE_EXIT_GAP_S

    store = EntityStore()
    logger = EntryLogger()

    det1 = _det(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}, "garage", "F-1")
    e1, ev1 = store.observe(det1, _ts(9, 0), "F-1")
    line1 = logger.log_for_observation(e1, ev1, "F-1")

    det2 = _det(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}, "garage", "F-2")
    ts2 = _ts(9, 0) + timedelta(seconds=ZONE_EXIT_GAP_S + 1)
    e2, ev2 = store.observe(det2, ts2, "F-2")
    line2 = logger.log_for_observation(e2, ev2, "F-2")

    assert e2.visit_count == 1  # still the same visit
    assert line1 is not None
    assert line2 is None


# --------------------------------------------------------------------------
# A detection with no zone_id cannot produce the exact "{zone}" message, so
# no LogLine is emitted (documented limitation).
# --------------------------------------------------------------------------
def test_no_zone_produces_no_log_line():
    store = EntityStore()
    logger = EntryLogger()

    det = _det(ObjectClass.truck, {"color": "red", "make": "toyota", "model": "hilux"}, None, "F-1")
    entity, events = store.observe(det, _ts(10, 0), "F-1")
    line = logger.log_for_observation(entity, events, "F-1")

    assert line is None


# --------------------------------------------------------------------------
# A brand-new entity always produces a log line (even without a prior
# visit_count recorded for it).
# --------------------------------------------------------------------------
def test_new_entity_always_logs():
    store = EntityStore()
    logger = EntryLogger()

    det = _det(ObjectClass.person, {"role": "guard"}, "main_gate", "F-1")
    entity, events = store.observe(det, _ts(7, 30), "F-1")
    line = logger.log_for_observation(entity, events, "F-1")

    assert line is not None
    assert line.message == "On-site guard spotted at main gate, 07:30."
