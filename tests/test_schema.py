"""Schema freeze tests: every model in shared/models.py instantiates with sample
data matching SCHEMA.md, enums match, and log/alert message formats match the
exact strings SCHEMA.md and SPEC.md require.
"""
from datetime import datetime

import pytest
import yaml

from shared.models import (
    Alert,
    AlertStatus,
    Detection,
    Entity,
    EntityStatus,
    Event,
    EventType,
    Frame,
    FrameSource,
    GroundTruth,
    LogLine,
    ObjectClass,
    RawFrame,
    Severity,
    TelemetryPoint,
)

TS = datetime.fromisoformat("2026-12-28T12:00:00+05:30")


def test_object_class_enum_values():
    assert {m.value for m in ObjectClass} == {
        "person", "car", "truck", "van", "motorcycle", "bicycle",
        "animal", "fire", "smoke", "unknown",
    }


def test_severity_enum_values():
    assert [s.value for s in Severity] == ["info", "low", "medium", "high", "critical"]


def test_alert_status_enum_values():
    assert {s.value for s in AlertStatus} == {
        "open", "ack", "resolved", "false_positive", "needs_review",
    }


def test_alert_instantiates_with_needs_review_status():
    alert = Alert(
        alert_id="A-0002",
        ts=TS,
        rule_id="unknown_vehicle_no_lights",
        severity=Severity.medium,
        category="security",
        entity_id=None,
        zone_id="loading_dock",
        message="Unknown vehicle at loading dock, 01:30.",
        explanation="Confidence below review_threshold; routed for operator review.",
        recommendation="Review evidence frames before escalating.",
        evidence_frames=["F-000100"],
        telemetry_id=None,
        confidence=0.45,
        dedup_key="unknown_vehicle_no_lights|None|loading_dock",
        occurrences=1,
        status=AlertStatus.needs_review,
    )
    assert alert.status == AlertStatus.needs_review


def test_entity_status_enum_values():
    assert {s.value for s in EntityStatus} == {"authorised", "known", "unknown", "watchlist"}


def test_frame_source_enum_values():
    assert {s.value for s in FrameSource} == {"simulated", "vlm", "detector"}


def test_event_type_enum_values():
    assert {t.value for t in EventType} == {"seen", "enter", "exit", "dwell"}


def test_telemetry_point_instantiates():
    tp = TelemetryPoint(
        telemetry_id="T-000001",
        mission_id="M-01",
        ts=TS,
        lat=12.9716,
        lon=77.5946,
        alt_m=45.0,
        heading_deg=180.0,
        battery_pct=87.5,
        zone_id="main_gate",
        mode="patrol",
    )
    assert tp.mode == "patrol"
    assert tp.zone_id == "main_gate"


def test_raw_frame_instantiates():
    rf = RawFrame(
        frame_id="F-000001",
        seq=1,
        ts=TS,
        mission_id="M-01",
        description="blue Ford F150 pickup parked at garage",
        source=FrameSource.simulated,
    )
    assert rf.image_uri is None
    assert rf.source == FrameSource.simulated


def test_detection_instantiates_and_validates_confidence_bounds():
    det = Detection(
        frame_id="F-000001",
        cls=ObjectClass.truck,
        attributes={"color": "blue", "make": "ford", "model": "f150", "lights": "off"},
        zone_id="garage",
        activity="parked",
        confidence=0.92,
    )
    assert det.entity_id is None
    assert det.attributes["model"] == "f150"

    with pytest.raises(Exception):
        Detection(frame_id="F-000001", cls=ObjectClass.truck, zone_id=None, confidence=1.5)


def test_frame_instantiates_with_detections():
    det = Detection(
        frame_id="F-000001",
        cls=ObjectClass.truck,
        zone_id="garage",
        confidence=0.9,
    )
    frame = Frame(
        frame_id="F-000001",
        seq=1,
        ts=TS,
        mission_id="M-01",
        description="blue Ford F150 pickup parked at garage",
        source=FrameSource.simulated,
        zone_id="garage",
        telemetry_id="T-000001",
        detections=[det],
    )
    assert len(frame.detections) == 1


def test_entity_instantiates():
    ent = Entity(
        entity_id="VEH-001",
        cls=ObjectClass.truck,
        signature="truck|blue|ford|f150",
        display_name="Blue Ford F150",
        status=EntityStatus.unknown,
        first_seen=TS,
        last_seen=TS,
        visit_count=1,
        zones=["garage"],
        total_dwell_s=0,
    )
    assert ent.display_name == "Blue Ford F150"


def test_event_instantiates():
    ev = Event(
        ts=TS,
        entity_id="VEH-001",
        type=EventType.enter,
        zone_id="garage",
        frame_id="F-000001",
        payload={"dwell_s": 600},
    )
    assert ev.event_id is None
    assert ev.payload["dwell_s"] == 600


def test_alert_instantiates_with_exact_message_format():
    alert = Alert(
        alert_id="A-0001",
        ts=datetime.fromisoformat("2026-12-28T00:01:00+05:30"),
        rule_id="loitering_night",
        severity=Severity.high,
        category="security",
        entity_id=None,
        zone_id="main_gate",
        message="Person loitering at main gate, 00:01.",
        explanation="Unknown person dwelling >300s at main_gate between 22:00-05:00.",
        recommendation="Dispatch drone to main gate at 40 m for a closer look; notify on-site guard.",
        evidence_frames=["F-000231", "F-000232"],
        telemetry_id=None,
        confidence=0.81,
        dedup_key="loitering_night|None|main_gate",
        occurrences=1,
        status=AlertStatus.open,
    )
    assert alert.message == "Person loitering at main gate, 00:01."


def test_log_line_instantiates_with_exact_message_format():
    log = LogLine(
        ts=TS,
        frame_id="F-000045",
        entity_id="VEH-001",
        message="Blue Ford F150 spotted at garage, 12:00.",
    )
    assert log.message == "Blue Ford F150 spotted at garage, 12:00."


def test_ground_truth_instantiates():
    gt = GroundTruth(
        frame_id="F-000001",
        expected_classes=[ObjectClass.truck],
        expected_alert_rule=None,
        expected_entity="VEH-001",
    )
    assert gt.expected_classes == [ObjectClass.truck]


def test_site_yaml_has_review_threshold():
    with open("shared/site.yaml") as f:
        site = yaml.safe_load(f)

    assert site["review_threshold"] == 0.6


def test_site_yaml_zones_match_schema_md():
    with open("shared/site.yaml") as f:
        site = yaml.safe_load(f)

    assert site["site"]["timezone"] == "Asia/Kolkata"

    zone_ids = {z["zone_id"] for z in site["zones"]}
    expected_zone_ids = {
        "main_gate", "garage", "parking", "loading_dock",
        "perimeter_east", "warehouse", "storage", "dock",
    }
    assert zone_ids == expected_zone_ids

    warehouse = next(z for z in site["zones"] if z["zone_id"] == "warehouse")
    assert warehouse["restricted"] is True

    non_restricted = [z["zone_id"] for z in site["zones"] if z["zone_id"] != "warehouse"]
    for zid in non_restricted:
        zone = next(z for z in site["zones"] if z["zone_id"] == zid)
        assert zone["restricted"] is False


def test_site_yaml_has_authorised_entities():
    with open("shared/site.yaml") as f:
        site = yaml.safe_load(f)

    assert len(site["authorised_entities"]) >= 2
    statuses = {e["status"] for e in site["authorised_entities"]}
    assert "authorised" in statuses or "known" in statuses
