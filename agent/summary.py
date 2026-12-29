"""agent/summary.py — P4-3: one-sentence + hierarchical (hourly -> day) summaries.

CLAUDE.md / ARCHITECTURE.md: the LLM may *explain/summarise*, never invent facts, and every
number in a summary must be independently verifiable against the real index. This module reads
exclusively through `agent/tools.py` (ARCHITECTURE.md §5's "these are the ONLY way the agent
reads data") and builds its text from a deterministic template over real counts pulled from
there -- never from raw frame description text, and never from an LLM call by default.

Hierarchy / "long-video scalability" story (phases/PHASE_4_AGENT.md P4-3)
---------------------------------------------------------------------------
`generate_hour_summaries()` makes exactly ONE pass over the frames/alerts currently in the index
(`search_frames(conn)` / `list_alerts(conn)`, each a single query, not one query per hour) and
buckets them into hour-wide groups in Python. Each hour's bucket (frame count, alerts, critical
count) is written to the `summaries` table (`scope="hour"`) as its own one-sentence summary.

`one_sentence_summary()` -- the day-level summary -- then COMPOSES its numbers by *summing the
already-computed per-hour counts* and reusing the alerts already collected per hour, instead of
re-scanning the frames/alerts a second time. In this demo the one-pass bucketing and a fresh
full-range query happen to cost about the same (SQLite's indexed `idx_frames_ts`/`idx_alerts_ts`
make either cheap), but the pattern is the one that matters at scale: on a multi-day index you
would run `generate_hour_summaries()` incrementally as new hours complete, and the day/week
summary would only ever touch the (far smaller) set of already-produced hour summaries plus O(1)
per-entity lifetime stats -- never re-reading or re-analysing every frame description again. That
is what "composed from hours, not re-derived from scratch" means here, and this module's own
tests assert the day summary's numbers equal the sum of the hour summaries' numbers to prove the
composition is real, not just two independent computations that happen to agree.

Grounding enforcement for the (offline-default, mock-tested) live rephrase path is documented on
`_maybe_rephrase()` below.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta

from agent.tools import list_alerts, list_entities, search_frames
from data.index import write_summary

logger = logging.getLogger(__name__)

# Vehicle-ish ObjectClass values (shared/models.py) used to pick the "notable vehicle" clause.
_VEHICLE_CLASSES = {"car", "truck", "van", "motorcycle", "bicycle"}

_SEVERITY_RANK = {"critical": 5, "high": 4, "medium": 3, "low": 2, "info": 1}

_TIME_TOKEN_RE = re.compile(r"\d{2}:\d{2}")
_INT_TOKEN_RE = re.compile(r"\d+")

# ---------------------------------------------------------------------------
# Narrative priority (FIX-5): a secondary tie-break, used ABOVE the timestamp
# tie-break, so that when two alerts share the same `severity` the one a human
# reader of a one-sentence headline would consider more newsworthy is named
# first -- not just whichever happened to fire earliest in the day.
#
# All 9 real rule_ids (core/rules/security.yaml + core/rules/safety.yaml), ranked:
#   1. restricted_zone_intrusion -- a person physically inside a restricted zone;
#      the single most serious thing this system detects.
#   2. fire_smoke, person_down   -- immediate, irreversible physical danger to
#      people or the site (person_down is not named in the brief's literal
#      "intrusion, smoke, loitering" list, but a possible medical emergency is
#      at least as narratively urgent as a fire, so it is grouped with
#      fire_smoke rather than left in the lowest default tier).
#   3. loitering_night, perimeter_climbing -- person-related security events:
#      suspicious but not (yet) a confirmed intrusion or physical emergency.
#   4. unknown_vehicle_night, repeat_vehicle -- vehicle-related security events;
#      lower narrative stakes than a person on foot in/around a restricted area.
#   5. low_battery_away_from_dock, telemetry_loss -- drone telemetry/maintenance
#      conditions: operationally important, but about the PLATFORM, not a
#      security/safety event on site, so least newsworthy even at "critical"
#      severity (e.g. an escalated low-battery alert).
#
# Any rule_id not in this table (future rules) defaults to tier 5 -- the brief's
# own "same tier as 5" option -- on the reasoning that an unrecognized rule is
# unlikely to be a known person/vehicle security event and should not jump
# ahead of the ones this table knows are security-critical.
# ---------------------------------------------------------------------------
_RULE_NARRATIVE_PRIORITY: dict[str, int] = {
    "restricted_zone_intrusion": 1,
    "fire_smoke": 2,
    "person_down": 2,
    "loitering_night": 3,
    "perimeter_climbing": 3,
    "unknown_vehicle_night": 4,
    "repeat_vehicle": 4,
    "low_battery_away_from_dock": 5,
    "telemetry_loss": 5,
}
_DEFAULT_NARRATIVE_PRIORITY = 5


def _narrative_priority(rule_id: str | None) -> int:
    return _RULE_NARRATIVE_PRIORITY.get(rule_id or "", _DEFAULT_NARRATIVE_PRIORITY)


# Words (lower-cased) that take "an" rather than "a" in `_alert_phrase()` below.
# Only "unknown" (from "Unknown vehicle at ...") occurs across the real rule
# messages today, but the set is written generically rather than special-cased.
_AN_WORDS_FIRST_LETTERS = set("aeiou")


# ===========================================================================
# shared helpers
# ===========================================================================
def _severity_rank(sev: str | None) -> int:
    return _SEVERITY_RANK.get(sev or "", 0)


def _top_vehicle(conn) -> dict | None:
    """The vehicle entity (ObjectClass in {car,truck,van,motorcycle,bicycle}) with the most
    `visit_count` across the whole index, tie-broken by `entity_id` for determinism. `None` if no
    vehicle entity exists. `visit_count` is `Entity`'s own cumulative lifetime counter
    (shared/models.py), so this is correctly a day-wide (not per-hour) fact -- see module
    docstring on why this one clause is not itself decomposed by hour."""
    vehicles = [e for e in list_entities(conn) if e.get("cls") in _VEHICLE_CLASSES]
    if not vehicles:
        return None
    return max(vehicles, key=lambda e: (e.get("visit_count") or 0, e.get("entity_id") or ""))


def _alert_phrase(alert: dict) -> str | None:
    """Turn one real `Alert.message` (SCHEMA.md's exact
    "{Subject} {verb phrase} at {zone}, {HH:MM}." format) into a lower-cased clause fragment,
    e.g. "Person loitering at main gate, 00:01." -> "a person loitering at main gate, 00:01".
    Reusing the alert's own already-rendered message verbatim (just re-cased, period stripped)
    means this clause can never drift from or invent beyond what the rules engine actually wrote."""
    msg = (alert.get("message") or "").strip()
    if not msg:
        return None
    msg = msg.rstrip(". ")
    if not msg:
        return None
    lowered = msg[0].lower() + msg[1:]
    article = "an" if lowered[:1] in _AN_WORDS_FIRST_LETTERS else "a"
    return article + " " + lowered


def _top_alert_phrases(alerts: list[dict], limit: int = 2) -> list[str]:
    """Up to `limit` alert phrases, highest severity first; ties within a severity are broken
    next by `_narrative_priority()` (FIX-5: a restricted-zone intrusion or a fire should lead a
    headline sentence ahead of an equally-severe telemetry/maintenance condition like low
    battery), and only ties within THAT are broken by earliest `ts`."""
    ranked = sorted(
        alerts,
        key=lambda a: (
            -_severity_rank(a.get("severity")),
            _narrative_priority(a.get("rule_id")),
            a.get("ts") or "",
        ),
    )
    phrases: list[str] = []
    for a in ranked:
        phrase = _alert_phrase(a)
        if phrase:
            phrases.append(phrase)
        if len(phrases) >= limit:
            break
    return phrases


def is_one_sentence(text: str) -> bool:
    """The exact one-sentence check this module's own text is designed to always pass, and what
    `tests/test_agent_summary.py` asserts against the real generated summary.

    This module never emits a literal '.', '!' or '?' character anywhere except as the single
    sentence-terminator at the very end (display times use "HH:MM" -- a colon, not a period;
    zone/vehicle display names in `shared/site.yaml` contain no punctuation). So the check is:
    count every occurrence of those three characters in the whole string, and require there be
    at most one, and if there is one, that it is the last non-whitespace character.
    """
    terminators = sum(text.count(c) for c in ".!?")
    if terminators == 0:
        return True
    if terminators > 1:
        return False
    return text.rstrip()[-1:] in ".!?"


def _extract_number_tokens(text: str) -> set[str]:
    """Every "number" in `text`, as the grounding check below and
    `tests/test_agent_summary.py` both define it: an `HH:MM` pair counts as ONE atomic token (so
    a rephrase cannot silently change "00:01" to "00:02" and still pass just because "00" and "01"
    individually still appear elsewhere), and every remaining standalone run of digits (visit /
    alert / critical counts) counts as its own token.
    """
    times = set(_TIME_TOKEN_RE.findall(text))
    stripped = _TIME_TOKEN_RE.sub(" ", text)
    ints = set(_INT_TOKEN_RE.findall(stripped))
    return times | ints


def _compose_sentence(
    *, vehicle: dict | None, alert_phrases: list[str], total_alerts: int, critical_count: int
) -> str:
    """Build the one-sentence day summary from already-gathered real facts. Mirrors
    phases/PHASE_4_AGENT.md's own example: "Over the day the drone logged 2 visits by a blue Ford
    F150, a midnight loiterer at the main gate and a 02:10 warehouse intrusion, raising 5 alerts
    (2 critical)." -- degrading gracefully (never fabricating a clause) when there is no vehicle
    and/or no alerts to report.
    """
    if vehicle:
        clause = f"the drone logged {vehicle['visit_count']} visits by {vehicle['display_name']}"
    else:
        clause = "the drone logged activity across the site"

    if alert_phrases:
        clause += ", " + " and ".join(alert_phrases)

    if total_alerts:
        clause += f", raising {total_alerts} alerts ({critical_count} critical)"

    return "Over the day " + clause + "."


# ===========================================================================
# hourly summaries (the hierarchy's base layer)
# ===========================================================================
def _bucket_key(ts: str) -> str:
    """"2026-12-28T07:30:00+05:30" -> "2026-12-28T07" -- a plain string prefix, not a parsed
    datetime, since every ts in the index already shares the same ISO-8601-with-offset shape
    (SCHEMA.md "Conventions"): this is a cheap, exact hour-truncation with zero parsing cost."""
    return ts[:13]


def _hour_bounds(bucket_key: str, sample_ts: str) -> tuple[str, str]:
    """ISO-8601 (start, end) for the hour `bucket_key` identifies, using `sample_ts`'s own
    UTC offset suffix (every ts in one run shares the same site-timezone offset)."""
    offset = sample_ts[19:] or "+00:00"
    start_dt = datetime.fromisoformat(f"{bucket_key}:00:00{offset}")
    end_dt = start_dt + timedelta(hours=1)
    return start_dt.isoformat(), end_dt.isoformat()


def _compose_hour_sentence(start_iso: str, end_iso: str, frame_count: int, alert_count: int, critical_count: int) -> str:
    start_hhmm = start_iso[11:16]
    end_hhmm = end_iso[11:16]
    if alert_count:
        return (
            f"Between {start_hhmm} and {end_hhmm} the drone logged {frame_count} frames, "
            f"raising {alert_count} alerts ({critical_count} critical)."
        )
    return f"Between {start_hhmm} and {end_hhmm} the drone logged {frame_count} frames."


def generate_hour_summaries(conn) -> list[dict]:
    """Bucket every frame/alert currently in `conn` into hour-wide groups (one full-range
    `search_frames()`/`list_alerts()` call each -- see module docstring), write one
    `scope="hour"` row per hour that has real activity (>= 1 frame or >= 1 alert) to the
    `summaries` table via `data.index.write_summary()`, and return the list of per-hour fact
    dicts just produced (chronological order), each shaped:

        {"start": iso, "end": iso, "frame_count": int, "alerts": list[dict],
         "alert_count": int, "critical_count": int, "text": str, "source": "deterministic"}

    `one_sentence_summary()` composes the day-level summary from exactly this return value
    (never by re-querying) -- see module docstring. Hours with zero activity are skipped
    entirely (never written), matching the brief's "for every hour that actually has activity".

    Never raises: a failure persisting one hour's row is logged and that hour is simply left out
    of the persisted table (but still returned, so the caller's in-memory composition is
    unaffected by a transient write failure).
    """
    frames = search_frames(conn)
    alerts = list_alerts(conn)
    if not frames and not alerts:
        return []

    buckets: dict[str, dict] = {}
    for f in frames:
        ts = f.get("ts")
        if not ts:
            continue
        b = buckets.setdefault(_bucket_key(ts), {"frame_count": 0, "alerts": [], "sample_ts": ts})
        b["frame_count"] += 1
    for a in alerts:
        ts = a.get("ts")
        if not ts:
            continue
        b = buckets.setdefault(_bucket_key(ts), {"frame_count": 0, "alerts": [], "sample_ts": ts})
        b["alerts"].append(a)

    records: list[dict] = []
    for key in sorted(buckets):
        b = buckets[key]
        start_iso, end_iso = _hour_bounds(key, b["sample_ts"])
        critical_count = sum(1 for a in b["alerts"] if a.get("severity") == "critical")
        text = _compose_hour_sentence(start_iso, end_iso, b["frame_count"], len(b["alerts"]), critical_count)
        record = {
            "start": start_iso,
            "end": end_iso,
            "frame_count": b["frame_count"],
            "alerts": b["alerts"],
            "alert_count": len(b["alerts"]),
            "critical_count": critical_count,
            "text": text,
            "source": "deterministic",
        }
        try:
            write_summary(conn, scope="hour", start_ts=start_iso, end_ts=end_iso, text=text, source="deterministic")
        except Exception:
            logger.exception("generate_hour_summaries: failed to persist hour %s", key)
        records.append(record)

    return records


# ===========================================================================
# day-level (one-sentence) summary -- composed from the hours above
# ===========================================================================
def _maybe_rephrase(deterministic_text: str):
    """Live-mode-only optional rephrase through `agent/llm.py::complete()`. Returns
    `(text, source)`.

    Grounding guard (CLAUDE.md: LLM output may explain/summarise but must never change the real
    numbers): every number token (see `_extract_number_tokens()` -- an `HH:MM` pair counts as one
    atomic token, every other standalone digit run its own) present in `deterministic_text` MUST
    still be present, verbatim, in the LLM's rephrased text, AND the rephrased text must still
    pass `is_one_sentence()`. If either check fails, or `complete()` fell back (offline/stub mode,
    or every live provider failed), the deterministic text is returned unchanged with
    `source="deterministic"` -- never silently swap in text with a changed/dropped number or an
    extra sentence.

    Not exercised in offline overnight mode (DOCKMIND_LLM_MODE=offline always takes the
    `complete()` fallback branch and this function returns the deterministic text straight back),
    but the plumbing is exercised in tests via a mocked `complete_fn`.
    """
    from agent.llm import complete

    result = complete(
        f"Rephrase this one-sentence drone security summary for a human reader, keeping it to "
        f"exactly one sentence and keeping every number and fact exactly as given: "
        f"{deterministic_text!r}. Do not add, remove, or change any number.",
        system="You rephrase drone-security summaries in one sentence. Never invent, drop, or "
        "change a number or fact.",
        purpose="summary_rephrase",
        fallback_fn=lambda: deterministic_text,
    )

    if result.source == "fallback":
        return deterministic_text, "deterministic"

    if not is_one_sentence(result.text):
        logger.warning("one_sentence_summary: rejecting LLM rephrase -- not one sentence: %r", result.text)
        return deterministic_text, "deterministic"

    original_numbers = _extract_number_tokens(deterministic_text)
    rephrased_numbers = _extract_number_tokens(result.text)
    if not original_numbers.issubset(rephrased_numbers):
        logger.warning(
            "one_sentence_summary: rejecting LLM rephrase -- number mismatch (original=%r rephrased=%r)",
            original_numbers,
            rephrased_numbers,
        )
        return deterministic_text, "deterministic"

    return result.text, result.source


def one_sentence_summary(conn, start: str | None = None, end: str | None = None, *, use_llm: bool = False) -> dict:
    """Return `{"text": str, "source": str}`: a single, one-sentence, fully-grounded summary.

    When `start`/`end` are both omitted (the default, and what the day1 overnight demo uses),
    the numbers are COMPOSED from `generate_hour_summaries()`'s per-hour output (sum of
    `frame_count`/`alert_count`/`critical_count`, reusing the already-fetched `alerts` lists for
    the top-alert clause) rather than issuing a second full-range query -- see module docstring.
    This also has the side effect of (re)persisting every hour's `scope="hour"` summary row.

    When `start`/`end` are given (a scoped request, e.g. from `agent.tools.get_summary()`), the
    hour-hierarchy is skipped and the numbers come directly from one
    `list_alerts(conn, start=start, end=end)` call instead -- a sub-day window is cheap to query
    directly and doesn't benefit from the hourly pre-aggregation.

    `use_llm=True` additionally asks `agent/llm.py::complete()` to rephrase the text (see
    `_maybe_rephrase()`'s grounding guard); defaults to `False` so the overnight
    `DOCKMIND_LLM_MODE=offline` default never even imports `agent/llm.py` for this call.

    The composed text is also persisted to the `summaries` table (`scope="day"`). Never raises:
    a persistence failure is logged, the computed `{"text", "source"}` is still returned.
    """
    if start is None and end is None:
        hours = generate_hour_summaries(conn)
        all_alerts = [a for h in hours for a in h["alerts"]]
        total_alerts = sum(h["alert_count"] for h in hours)
        critical_count = sum(h["critical_count"] for h in hours)
    else:
        all_alerts = list_alerts(conn, start=start, end=end)
        total_alerts = len(all_alerts)
        critical_count = sum(1 for a in all_alerts if a.get("severity") == "critical")

    vehicle = _top_vehicle(conn)
    alert_phrases = _top_alert_phrases(all_alerts)
    text = _compose_sentence(
        vehicle=vehicle, alert_phrases=alert_phrases, total_alerts=total_alerts, critical_count=critical_count
    )
    source = "deterministic"

    if use_llm:
        text, source = _maybe_rephrase(text)

    try:
        write_summary(conn, scope="day", start_ts=start, end_ts=end, text=text, source=source)
    except Exception:
        logger.exception("one_sentence_summary: failed to persist day summary")

    return {"text": text, "source": source}
