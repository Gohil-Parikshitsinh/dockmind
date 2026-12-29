"""tests/test_eval_metrics.py — P6-1 metrics math correctness on tiny,
hand-built fixtures (NOT the full day1.yaml run — see
tests/test_eval_run_eval.py for the real-scenario sanity check).

Every fixture here is built directly via `data/index.py`'s own write_*
functions (never raw SQL), with expected precision/recall/accuracy numbers
hand-verified in each test's docstring/comments.
"""
from __future__ import annotations

import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from data.index import init_db, write_alert, write_detections, write_frame
from eval.metrics import (
    alert_metrics,
    counts,
    detection_metrics,
    entity_reid_accuracy,
    processing_speed,
    time_to_alert_stats,
)
from shared.models import Alert, AlertStatus, Detection, Frame, FrameSource, GroundTruth, ObjectClass, Severity

TZ = timezone(timedelta(hours=5, minutes=30))


def _ts(hh: int, mm: int = 0) -> datetime:
    return datetime(2026, 12, 28, hh, mm, 0, tzinfo=TZ)


def _frame(frame_id: str, ts: datetime, detections: list[Detection] | None = None) -> Frame:
    return Frame(
        frame_id=frame_id,
        seq=int(frame_id.split("-")[1]),
        ts=ts,
        mission_id="M-01",
        description="test frame",
        source=FrameSource.simulated,
        zone_id="main_gate",
        telemetry_id=None,
        detections=detections or [],
    )


@pytest.fixture()
def conn():
    with tempfile.TemporaryDirectory() as tmp:
        c = init_db(Path(tmp) / "t.db")
        yield c
        c.close()


# ---------------------------------------------------------------------------
# detection_metrics
# ---------------------------------------------------------------------------
def test_detection_metrics_precision_recall_hand_verified(conn):
    """4 frames:
    F-000001: expected [person], actual [person]            -> person TP
    F-000002: expected [car],    actual [car, truck]         -> car TP, truck FP
    F-000003: expected [person], actual []                   -> person FN
    F-000004: expected [],       actual []                   -> no signal (excluded)

    Hand-verified overall: tp=2 (person,car), fp=1 (truck), fn=1 (person)
      precision = 2/3 = 0.6667, recall = 2/3 = 0.6667
    Per class:
      person: tp=1 fp=0 fn=1 -> precision=1.0, recall=0.5
      car:    tp=1 fp=0 fn=0 -> precision=1.0, recall=1.0
      truck:  tp=0 fp=1 fn=0 -> precision=0.0, recall=None (0 expected, 0 correct)
    """
    f1 = _frame("F-000001", _ts(7), [Detection(frame_id="F-000001", cls=ObjectClass.person, zone_id="main_gate", confidence=0.9)])
    f2 = _frame(
        "F-000002",
        _ts(8),
        [
            Detection(frame_id="F-000002", cls=ObjectClass.car, zone_id="main_gate", confidence=0.9),
            Detection(frame_id="F-000002", cls=ObjectClass.truck, zone_id="main_gate", confidence=0.9),
        ],
    )
    f3 = _frame("F-000003", _ts(9), [])
    f4 = _frame("F-000004", _ts(10), [])

    for f in (f1, f2, f3, f4):
        write_frame(conn, f)
        write_detections(conn, f.frame_id, f.detections)

    ground_truth = [
        GroundTruth(frame_id="F-000001", expected_classes=[ObjectClass.person]),
        GroundTruth(frame_id="F-000002", expected_classes=[ObjectClass.car]),
        GroundTruth(frame_id="F-000003", expected_classes=[ObjectClass.person]),
        GroundTruth(frame_id="F-000004", expected_classes=[]),
    ]

    result = detection_metrics(conn, ground_truth)
    overall = result["overall"]
    assert overall["tp"] == 2
    assert overall["fp"] == 1
    assert overall["fn"] == 1
    assert overall["precision"] == pytest.approx(2 / 3)
    assert overall["recall"] == pytest.approx(2 / 3)

    per_class = result["per_class"]
    assert per_class["person"] == {"tp": 1, "fp": 0, "fn": 1, "precision": 1.0, "recall": 0.5}
    assert per_class["car"] == {"tp": 1, "fp": 0, "fn": 0, "precision": 1.0, "recall": 1.0}
    assert per_class["truck"]["tp"] == 0
    assert per_class["truck"]["fp"] == 1
    assert per_class["truck"]["precision"] == 0.0
    assert per_class["truck"]["recall"] is None


def test_detection_metrics_no_ground_truth_rows_gives_none_overall(conn):
    """No GT rows at all -> both overall precision and recall are None (0/0),
    never a fabricated number."""
    result = detection_metrics(conn, [])
    assert result["overall"]["precision"] is None
    assert result["overall"]["recall"] is None
    assert result["per_class"] == {}


# ---------------------------------------------------------------------------
# alert_metrics
# ---------------------------------------------------------------------------
def _alert(alert_id, rule_id, ts, evidence_frames, zone_id="main_gate") -> Alert:
    return Alert(
        alert_id=alert_id,
        ts=ts,
        rule_id=rule_id,
        severity=Severity.high,
        category="security",
        entity_id=None,
        zone_id=zone_id,
        message="test alert",
        explanation="test",
        recommendation="test",
        evidence_frames=evidence_frames,
        telemetry_id=None,
        confidence=0.9,
        dedup_key=f"{rule_id}|{zone_id}",
        status=AlertStatus.open,
    )


def test_alert_metrics_precision_recall_false_alarms_hand_verified(conn):
    """2 GT expectations: (ruleA, F-000001), (ruleB, F-000002).
    3 real alerts:
      A-0001 rule=ruleA evidence=[F-000001]  -> covers expectation 1 (TP)
      A-0002 rule=ruleC evidence=[F-000003]  -> covers nothing (false alarm)
      A-0003 rule=ruleB evidence=[]          -> covers nothing (false alarm,
                                                 expectation 2 stays UNcovered)
    Hand-verified:
      expectations_total=2, covered=1 -> recall = 0.5
      alerts_total=3, covering=1 -> precision = 1/3
      false_alarms_total=2, simulated_hours=2.0 (07:00..09:00) -> 1.0/hr
    """
    write_alert(conn, _alert("A-0001", "ruleA", _ts(7, 5), ["F-000001"]))
    write_alert(conn, _alert("A-0002", "ruleC", _ts(7, 30), ["F-000003"]))
    write_alert(conn, _alert("A-0003", "ruleB", _ts(8, 0), []))

    ground_truth = [
        GroundTruth(frame_id="F-000001", expected_classes=[], expected_alert_rule="ruleA"),
        GroundTruth(frame_id="F-000002", expected_classes=[], expected_alert_rule="ruleB"),
    ]

    class _F:
        def __init__(self, ts):
            self.ts = ts

    frames = [_F(_ts(7)), _F(_ts(9))]

    result = alert_metrics(conn, ground_truth, frames)
    assert result["expectations_total"] == 2
    assert result["expectations_covered"] == 1
    assert result["recall"] == pytest.approx(0.5)
    assert result["alerts_total"] == 3
    assert result["precision"] == pytest.approx(1 / 3)
    assert result["false_alarms_total"] == 2
    assert result["simulated_hours"] == pytest.approx(2.0)
    assert result["false_alarms_per_hour"] == pytest.approx(1.0)


def test_alert_metrics_no_expectations_recall_none(conn):
    """Zero GT expected_alert_rule rows -> recall is None (nothing to recall
    against), matching the real data/scenarios/day1.yaml gap documented in
    eval/metrics.py's docstring."""
    write_alert(conn, _alert("A-0001", "ruleA", _ts(7), ["F-000001"]))
    result = alert_metrics(conn, [GroundTruth(frame_id="F-000001", expected_classes=[])], [])
    assert result["recall"] is None
    assert result["precision"] == 0.0  # the one alert covers no expectation
    assert result["false_alarms_per_hour"] is None  # zero simulated duration given


# ---------------------------------------------------------------------------
# entity_reid_accuracy
# ---------------------------------------------------------------------------
def _det_with_entity(frame_id: str, entity_id: str) -> Detection:
    return Detection(frame_id=frame_id, cls=ObjectClass.car, zone_id="main_gate", confidence=0.9, entity_id=entity_id)


def test_entity_reid_accuracy_consistent_group(conn):
    """One group, two frames, same real entity_id both times -> consistent,
    accuracy == 1.0."""
    for fid, eid in [("F-000001", "VEH-012"), ("F-000002", "VEH-012")]:
        f = _frame(fid, _ts(7), [_det_with_entity(fid, eid)])
        write_frame(conn, f)
        write_detections(conn, fid, f.detections)

    ground_truth = [
        GroundTruth(frame_id="F-000001", expected_classes=[ObjectClass.car], expected_entity="VEH-001"),
        GroundTruth(frame_id="F-000002", expected_classes=[ObjectClass.car], expected_entity="VEH-001"),
    ]
    result = entity_reid_accuracy(conn, ground_truth)
    assert result["groups_total"] == 1
    assert result["groups_consistent"] == 1
    assert result["accuracy"] == 1.0
    assert result["details"]["VEH-001"]["resolved_entity_ids"] == ["VEH-012"]


def test_entity_reid_accuracy_inconsistent_group_and_merge_error(conn):
    """3 groups:
      VEH-001: frames resolve to VEH-012, VEH-012 -> consistent
      VEH-002: frames resolve to VEH-013, VEH-014 -> inconsistent (mismatch)
      VEH-003: single frame resolves to VEH-012   -> same real id as VEH-001's
               group -> over-merging error, both VEH-001 and VEH-003 end up
               NOT counted consistent, merge_errors == 1
    judged_groups = 3 (none ambiguous), groups_consistent = 0, accuracy = 0.0
    """
    rows = [
        ("F-000001", "VEH-012"),
        ("F-000002", "VEH-012"),
        ("F-000003", "VEH-013"),
        ("F-000004", "VEH-014"),
        ("F-000005", "VEH-012"),
    ]
    for fid, eid in rows:
        f = _frame(fid, _ts(7), [_det_with_entity(fid, eid)])
        write_frame(conn, f)
        write_detections(conn, fid, f.detections)

    ground_truth = [
        GroundTruth(frame_id="F-000001", expected_classes=[ObjectClass.car], expected_entity="VEH-001"),
        GroundTruth(frame_id="F-000002", expected_classes=[ObjectClass.car], expected_entity="VEH-001"),
        GroundTruth(frame_id="F-000003", expected_classes=[ObjectClass.car], expected_entity="VEH-002"),
        GroundTruth(frame_id="F-000004", expected_classes=[ObjectClass.car], expected_entity="VEH-002"),
        GroundTruth(frame_id="F-000005", expected_classes=[ObjectClass.car], expected_entity="VEH-003"),
    ]
    result = entity_reid_accuracy(conn, ground_truth)
    assert result["groups_total"] == 3
    assert result["merge_errors"] == 1
    assert result["groups_consistent"] == 0
    assert result["accuracy"] == 0.0
    assert result["details"]["VEH-002"]["consistent"] is False


def test_entity_reid_accuracy_ambiguous_frame_excluded(conn):
    """A frame with 2 distinct entity_ids among its detections is ambiguous
    and excluded from the consistency check rather than guessed at; a group
    made ENTIRELY of ambiguous frames is excluded from accuracy's denominator
    (judged separately via groups_ambiguous, not scored as inconsistent)."""
    f = _frame(
        "F-000001",
        _ts(7),
        [_det_with_entity("F-000001", "VEH-012"), Detection(frame_id="F-000001", cls=ObjectClass.car, zone_id="main_gate", confidence=0.9, entity_id="VEH-013")],
    )
    write_frame(conn, f)
    write_detections(conn, "F-000001", f.detections)

    ground_truth = [GroundTruth(frame_id="F-000001", expected_classes=[ObjectClass.car], expected_entity="VEH-001")]
    result = entity_reid_accuracy(conn, ground_truth)
    assert result["groups_total"] == 1
    assert result["groups_ambiguous"] == 1
    assert result["accuracy"] is None  # zero judged groups


# ---------------------------------------------------------------------------
# time_to_alert_stats
# ---------------------------------------------------------------------------
def test_time_to_alert_stats_hand_verified(conn):
    """2 alerts:
      A-0001: triggering frame ts=07:00, alert ts=07:01:40 -> delta=100s
      A-0002: triggering frame ts=08:00, alert ts=08:10:00 -> delta=600s
    p50 (linear interp, n=2) = 100 + (600-100)*0.5 = 350
    p95 = 100 + (600-100)*0.95 = 575
    """
    f1 = _frame("F-000001", _ts(7, 0), [])
    f2 = _frame("F-000002", _ts(8, 0), [])
    for f in (f1, f2):
        write_frame(conn, f)
        write_detections(conn, f.frame_id, [])

    write_alert(conn, _alert("A-0001", "ruleA", _ts(7, 0) + timedelta(seconds=100), ["F-000001"]))
    write_alert(conn, _alert("A-0002", "ruleB", _ts(8, 0) + timedelta(seconds=600), ["F-000002"]))

    result = time_to_alert_stats(conn)
    assert result["n"] == 2
    assert result["p50_s"] == pytest.approx(350.0)
    assert result["p95_s"] == pytest.approx(575.0)
    assert result["skipped"] == 0


def test_time_to_alert_stats_skips_alert_with_no_resolvable_evidence(conn):
    write_alert(conn, _alert("A-0001", "ruleA", _ts(7), []))
    result = time_to_alert_stats(conn)
    assert result["n"] == 0
    assert result["skipped"] == 1


# ---------------------------------------------------------------------------
# processing_speed (pure arithmetic)
# ---------------------------------------------------------------------------
def test_processing_speed_ms_per_frame():
    result = processing_speed(elapsed_s=1.5, frame_count=150)
    assert result["ms_per_frame"] == pytest.approx(10.0)
    assert result["frame_count"] == 150


def test_processing_speed_zero_frames_is_none():
    result = processing_speed(elapsed_s=1.5, frame_count=0)
    assert result["ms_per_frame"] is None


# ---------------------------------------------------------------------------
# counts
# ---------------------------------------------------------------------------
def test_counts_hand_verified(conn):
    write_alert(conn, _alert("A-0001", "ruleA", _ts(7), ["F-000001"]))
    a2 = _alert("A-0002", "ruleB", _ts(8), ["F-000001"])
    a2.severity = Severity.critical
    a2.status = AlertStatus.needs_review
    write_alert(conn, a2)

    result = counts(conn, frame_count=42)
    assert result["frames"] == 42
    assert result["alerts_total"] == 2
    assert result["alerts_by_severity"] == {"high": 1, "critical": 1}
    assert result["needs_review"] == 1
    assert result["entities"] == 0
