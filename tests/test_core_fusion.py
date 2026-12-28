"""tests/test_core_fusion.py — acceptance tests for core/fusion.py (P3-1)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.fusion import fuse
from shared.models import Detection, FrameSource, ObjectClass, RawFrame, TelemetryPoint

TZ = timezone(timedelta(hours=5, minutes=30))
BASE_TS = datetime(2026, 12, 28, 12, 0, 0, tzinfo=TZ)


def _frame(ts=BASE_TS, frame_id="F-000001", seq=1) -> RawFrame:
    return RawFrame(
        frame_id=frame_id,
        seq=seq,
        ts=ts,
        mission_id="M-01",
        description="blue Ford F150 pickup parked at garage",
        source=FrameSource.simulated,
    )


def _det(zone_id=None, confidence=0.9, cls=ObjectClass.truck) -> Detection:
    return Detection(
        frame_id="F-000001",
        cls=cls,
        attributes={"color": "blue", "make": "ford", "model": "f150"},
        zone_id=zone_id,
        activity="parked",
        confidence=confidence,
    )


def _tp(ts, telemetry_id, zone_id="garage", alt_m=35.0, battery_pct=80.0) -> TelemetryPoint:
    return TelemetryPoint(
        telemetry_id=telemetry_id,
        mission_id="M-01",
        ts=ts,
        lat=12.97,
        lon=77.59,
        alt_m=alt_m,
        heading_deg=0.0,
        battery_pct=battery_pct,
        zone_id=zone_id,
    )


# ---------------------------------------------------------------------------
# nearest-match
# ---------------------------------------------------------------------------

def test_nearest_match_selected_among_several_close_points():
    frame = _frame()
    telemetry = [
        _tp(BASE_TS - timedelta(seconds=8), "T-000001", zone_id="dock"),
        _tp(BASE_TS - timedelta(seconds=1), "T-000002", zone_id="garage"),  # nearest
        _tp(BASE_TS + timedelta(seconds=6), "T-000003", zone_id="parking"),
    ]
    fused = fuse(frame, [_det()], telemetry)
    assert fused.telemetry_id == "T-000002"


# ---------------------------------------------------------------------------
# missing telemetry
# ---------------------------------------------------------------------------

def test_missing_telemetry_gap_over_10s_yields_none():
    frame = _frame()
    telemetry = [_tp(BASE_TS - timedelta(seconds=11), "T-000001")]
    fused = fuse(frame, [_det()], telemetry)
    assert fused.telemetry_id is None


def test_missing_telemetry_empty_list_yields_none():
    frame = _frame()
    fused = fuse(frame, [_det()], [])
    assert fused.telemetry_id is None


# ---------------------------------------------------------------------------
# zone fallback
# ---------------------------------------------------------------------------

def test_zone_fallback_uses_telemetry_zone_when_detection_has_none():
    frame = _frame()
    telemetry = [_tp(BASE_TS, "T-000001", zone_id="loading_dock")]
    fused = fuse(frame, [_det(zone_id=None)], telemetry)
    assert fused.detections[0].zone_id == "loading_dock"
    assert fused.zone_id == "loading_dock"


def test_detection_own_zone_is_kept_over_telemetry_zone():
    frame = _frame()
    telemetry = [_tp(BASE_TS, "T-000001", zone_id="loading_dock")]
    fused = fuse(frame, [_det(zone_id="garage")], telemetry)
    assert fused.detections[0].zone_id == "garage"
    assert fused.zone_id == "garage"


# ---------------------------------------------------------------------------
# confidence factors (individual)
# ---------------------------------------------------------------------------

def test_confidence_altitude_factor_applied_above_60m():
    frame = _frame()
    telemetry = [_tp(BASE_TS, "T-000001", alt_m=70.0, battery_pct=80.0)]
    fused = fuse(frame, [_det(confidence=0.9)], telemetry)
    assert fused.detections[0].confidence == pytest.approx(0.9 * 0.85)


def test_confidence_battery_factor_applied_below_20pct():
    frame = _frame()
    telemetry = [_tp(BASE_TS, "T-000001", alt_m=30.0, battery_pct=15.0)]
    fused = fuse(frame, [_det(confidence=0.9)], telemetry)
    assert fused.detections[0].confidence == pytest.approx(0.9 * 0.9)


def test_confidence_telemetry_missing_factor_applied():
    frame = _frame()
    fused = fuse(frame, [_det(confidence=0.9)], [])
    assert fused.detections[0].confidence == pytest.approx(0.9 * 0.8)


def test_confidence_no_factors_applied_when_normal():
    frame = _frame()
    telemetry = [_tp(BASE_TS, "T-000001", alt_m=30.0, battery_pct=80.0)]
    fused = fuse(frame, [_det(confidence=0.9)], telemetry)
    assert fused.detections[0].confidence == pytest.approx(0.9)


# ---------------------------------------------------------------------------
# confidence factors (combined) + clamping
# ---------------------------------------------------------------------------

def test_confidence_altitude_and_battery_combined_multiplicatively():
    frame = _frame()
    telemetry = [_tp(BASE_TS, "T-000001", alt_m=70.0, battery_pct=10.0)]
    fused = fuse(frame, [_det(confidence=0.9)], telemetry)
    assert fused.detections[0].confidence == pytest.approx(0.9 * 0.85 * 0.9)


def test_confidence_clamped_to_zero_one_range():
    frame = _frame()
    telemetry = [_tp(BASE_TS, "T-000001", alt_m=70.0, battery_pct=10.0)]
    fused = fuse(frame, [_det(confidence=0.0)], telemetry)
    assert 0.0 <= fused.detections[0].confidence <= 1.0
    assert fused.detections[0].confidence == pytest.approx(0.0)


def test_confidence_telemetry_missing_and_altitude_do_not_both_apply():
    """Altitude/battery factors only make sense when telemetry was matched;
    when telemetry is missing only the missing-telemetry factor applies."""
    frame = _frame()
    fused = fuse(frame, [_det(confidence=0.9)], [_tp(BASE_TS - timedelta(seconds=30), "T-000001", alt_m=70.0)])
    assert fused.detections[0].confidence == pytest.approx(0.9 * 0.8)


# ---------------------------------------------------------------------------
# misc sanity
# ---------------------------------------------------------------------------

def test_fuse_preserves_frame_fields():
    frame = _frame()
    telemetry = [_tp(BASE_TS, "T-000001")]
    fused = fuse(frame, [_det()], telemetry)
    assert fused.frame_id == frame.frame_id
    assert fused.seq == frame.seq
    assert fused.ts == frame.ts
    assert fused.mission_id == frame.mission_id
    assert fused.description == frame.description
    assert fused.source == frame.source


def test_fuse_with_no_detections_still_resolves_frame_zone_from_telemetry():
    frame = _frame()
    telemetry = [_tp(BASE_TS, "T-000001", zone_id="warehouse")]
    fused = fuse(frame, [], telemetry)
    assert fused.detections == []
    assert fused.zone_id == "warehouse"
    assert fused.telemetry_id == "T-000001"
