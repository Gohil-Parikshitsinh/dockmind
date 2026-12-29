"""tests/test_agent_recommend.py — P4-5 acceptance tests for agent/recommend.py.

All tests build an `Alert` directly (as `core/rules_engine.py` would have produced it) rather
than running the full pipeline, since `agent/recommend.py` only ever annotates an already-created
`Alert` and must never need the rules engine itself to be exercised correctly.
"""
from datetime import datetime

import pytest

from agent.recommend import enrich
from shared.models import Alert, Severity


def _make_alert(
    *,
    rule_id: str,
    recommendation: str,
    severity: Severity = Severity.medium,
    ts: datetime = datetime(2024, 1, 1, 0, 30),
    zone_id: str | None = "main_gate",
    occurrences: int = 1,
) -> Alert:
    return Alert(
        alert_id="A-0001",
        ts=ts,
        rule_id=rule_id,
        severity=severity,
        category="security",
        entity_id="VEH-001",
        zone_id=zone_id,
        message="Person loitering at main gate, 00:30.",
        explanation="Rule fired.",
        recommendation=recommendation,
        evidence_frames=["F-000001"],
        telemetry_id=None,
        confidence=0.9,
        dedup_key=f"{rule_id}|VEH-001|{zone_id}",
        occurrences=occurrences,
    )


def test_loitering_includes_dwell_and_time_context():
    """Loitering alert -> enriched recommendation includes dwell time or time-of-night."""
    alert = _make_alert(
        rule_id="loitering_night",
        recommendation="Dispatch drone to main gate at 40 m for a closer look; notify on-site guard.",
        severity=Severity.high,
        ts=datetime(2024, 1, 1, 0, 30),
    )
    out = enrich(alert, {"total_dwell_s": 620})
    assert out.startswith(alert.recommendation)
    assert "dwelling 10m20s" in out
    assert "overnight" in out  # ts_hour=0 falls in the night window


def test_repeat_vehicle_includes_visit_count():
    """Repeat vehicle alert -> enriched recommendation includes visit count context (e.g. '3rd visit')."""
    alert = _make_alert(
        rule_id="repeat_vehicle",
        recommendation="No action needed; logged for pattern-of-life tracking.",
        severity=Severity.info,
    )
    out = enrich(alert, {"visit_count": 3})
    assert out.startswith(alert.recommendation)
    assert "3rd visit" in out


def test_unknown_vehicle_night_includes_visit_count_too():
    """unknown_vehicle_night is also a repeat/visit-count-aware rule id."""
    alert = _make_alert(
        rule_id="unknown_vehicle_night",
        recommendation="Dispatch drone to loading dock to verify the vehicle before allowing access.",
        severity=Severity.medium,
    )
    out = enrich(alert, {"visit_count": 2})
    assert "2nd visit" in out


def test_restricted_zone_reflects_restricted_nature():
    """Restricted zone alert -> enriched recommendation reflects the restricted-zone nature."""
    alert = _make_alert(
        rule_id="restricted_zone_intrusion",
        recommendation="Dispatch drone immediately to warehouse; notify security and consider lockdown.",
        severity=Severity.critical,
        zone_id="warehouse",
    )
    out = enrich(alert, {})
    assert out.startswith(alert.recommendation)
    assert "restricted" in out.lower()


def test_perimeter_climbing_reflects_restricted_nature():
    """perimeter_climbing is also a restricted-zone-flavoured rule id."""
    alert = _make_alert(
        rule_id="perimeter_climbing",
        recommendation="Dispatch drone to perimeter_east immediately; notify security.",
        severity=Severity.high,
    )
    out = enrich(alert, {})
    assert "perimeter" in out.lower() or "restricted" in out.lower()


def test_low_battery_includes_battery_context():
    """Low battery alert -> enriched recommendation includes battery context."""
    alert = _make_alert(
        rule_id="low_battery_away_from_dock",
        recommendation="Command the drone to return to dock immediately.",
        severity=Severity.high,
        zone_id=None,
    )
    out = enrich(alert, {"battery_pct": 14})
    assert out.startswith(alert.recommendation)
    assert "14%" in out
    assert "critically low" in out


def test_recommendation_never_empty_for_any_case():
    """Recommendation is never empty for any of loitering/repeat-vehicle/restricted/battery."""
    cases = [
        _make_alert(rule_id="loitering_night", recommendation="Dispatch drone."),
        _make_alert(rule_id="repeat_vehicle", recommendation="No action needed."),
        _make_alert(rule_id="restricted_zone_intrusion", recommendation="Dispatch drone."),
        _make_alert(rule_id="low_battery_away_from_dock", recommendation="Return to dock."),
    ]
    for alert in cases:
        out = enrich(alert, {})
        assert out and out.strip() != ""


def test_never_empty_even_with_no_context_and_unknown_rule():
    """An alert for a rule_id this module doesn't special-case, with no context at all, still
    gets a non-empty, genuinely-enriched (not just verbatim-template) recommendation."""
    alert = _make_alert(rule_id="telemetry_loss", recommendation="Check drone link.", zone_id=None)
    out = enrich(alert, None)
    assert out
    assert out != alert.recommendation
    assert out.startswith(alert.recommendation)


def test_never_empty_even_if_alert_recommendation_itself_is_blank():
    """Defensive: even if `alert.recommendation` were somehow blank, enrich() never returns ''."""
    alert = _make_alert(rule_id="repeat_vehicle", recommendation="")
    out = enrich(alert, {"visit_count": 4})
    assert out.strip() != ""
    assert "4th visit" in out


def test_does_not_invent_facts_not_in_context_or_alert():
    """Only uses facts present in context/alert — no visit-count clause when visit_count absent."""
    alert = _make_alert(rule_id="repeat_vehicle", recommendation="No action needed.")
    out = enrich(alert, {})
    assert "visit" not in out.lower() or "visit_count" in out  # no fabricated ordinal visit claim
    assert "visit today" not in out


def test_escalation_context_for_repeated_critical_alert():
    """Severity escalation / repeated occurrences add an escalation note, without fabricating a
    visit count that isn't in context."""
    alert = _make_alert(
        rule_id="restricted_zone_intrusion",
        recommendation="Dispatch drone immediately to warehouse; notify security.",
        severity=Severity.critical,
        occurrences=3,
    )
    out = enrich(alert, {})
    assert "escalated after 3 occurrences" in out
