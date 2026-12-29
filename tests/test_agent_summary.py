"""tests/test_agent_summary.py — P4-3 acceptance tests for agent/summary.py.

Acceptance criteria (phases/PHASE_4_AGENT.md P4-3):
  1. The summary is one sentence.
  2. Every number in it matches real DB counts.

"One sentence" check (documented, matches `agent.summary.is_one_sentence()`'s own docstring):
this module never emits a literal '.'/'!'/'?' anywhere except as a single sentence-terminator
at the very end (HH:MM display times use a colon, not a period; zone/vehicle display names carry
no punctuation) -- so counting total occurrences of those three characters and requiring at most
one, at the very end, is an exact check for this module's output.

"Numbers match DB counts" check: rather than grabbing every digit substring in the text
(the phase file's own worked example embeds a vehicle name "F150" that contains digits that are
NOT a count -- "a blue Ford F150" -- so a blind digit-grep would false-positive), this test parses
the SPECIFIC numeric facts out of the sentence by the exact phrasing `_compose_sentence()` uses
("logged N visits by", "raising N alerts (M critical)") and cross-checks each against a real,
independently-computed count: the top vehicle's `Entity.visit_count` (via `agent.tools.
list_entities()`), and the total/critical alert counts (via `agent.tools.list_alerts()`), built
against a real `run_scenario("day1")` DB, per the acceptance criterion.
"""
from __future__ import annotations

import re

import pytest

from agent.summary import (
    _narrative_priority,
    _top_alert_phrases,
    generate_hour_summaries,
    is_one_sentence,
    one_sentence_summary,
)
from agent.tools import list_alerts, list_entities, search_frames
from core.pipeline import run_scenario
from data.index import init_db, list_summaries

_VEHICLE_CLASSES = {"car", "truck", "van", "motorcycle", "bicycle"}

_VISITS_RE = re.compile(r"logged (\d+) visits by")
_ALERTS_RE = re.compile(r"raising (\d+) alerts \((\d+) critical\)")


@pytest.fixture(scope="module")
def day1_conn(tmp_path_factory):
    """One shared day1 DB, built once per test module (run_scenario is deterministic --
    see core/pipeline.py's own docstring -- so sharing a connection across these
    read-mostly tests is safe, matching tests/test_agent_tools.py's own fixture)."""
    db_path = tmp_path_factory.mktemp("agent_summary") / "day1.db"
    result = run_scenario("day1", db_path=db_path)
    assert result.frames_processed > 0
    assert result.alerts_created > 0  # day1 must have real alerts for this module's tests to mean anything
    conn = init_db(db_path)
    yield conn
    conn.close()


# ===========================================================================
# is_one_sentence() -- the exact heuristic this module's own output must pass
# ===========================================================================
def test_is_one_sentence_accepts_single_terminator():
    assert is_one_sentence("Over the day the drone logged 2 visits by a Ford F150, raising 5 alerts (2 critical).")


def test_is_one_sentence_accepts_no_terminator():
    assert is_one_sentence("no terminal punctuation at all")


def test_is_one_sentence_rejects_two_sentences():
    assert not is_one_sentence("First sentence. Second sentence.")


def test_is_one_sentence_rejects_terminator_not_at_the_end():
    assert not is_one_sentence("A sentence. with trailing words after the period")


# ===========================================================================
# one_sentence_summary() -- real day1 DB, real cross-checked numbers
# ===========================================================================
def test_one_sentence_summary_is_one_sentence(day1_conn):
    out = one_sentence_summary(day1_conn)
    assert isinstance(out, dict)
    assert set(out) == {"text", "source"}
    assert is_one_sentence(out["text"])


def test_one_sentence_summary_source_is_deterministic_offline(day1_conn):
    """Overnight default: no `use_llm`, so source is always 'deterministic' (never invented)."""
    out = one_sentence_summary(day1_conn)
    assert out["source"] == "deterministic"


def test_one_sentence_summary_visit_count_matches_real_entity(day1_conn):
    """The 'logged N visits by <vehicle>' clause's N must equal the real top vehicle entity's
    `visit_count` in the index (ties broken by entity_id, matching `_top_vehicle()`)."""
    text = one_sentence_summary(day1_conn)["text"]
    m = _VISITS_RE.search(text)
    assert m, f"expected a 'logged N visits by' clause in: {text!r}"
    claimed_visits = int(m.group(1))

    vehicles = [e for e in list_entities(day1_conn) if e["cls"] in _VEHICLE_CLASSES]
    assert vehicles, "day1 must have at least one vehicle entity for this test to mean anything"
    real_top_visits = max(e["visit_count"] for e in vehicles)
    assert claimed_visits == real_top_visits


def test_one_sentence_summary_alert_counts_match_real_db(day1_conn):
    """The 'raising N alerts (M critical)' clause's N/M must equal the real total alert count
    and real critical-severity alert count in the index."""
    text = one_sentence_summary(day1_conn)["text"]
    m = _ALERTS_RE.search(text)
    assert m, f"expected a 'raising N alerts (M critical)' clause in: {text!r}"
    claimed_total, claimed_critical = int(m.group(1)), int(m.group(2))

    all_alerts = list_alerts(day1_conn)
    real_total = len(all_alerts)
    real_critical = sum(1 for a in all_alerts if a["severity"] == "critical")
    assert claimed_total == real_total
    assert claimed_critical == real_critical


_SEVERITY_RANK = {"critical": 5, "high": 4, "medium": 3, "low": 2, "info": 1}


def test_one_sentence_summary_mentions_real_alert_messages(day1_conn):
    """The named-event clauses are the real alerts' own `message` field (SCHEMA.md's exact
    format), just re-cased -- never invented wording -- so the highest-severity,
    highest-narrative-priority (FIX-5; earliest-ts only as the final tie-break, matching
    `_top_alert_phrases()`'s own ranking) real alert's zone/time substring must appear verbatim
    in the summary."""
    text = one_sentence_summary(day1_conn)["text"]
    all_alerts = list_alerts(day1_conn)
    ranked = sorted(
        all_alerts,
        key=lambda a: (-_SEVERITY_RANK.get(a["severity"], 0), _narrative_priority(a.get("rule_id")), a["ts"]),
    )
    top = ranked[0]
    # the alert's own zone/time tail (e.g. "main gate, 23:56") must be present verbatim
    tail = top["message"].rstrip(". ").split(" at ", 1)[-1] if " at " in top["message"] else None
    if tail:
        assert tail in text


def test_one_sentence_summary_leads_with_narratively_critical_event_over_low_battery(day1_conn):
    """FIX-5: against the REAL day1 scenario (which has multiple critical-severity alerts,
    including an escalated `low_battery_away_from_dock` that happens to occur earliest in time),
    the generated sentence must name at least one of the narratively higher-priority critical
    security/safety events (`restricted_zone_intrusion`, `fire_smoke`, `loitering_night`) in its
    embedded alert clause, rather than leading with the low-battery/telemetry one purely because
    it happened first chronologically."""
    all_alerts = list_alerts(day1_conn)
    criticals = [a for a in all_alerts if a["severity"] == "critical"]
    critical_rule_ids = {a["rule_id"] for a in criticals}
    assert len(criticals) >= 2, "this test needs multiple real critical alerts to mean anything"
    assert "low_battery_away_from_dock" in critical_rule_ids, (
        "this test needs the real scenario to still contain the low-battery/telemetry critical "
        "whose chronological-only tie-break this fix corrects"
    )
    higher_priority_critical_rule_ids = critical_rule_ids & {
        "restricted_zone_intrusion",
        "fire_smoke",
        "loitering_night",
    }
    assert higher_priority_critical_rule_ids, (
        "this test needs at least one higher-narrative-priority critical alert in the real scenario"
    )

    text = one_sentence_summary(day1_conn)["text"]

    named_higher_priority = False
    for a in criticals:
        if a["rule_id"] not in higher_priority_critical_rule_ids:
            continue
        tail = a["message"].rstrip(". ").split(" at ", 1)[-1] if " at " in a["message"] else None
        if tail and tail in text:
            named_higher_priority = True
            break
    assert named_higher_priority, f"expected a higher-priority critical event named in: {text!r}"

    # And the low-battery alert's own zone/time tail must NOT be the one leading the sentence
    # (it may still appear if there happen to be >2 top-ranked phrases worth naming, but the
    # low-battery tail must not be the FIRST alert clause in the sentence).
    low_battery = next(a for a in criticals if a["rule_id"] == "low_battery_away_from_dock")
    low_battery_tail = low_battery["message"].rstrip(". ").split(" at ", 1)[-1]
    first_clause_end = text.find(" and ")
    first_clause = text[: first_clause_end if first_clause_end != -1 else len(text)]
    assert low_battery_tail not in first_clause


# ===========================================================================
# _top_alert_phrases() narrative-priority ordering -- synthetic, isolates the
# sorting logic (FIX-5) from whatever the real day1 scenario happens to contain
# ===========================================================================
def test_top_alert_phrases_ranks_intrusion_above_earlier_low_battery():
    """A `restricted_zone_intrusion` alert that occurred LATER in time than a same-severity
    `low_battery_away_from_dock` alert must still rank first: narrative priority is the
    secondary sort key, used ABOVE the timestamp tie-break."""
    low_battery = {
        "rule_id": "low_battery_away_from_dock",
        "severity": "critical",
        "ts": "2026-12-28T10:00:00+00:00",
        "message": "Drone battery low (15%) away from dock, 10:00.",
    }
    intrusion = {
        "rule_id": "restricted_zone_intrusion",
        "severity": "critical",
        "ts": "2026-12-28T20:00:00+00:00",  # ten hours LATER than the low-battery alert
        "message": "Person inside restricted warehouse, 20:00.",
    }
    phrases = _top_alert_phrases([low_battery, intrusion], limit=2)
    assert phrases[0] == "a person inside restricted warehouse, 20:00"
    assert phrases[1] == "a drone battery low (15%) away from dock, 10:00"


def test_top_alert_phrases_narrative_priority_full_ordering():
    """All documented tiers, deliberately shuffled and all same severity so only narrative
    priority (not severity) drives the order, with ts constant so ties are resolved purely by
    priority tier."""
    same_ts = "2026-12-28T12:00:00+00:00"
    alerts = [
        {"rule_id": "telemetry_loss", "severity": "high", "ts": same_ts, "message": "Drone telemetry lost, 12:00."},
        {
            "rule_id": "repeat_vehicle",
            "severity": "high",
            "ts": same_ts,
            "message": "Repeat vehicle at main gate, 12:00.",
        },
        {
            "rule_id": "loitering_night",
            "severity": "high",
            "ts": same_ts,
            "message": "Person loitering at main gate, 12:00.",
        },
        {
            "rule_id": "fire_smoke",
            "severity": "high",
            "ts": same_ts,
            "message": "Fire or smoke detected at storage area, 12:00.",
        },
        {
            "rule_id": "restricted_zone_intrusion",
            "severity": "high",
            "ts": same_ts,
            "message": "Person inside restricted warehouse, 12:00.",
        },
    ]
    phrases = _top_alert_phrases(alerts, limit=5)
    assert phrases[0] == "a person inside restricted warehouse, 12:00"  # tier 1
    assert phrases[1] == "a fire or smoke detected at storage area, 12:00"  # tier 2
    assert phrases[2] == "a person loitering at main gate, 12:00"  # tier 3
    assert phrases[3] == "a repeat vehicle at main gate, 12:00"  # tier 4
    assert phrases[4] == "a drone telemetry lost, 12:00"  # tier 5 (lowest)


def test_narrative_priority_unrecognized_rule_id_defaults_to_lowest_tier():
    assert _narrative_priority("some_future_rule") == _narrative_priority("low_battery_away_from_dock")


def test_one_sentence_summary_scoped_window_uses_direct_query(day1_conn):
    """start/end given -> skips the hour hierarchy, still one sentence, still real counts."""
    all_alerts = list_alerts(day1_conn)
    midpoint = all_alerts[len(all_alerts) // 2]["ts"]
    out = one_sentence_summary(day1_conn, start=midpoint)
    assert is_one_sentence(out["text"])
    windowed = list_alerts(day1_conn, start=midpoint)
    m = _ALERTS_RE.search(out["text"])
    if windowed:
        assert m is not None
        assert int(m.group(1)) == len(windowed)
    else:
        assert m is None  # no "raising" clause at all when the window has zero alerts


def test_one_sentence_summary_never_raises_on_empty_db(tmp_path):
    """Graceful degradation: a DB with zero frames/alerts/entities still returns a valid
    one-sentence summary, never crashes."""
    conn = init_db(tmp_path / "empty.db")
    out = one_sentence_summary(conn)
    assert is_one_sentence(out["text"])
    assert out["source"] == "deterministic"
    assert "logged activity across the site" in out["text"]
    conn.close()


# ===========================================================================
# generate_hour_summaries() -- the hierarchy's base layer
# ===========================================================================
def test_generate_hour_summaries_only_writes_active_hours(day1_conn):
    hours = generate_hour_summaries(day1_conn)
    assert hours, "day1 must have at least one active hour"
    for h in hours:
        assert h["frame_count"] > 0 or h["alert_count"] > 0
        assert is_one_sentence(h["text"])


def test_generate_hour_summaries_frame_total_matches_real_count(day1_conn):
    """Sum of per-hour frame_count == total frames in the index (one full bucketing pass,
    nothing double-counted or dropped at hour boundaries)."""
    hours = generate_hour_summaries(day1_conn)
    total_from_hours = sum(h["frame_count"] for h in hours)
    real_total = len(search_frames(day1_conn))
    assert total_from_hours == real_total


def test_generate_hour_summaries_alert_total_matches_real_count(day1_conn):
    hours = generate_hour_summaries(day1_conn)
    total_from_hours = sum(h["alert_count"] for h in hours)
    real_total = len(list_alerts(day1_conn))
    assert total_from_hours == real_total


def test_day_summary_is_composed_from_hour_sums_not_a_fresh_query(day1_conn):
    """The day summary's alert/critical numbers must equal the SUM of the hour summaries'
    numbers (proving composition, not two independently-agreeing computations)."""
    hours = generate_hour_summaries(day1_conn)
    expected_total = sum(h["alert_count"] for h in hours)
    expected_critical = sum(h["critical_count"] for h in hours)

    text = one_sentence_summary(day1_conn)["text"]
    m = _ALERTS_RE.search(text)
    assert m
    assert int(m.group(1)) == expected_total
    assert int(m.group(2)) == expected_critical


def test_hour_and_day_summaries_persisted_to_summaries_table(day1_conn):
    one_sentence_summary(day1_conn)  # also calls generate_hour_summaries() internally
    hour_rows = list_summaries(day1_conn, scope="hour")
    day_rows = list_summaries(day1_conn, scope="day")
    assert len(hour_rows) > 0
    assert len(day_rows) > 0
    for row in hour_rows:
        assert row["start_ts"] and row["end_ts"]
        assert is_one_sentence(row["text"])
        assert row["source"] == "deterministic"


# ===========================================================================
# Live-mode rephrase plumbing (mocked -- never a real network call)
# ===========================================================================
def test_live_rephrase_accepted_when_numbers_and_sentence_preserved(day1_conn, monkeypatch):
    from agent.llm import LLMResult

    deterministic = one_sentence_summary(day1_conn)["text"]
    # A cosmetic rephrase (reworded opening, every number/time untouched) must be accepted.
    rephrased = deterministic.replace(
        "Over the day the drone logged", "Across the day, the drone recorded", 1
    )
    assert rephrased != deterministic

    def fake_complete(prompt, *, system=None, json_schema=None, purpose, fallback_fn):
        return LLMResult(text=rephrased, source="live", provider="gemini")

    monkeypatch.setattr("agent.llm.complete", fake_complete)
    out = one_sentence_summary(day1_conn, use_llm=True)
    assert out["text"] == rephrased
    assert out["source"] == "live"


def test_live_rephrase_rejected_on_number_mismatch_falls_back(day1_conn, monkeypatch):
    from agent.llm import LLMResult

    def fake_complete(prompt, *, system=None, json_schema=None, purpose, fallback_fn):
        return LLMResult(text="Something happened today, raising some alerts.", source="live", provider="gemini")

    monkeypatch.setattr("agent.llm.complete", fake_complete)
    deterministic = one_sentence_summary(day1_conn)["text"]
    out = one_sentence_summary(day1_conn, use_llm=True)
    assert out["text"] == deterministic
    assert out["source"] == "deterministic"


def test_live_rephrase_rejected_on_extra_sentence_falls_back(day1_conn, monkeypatch):
    from agent.llm import LLMResult

    def fake_complete(prompt, *, system=None, json_schema=None, purpose, fallback_fn):
        det = fallback_fn()
        return LLMResult(text=det + " This is an extra sentence.", source="live", provider="gemini")

    monkeypatch.setattr("agent.llm.complete", fake_complete)
    deterministic = one_sentence_summary(day1_conn)["text"]
    out = one_sentence_summary(day1_conn, use_llm=True)
    assert out["text"] == deterministic
    assert out["source"] == "deterministic"


def test_use_llm_true_offline_mode_never_calls_network_and_stays_deterministic(day1_conn, monkeypatch):
    """Default overnight mode: DOCKMIND_LLM_MODE unset/offline -> agent.llm.complete() itself
    takes the fallback_fn branch before ever touching httpx -- no network call, no mocking of
    httpx needed here, source stays 'deterministic'."""
    monkeypatch.delenv("DOCKMIND_LLM_MODE", raising=False)
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    deterministic = one_sentence_summary(day1_conn)["text"]
    out = one_sentence_summary(day1_conn, use_llm=True)
    assert out["text"] == deterministic
    assert out["source"] == "deterministic"
