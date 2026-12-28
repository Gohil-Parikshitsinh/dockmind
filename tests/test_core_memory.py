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


# --------------------------------------------------------------------------
# FIX-1 regression: a guard sighting must not silently absorb (nor be
# absorbed by) a later/earlier unidentified-person sighting in the same zone
# via the time+zone re-ID fallback, since real day1.yaml sightings arrive
# this way ~7-9 min apart (`core.memory._match_person_by_zone`'s
# `PERSON_ZONE_LINK_WINDOW_MIN=10` window) and the two must stay distinct so
# `loitering_night`/`restricted_zone_intrusion` can fire on the unknown one.
# --------------------------------------------------------------------------
def test_guard_then_unidentified_same_zone_do_not_merge():
    """Reproduces the exact bug sequence: guard sighting, then 7 minutes
    later an unidentified-person sighting in the SAME zone (no clothing/color
    on either) -- these must resolve to two different entities, and the
    second must stay EntityStatus.unknown (not inherit `authorised`)."""
    store = EntityStore()
    guard_det = _det(ObjectClass.person, {"role": "guard"}, "main_gate", "F-000122")
    guard, _ = store.observe(guard_det, _ts(23, 43), "F-000122")
    assert guard.status == EntityStatus.authorised

    unknown_det = _det(ObjectClass.person, {"status": "unknown"}, "main_gate", "F-000123")
    unknown, _ = store.observe(unknown_det, _ts(23, 50), "F-000123")

    assert unknown.entity_id != guard.entity_id
    assert unknown.status == EntityStatus.unknown


def test_unidentified_then_guard_same_zone_do_not_merge():
    """Reverse ordering of the above: an unidentified sighting first, then a
    guard sighting a few minutes later in the same zone -- must also stay
    two distinct entities (the guard entity still promotes to authorised)."""
    store = EntityStore()
    unknown_det = _det(ObjectClass.person, {"status": "unknown"}, "warehouse", "F-000143")
    unknown, _ = store.observe(unknown_det, _ts(2, 1, day=29), "F-000143")
    assert unknown.status == EntityStatus.unknown

    guard_det = _det(ObjectClass.person, {"role": "guard"}, "warehouse", "F-000144")
    guard, _ = store.observe(guard_det, _ts(2, 5, day=29), "F-000144")

    assert guard.entity_id != unknown.entity_id
    assert guard.status == EntityStatus.authorised
    assert unknown.status == EntityStatus.unknown


def test_fix1_loitering_criterion_still_holds():
    """Re-confirms the existing P3-2 acceptance criterion (same as
    `test_loitering_person_single_entity_dwell_over_600s` above) still holds
    after the FIX-1 conflict check: 7 consecutive identical "unidentified
    person" sightings (no distinguishing attrs), each within the 10-minute
    re-ID window of the previous, in the same zone -- same signal every
    time, so no conflict is ever raised -- must still resolve to ONE entity
    with accumulated dwell >= 600 s."""
    store = EntityStore()
    times = [
        (23, 50, 28), (23, 53, 28), (23, 56, 28), (23, 59, 28),
        (0, 2, 29), (0, 5, 29), (0, 8, 29),
    ]
    entity_ids = set()
    last_entity = None
    for i, (hh, mm, day) in enumerate(times):
        det = _det(ObjectClass.person, {"status": "unknown"}, "main_gate", f"F-{123 + i:06d}")
        entity, _events = store.observe(det, _ts(hh, mm, day), f"F-{123 + i:06d}")
        entity_ids.add(entity.entity_id)
        last_entity = entity

    assert len(entity_ids) == 1
    assert last_entity.status == EntityStatus.unknown
    assert last_entity.total_dwell_s >= 600


def test_fix1_guard_authorised_criterion_still_holds():
    """Re-confirms the existing P3-2 acceptance criterion: a standalone guard
    sighting still resolves to EntityStatus.authorised, signature
    "person|guard|on-site" -- unaffected by the FIX-1 conflict check."""
    store = EntityStore()
    det = _det(ObjectClass.person, {"role": "guard"}, "main_gate", "F-000001")
    entity, _ = store.observe(det, _ts(7, 30), "F-000001")
    assert entity.status == EntityStatus.authorised
    assert entity.signature == "person|guard|on-site"


def test_fix1_real_day1_scenario_separates_unknown_from_guard(tmp_path):
    """End-to-end proof on the REAL data/scenarios/day1.yaml, through the
    real core/pipeline.py: the main_gate loiterer (23:50-00:08, seq
    123-129) and the warehouse intruder (02:10, seq 145) must each resolve
    to an entity with status != authorised -- i.e. `loitering_night` and
    `restricted_zone_intrusion` remain able to fire on them -- and the
    loiterer's entity must still show accumulated dwell >= 600 s.

    Note: `core/pipeline.py` writes each frame's `detections` row *before*
    `core.memory.EntityStore.observe()` back-fills `Detection.entity_id`
    in-place (out of scope for this fix -- core/pipeline.py isn't an owned
    path here), so the persisted `detections.entity_id` column is always
    NULL; the documented `on_event("frame", ...)` streaming hook instead
    hands us the very same (mutable) `Frame`/`Detection` objects `observe()`
    mutates, so by the time `run_scenario()` returns, reading `entity_id`
    back off those captured objects reflects their final, backfilled value.
    """
    from core.pipeline import run_scenario
    from data.index import get_entity, init_db
    from shared.models import ObjectClass as _ObjectClass

    captured_frames = {}

    def _on_event(kind, payload):
        if kind == "frame":
            captured_frames[payload.frame_id] = payload

    db_path = tmp_path / "day1_fix1.db"
    run_scenario("day1", db_path=str(db_path), on_event=_on_event)

    def _entity_for_frame(frame_id: str) -> dict:
        frame = captured_frames[frame_id]
        person_dets = [d for d in frame.detections if d.cls == _ObjectClass.person]
        assert person_dets, f"no person detection captured for frame {frame_id}"
        entity_id = person_dets[0].entity_id
        assert entity_id, f"entity_id never backfilled for frame {frame_id}"
        conn = init_db(str(db_path))
        try:
            row = get_entity(conn, entity_id)
        finally:
            conn.close()
        assert row is not None, f"no entity row for {entity_id}"
        return row

    loiterer = _entity_for_frame("F-000129")  # last main_gate loiterer sighting, 00:08
    assert loiterer["status"] != "authorised"
    assert loiterer["total_dwell_s"] >= 600

    intruder = _entity_for_frame("F-000145")  # warehouse perimeter-climb sighting, 02:10
    assert intruder["status"] != "authorised"
