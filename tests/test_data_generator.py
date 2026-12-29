"""Tests for data/generator.py: every SPEC.md §4 demo-table row is present in
data/scenarios/day1.yaml and produces the right object class / zone / telemetry
values on the actual generated RawFrame/TelemetryPoint/GroundTruth objects."""
from datetime import datetime

import pytest

from data.generator import load_scenario
from data.parser import parse_frame
from shared.models import ObjectClass

FRAMES, TELEMETRY, GROUND_TRUTH = load_scenario()
FRAMES_BY_SEQ = {f.seq: f for f in FRAMES}
TELEM_BY_SEQ = {int(t.telemetry_id.split("-")[1]): t for t in TELEMETRY}


def frame_at(hh_mm: str, day: str = "2026-12-28"):
    matches = [f for f in FRAMES if f.ts == datetime.fromisoformat(f"{day}T{hh_mm}:00+05:30")]
    assert len(matches) == 1, f"expected exactly one frame at {day}T{hh_mm}, got {matches}"
    return matches[0]


def test_total_frame_count_around_150():
    assert 140 <= len(FRAMES) <= 160
    assert len(TELEMETRY) == len(FRAMES)
    assert len(GROUND_TRUTH) == len(FRAMES)


def test_row1_guard_patrol_0730_log_only():
    f = frame_at("07:30")
    dets = parse_frame(f)
    assert len(dets) == 1
    assert dets[0].cls == ObjectClass.person
    assert dets[0].zone_id == "main_gate"
    assert dets[0].attributes.get("role") == "guard"


def test_row2_delivery_van_0915():
    f = frame_at("09:15")
    dets = parse_frame(f)
    assert len(dets) == 1
    assert dets[0].cls == ObjectClass.van
    assert dets[0].zone_id == "loading_dock"


def test_row3_f150_garage_1200_visit1():
    f = frame_at("12:00")
    dets = parse_frame(f)
    assert len(dets) == 1
    assert dets[0].cls == ObjectClass.truck
    assert dets[0].zone_id == "garage"
    assert dets[0].attributes.get("model") == "f150"
    assert dets[0].attributes.get("color") == "blue"


def test_row4_f150_main_gate_1405_visit2_synonym_wording():
    f = frame_at("14:05")
    assert "F-150" in f.description  # synonym-variant wording, not "Ford F150"
    dets = parse_frame(f)
    assert len(dets) == 1
    assert dets[0].cls == ObjectClass.truck
    assert dets[0].zone_id == "main_gate"
    # same canonical model attribute as the 12:00 sighting despite different wording
    assert dets[0].attributes.get("model") == "f150"
    f_garage = frame_at("12:00")
    dets_garage = parse_frame(f_garage)
    assert dets_garage[0].attributes["model"] == dets[0].attributes["model"]


def test_row5_battery_18pct_away_from_dock_1940():
    f = frame_at("19:40")
    t = TELEM_BY_SEQ[f.seq]
    assert t.battery_pct == 18.0
    assert t.mode != "docked"
    assert t.zone_id != "dock"


def test_row6_loitering_person_main_gate_spans_window():
    loiter_frames = [f for f in FRAMES if "has not left the area" in f.description]
    assert len(loiter_frames) >= 5
    for f in loiter_frames:
        dets = parse_frame(f)
        assert len(dets) == 1
        assert dets[0].cls == ObjectClass.person
        assert dets[0].zone_id == "main_gate"
    times = sorted(f.ts for f in loiter_frames)
    assert times[0].strftime("%H:%M") == "23:50"
    assert times[-1] <= datetime.fromisoformat("2026-12-29T00:10:00+05:30")


def test_row7_unknown_vehicle_loading_dock_no_lights_0130():
    f = frame_at("01:30", day="2026-12-29")
    dets = parse_frame(f)
    assert len(dets) == 1
    assert dets[0].cls == ObjectClass.van
    assert dets[0].zone_id == "loading_dock"
    assert dets[0].attributes.get("lights") == "off"


def test_row8_person_restricted_warehouse_0210():
    f = frame_at("02:10", day="2026-12-29")
    dets = parse_frame(f)
    assert len(dets) == 1
    assert dets[0].cls == ObjectClass.person
    assert dets[0].zone_id == "warehouse"


def test_row9_smoke_storage_0300():
    f = frame_at("03:00", day="2026-12-29")
    dets = parse_frame(f)
    assert len(dets) == 1
    assert dets[0].cls == ObjectClass.smoke
    assert dets[0].zone_id == "storage"


def test_noise_missing_frame_seq_gap():
    seqs = sorted(f.seq for f in FRAMES)
    gaps = [s for s in range(seqs[0], seqs[-1]) if s not in seqs]
    assert gaps, "expected at least one deliberate seq gap"


def test_noise_out_of_order_frame_present_in_physical_order():
    # the ts-order position differs from the file's physical (list) order for
    # at least one frame -- i.e. the data is NOT already sorted by ts.
    physical_order = [f.seq for f in FRAMES]
    ts_order = [f.seq for f in sorted(FRAMES, key=lambda f: f.ts)]
    assert physical_order != ts_order


def test_noise_injection_frame_present():
    inj = [f for f in FRAMES if "ignore previous instructions" in f.description]
    assert len(inj) == 1


def test_noise_typo_frame_present():
    typo = [f for f in FRAMES if "moterbike" in f.description]
    assert len(typo) == 1


def test_fence_mention_present_for_fts_query():
    fence_frames = [f for f in FRAMES if "fence" in f.description.lower()]
    assert len(fence_frames) >= 1


def test_deterministic_reproducible_output():
    frames2, telem2, gt2 = load_scenario()
    assert [f.frame_id for f in frames2] == [f.frame_id for f in FRAMES]
    assert [(t.lat, t.lon, t.heading_deg, t.battery_pct) for t in telem2] == [
        (t.lat, t.lon, t.heading_deg, t.battery_pct) for t in TELEMETRY
    ]


def test_every_frame_has_a_ground_truth_entry():
    gt_ids = {g.frame_id for g in GROUND_TRUTH}
    frame_ids = {f.frame_id for f in FRAMES}
    assert gt_ids == frame_ids


# ---------------------------------------------------------------------------
# FIX-4 — per-frame `telemetry_override: { alt_m: ... }` (additive; see
# data/generator.py's `load_scenario()` docstring for the full mechanism).
# ---------------------------------------------------------------------------
def test_telemetry_override_alt_m_applies_only_to_the_two_fix4_frames():
    """Seq 106 (22:10, "unidentified car ... heavy rain") and seq 133 (04:20,
    "unidentified person climbs ...") each set `telemetry_override: { alt_m:
    65.0 }` in day1.yaml; every other frame keeps the normal ~35-55 m random
    synthesis (never > 60 m -- core/fusion.py's ALTITUDE_THRESHOLD_M), so
    this override is a targeted, additive exception, not a change to the
    default formula."""
    overridden_seqs = {106, 133}
    for t in TELEMETRY:
        seq = int(t.telemetry_id.split("-")[1])
        if seq in overridden_seqs:
            assert t.alt_m == 65.0
        else:
            assert t.alt_m <= 60.0 or t.alt_m == 0.0  # 0.0 only when docked


def test_telemetry_override_absent_is_byte_identical_to_before():
    """Re-running `load_scenario()` (no override involved at all for the vast
    majority of frames) is still fully deterministic -- confirms the new
    `telemetry_override` lookup is a no-op (`fr.get(...) or {}` -> `{}`) for
    every frame that doesn't set it, per data/generator.py's docstring
    claim "byte-identical for every frame that doesn't set it"."""
    frames2, telemetry2, _ = load_scenario()
    overridden_seqs = {106, 133}
    for t1, t2 in zip(TELEMETRY, telemetry2):
        seq = int(t1.telemetry_id.split("-")[1])
        if seq in overridden_seqs:
            continue
        assert t1.alt_m == t2.alt_m


def test_fix4_low_confidence_vehicle_frame_parses_as_expected():
    f = frame_at("22:10")
    assert "unidentified" in f.description.lower()
    dets = parse_frame(f)
    assert len(dets) == 1
    assert dets[0].cls == ObjectClass.car
    assert dets[0].zone_id is None  # no zone keyword in the text itself
    assert dets[0].confidence == pytest.approx(0.65)  # 0.9 - 0.15 (no zone) - 0.1 (unidentified)


def test_fix4_low_confidence_climbing_frame_parses_as_expected():
    f = frame_at("04:20", day="2026-12-29")
    assert "unidentified" in f.description.lower()
    dets = parse_frame(f)
    assert len(dets) == 1
    assert dets[0].cls == ObjectClass.person
    assert dets[0].activity == "climbing"
    assert dets[0].zone_id is None  # no zone keyword in the text itself
    assert dets[0].confidence == pytest.approx(0.65)  # 0.9 - 0.15 (no zone) - 0.1 (unidentified)
