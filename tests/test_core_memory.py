"""tests/test_core_memory.py — acceptance tests for core/memory.py (P3-2).

Per the P3-2 brief, these tests construct `Detection` objects directly
(no dependency on the concurrently-built core/fusion.py); timestamps mirror
the concrete F150 (12:00 garage / 14:05 main_gate) and loitering-person
(23:50-00:08, crossing midnight) rows of data/scenarios/day1.yaml, and the
on-site guard / known delivery van rows of shared/site.yaml.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from core.memory import (
    EntityStore,
    PERSON_ZONE_LINK_WINDOW_MIN,
    VISIT_GAP_MIN,
    ZONE_EXIT_GAP_S,
    canonical_signature,
    display_name,
)
from shared.models import Detection, EntityStatus, EventType, ObjectClass

TZ = timezone(timedelta(hours=5, minutes=30))


def _ts(hh, mm, day=28):
    return datetime(2026, 12, day, hh, mm, 0, tzinfo=TZ)


def _det(cls, attrs, zone_id, frame_id="F-000001", confidence=0.9) -> Detection:
    return Detection(frame_id=frame_id, cls=cls, attributes=attrs, zone_id=zone_id, confidence=confidence)


# --------------------------------------------------------------------------
# Acceptance criterion 1: same F150, two sightings 2h05m apart -> same
# VEH-xxx entity, visit_count == 2 (gap > VISIT_GAP_MIN).
# --------------------------------------------------------------------------
def test_f150_same_entity_two_visits():
    store = EntityStore()
    det1 = _det(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}, "garage", "F-000037")
    ts1 = _ts(12, 0)
    entity1, events1 = store.observe(det1, ts1, "F-000037")

    assert entity1.entity_id.startswith("VEH-")
    assert entity1.visit_count == 1
    assert any(e.type == EventType.enter for e in events1)

    # Same truck, synonym-canonicalized wording, make omitted this time
    # (the parser doesn't always re-extract "ford" from every sentence).
    det2 = _det(ObjectClass.truck, {"color": "blue", "model": "f150"}, "main_gate", "F-000052")
    ts2 = _ts(14, 5)
    entity2, events2 = store.observe(det2, ts2, "F-000052")

    assert entity2.entity_id == entity1.entity_id
    assert entity2.visit_count == 2
    assert det2.entity_id == entity1.entity_id
    # Moved zone -> exit (garage) then enter (main_gate).
    types = [e.type for e in events2]
    assert types == [EventType.exit, EventType.enter]


def test_visit_count_unchanged_within_gap():
    """A second sighting inside VISIT_GAP_MIN does not start a new visit."""
    store = EntityStore()
    det1 = _det(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}, "garage")
    entity1, _ = store.observe(det1, _ts(12, 0), "F-1")
    det2 = _det(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}, "garage")
    entity2, _ = store.observe(det2, _ts(12, 0) + timedelta(minutes=VISIT_GAP_MIN - 1), "F-2")
    assert entity2.entity_id == entity1.entity_id
    assert entity2.visit_count == 1


# --------------------------------------------------------------------------
# Acceptance criterion 2: loitering person, 23:50 -> 00:08 (crossing
# midnight), same zone every ~3 min -> ONE entity, total_dwell_s >= 600.
# --------------------------------------------------------------------------
def test_loitering_person_single_entity_dwell_over_600s():
    store = EntityStore()
    times = [
        (23, 50, 28), (23, 53, 28), (23, 56, 28), (23, 59, 28),
        (0, 2, 29), (0, 5, 29), (0, 8, 29),
    ]
    entity_ids = set()
    last_entity = None
    all_events = []
    for i, (hh, mm, day) in enumerate(times):
        det = _det(ObjectClass.person, {"status": "unknown"}, "main_gate", f"F-{123 + i}")
        entity, events = store.observe(det, _ts(hh, mm, day), f"F-{123 + i}")
        entity_ids.add(entity.entity_id)
        last_entity = entity
        all_events.extend(events)

    assert len(entity_ids) == 1
    assert last_entity.entity_id.startswith("PER-")
    assert last_entity.total_dwell_s >= 600
    # No exit should have been emitted (gaps are all well under ZONE_EXIT_GAP_S).
    assert not any(e.type == EventType.exit for e in all_events)
    assert any(e.type == EventType.dwell for e in all_events)


def test_person_zone_link_window_expires():
    """Two unrelated, attribute-less people in the same zone more than
    PERSON_ZONE_LINK_WINDOW_MIN apart are NOT linked into one entity."""
    store = EntityStore()
    det1 = _det(ObjectClass.person, {}, "main_gate", "F-1")
    e1, _ = store.observe(det1, _ts(8, 0), "F-1")
    det2 = _det(ObjectClass.person, {}, "main_gate", "F-2")
    e2, _ = store.observe(det2, _ts(8, 0) + timedelta(minutes=PERSON_ZONE_LINK_WINDOW_MIN + 1), "F-2")
    assert e1.entity_id != e2.entity_id


# --------------------------------------------------------------------------
# Acceptance criterion 3: the on-site guard gets EntityStatus.authorised.
# --------------------------------------------------------------------------
def test_guard_is_authorised():
    store = EntityStore()
    det = _det(ObjectClass.person, {"role": "guard"}, "main_gate", "F-000001")
    entity, _ = store.observe(det, _ts(7, 30), "F-000001")
    assert entity.status == EntityStatus.authorised
    assert entity.signature == "person|guard|on-site"


def test_known_delivery_van_is_known_status():
    """Bonus: the second shared/site.yaml authorised_entities row (not part
    of the required acceptance criteria, but same mechanism)."""
    store = EntityStore()
    det = _det(ObjectClass.van, {"status": "known"}, "loading_dock", "F-000013")
    entity, _ = store.observe(det, _ts(8, 59), "F-000013")
    assert entity.status == EntityStatus.known
    assert entity.display_name == "Known delivery van"


def test_unknown_vehicle_stays_unknown():
    store = EntityStore()
    det = _det(ObjectClass.car, {"color": "gray"}, "warehouse", "F-000043")
    entity, _ = store.observe(det, _ts(12, 50), "F-000043")
    assert entity.status == EntityStatus.unknown


# --------------------------------------------------------------------------
# Secondary similarity check (ARCHITECTURE.md §8): lookalikes don't merge.
# --------------------------------------------------------------------------
def test_vehicles_with_conflicting_attribute_do_not_merge():
    store = EntityStore()
    det1 = _det(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}, "garage", "F-1")
    e1, _ = store.observe(det1, _ts(9, 0), "F-1")
    det2 = _det(ObjectClass.truck, {"color": "white", "make": "ford", "model": "f150"}, "garage", "F-2")
    e2, _ = store.observe(det2, _ts(9, 5), "F-2")
    assert e1.entity_id != e2.entity_id


def test_vehicles_with_only_one_shared_field_do_not_merge():
    """Two plain 'grey sedan' sightings sharing only {color} (no make/model
    in either) stay distinct entities -- below VEHICLE_MIN_SHARED_FIELDS."""
    store = EntityStore()
    det1 = _det(ObjectClass.car, {"color": "gray"}, "perimeter_east", "F-1")
    e1, _ = store.observe(det1, _ts(11, 30), "F-1")
    det2 = _det(ObjectClass.car, {"color": "gray"}, "storage", "F-2")
    e2, _ = store.observe(det2, _ts(13, 52), "F-2")
    assert e1.entity_id != e2.entity_id


def test_vehicles_merge_on_two_shared_agreeing_fields():
    store = EntityStore()
    det1 = _det(ObjectClass.van, {"color": "white", "make": "tata"}, "loading_dock", "F-1")
    e1, _ = store.observe(det1, _ts(9, 15), "F-1")
    det2 = _det(ObjectClass.van, {"color": "white", "make": "tata", "model": "ace"}, "loading_dock", "F-2")
    e2, _ = store.observe(det2, _ts(9, 20), "F-2")
    assert e1.entity_id == e2.entity_id


# --------------------------------------------------------------------------
# Zone / dwell / exit mechanics.
# --------------------------------------------------------------------------
def test_zone_exit_after_long_absence_same_zone():
    store = EntityStore()
    det1 = _det(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}, "garage", "F-1")
    e1, ev1 = store.observe(det1, _ts(9, 0), "F-1")
    assert [e.type for e in ev1] == [EventType.enter]

    det2 = _det(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}, "garage", "F-2")
    ts2 = _ts(9, 0) + timedelta(seconds=ZONE_EXIT_GAP_S + 1)
    e2, ev2 = store.observe(det2, ts2, "F-2")
    assert e1.entity_id == e2.entity_id
    assert [e.type for e in ev2] == [EventType.exit, EventType.enter]
    assert ev2[0].payload["dwell_s"] == 0


def test_detection_entity_id_backfilled():
    store = EntityStore()
    det = _det(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}, "garage", "F-1")
    assert det.entity_id is None
    entity, _ = store.observe(det, _ts(9, 0), "F-1")
    assert det.entity_id == entity.entity_id


# --------------------------------------------------------------------------
# Helper functions (canonical_signature / display_name) directly.
# --------------------------------------------------------------------------
def test_canonical_signature_vehicle():
    assert canonical_signature(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}) == "truck|blue|ford|f150"
    assert canonical_signature(ObjectClass.truck, {"color": "blue", "model": "f150"}) == "truck|blue||f150"
    assert canonical_signature(ObjectClass.van, {"status": "known"}) == "van|known|delivery"
    assert canonical_signature(ObjectClass.person, {"role": "guard"}) == "person|guard|on-site"
    assert canonical_signature(ObjectClass.person, {}) == "person|unknown"
    # Never raises on odd input.
    assert canonical_signature(ObjectClass.unknown, None) == "unknown|unspecified"


def test_display_name_fallbacks():
    assert display_name(ObjectClass.truck, {"color": "blue", "make": "ford", "model": "f150"}) == "Blue Ford F150"
    assert display_name(ObjectClass.van, {}) == "Unknown van"
    assert display_name(ObjectClass.person, {}) == "Person"
    assert display_name(ObjectClass.person, {"role": "guard"}) == "On-site guard"
