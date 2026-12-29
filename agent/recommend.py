"""agent/recommend.py — P4-5: enrich an already-fired rule's recommendation with context.

CLAUDE.md / ARCHITECTURE.md: "Rules own alerts." `core/rules_engine.py` is the one and only
place in this codebase that creates (or escalates/dedups) an `Alert`. This module never does
that — it only takes an `Alert` the rules engine has already produced (and its own
`alert.recommendation` template string, already rendered with `{zone}`/`{time}`/`{battery_pct}`
by `core/rules_engine.py::_render`) and returns a NEW, richer recommendation string that starts
from that template and appends concrete, context-grounded detail: visit count, dwell time,
time-of-night, battery, as the phase file's own example shows ("3rd visit today by this unknown
vehicle - add to watchlist and dispatch drone to loading dock at 40 m.").

Design choice: fully deterministic / offline by default
---------------------------------------------------------
`enrich()` never calls `agent/llm.py`. This is a deliberate choice, not an oversight:

* The phase file's acceptance criteria ("loitering -> dwell/time-of-night", "repeat vehicle ->
  visit count", "restricted zone -> reflects restricted-zone nature", "low battery -> battery
  context", "never empty") are all template-shaped facts pulled straight out of `context`/
  `alert` — there is nothing here an LLM call would add that simple string formatting can't do
  more cheaply, more testably and with zero risk of inventing a fact not present in the inputs.
* `DOCKMIND_LLM_MODE=offline` is the default overnight (CLAUDE.md), and every feature must have
  a fully-correct offline fallback (phases/PHASE_4_AGENT.md). Making the *only* code path
  deterministic means that fallback IS the implementation — nothing to keep in sync, nothing
  that can silently diverge between "live" and "offline" behaviour for a feature this simple.
* ARCHITECTURE.md allows live mode to "only rephrase/annotate" an already-correct recommendation.
  A rephrase-only pass is intentionally left as a documented extension point (see
  `enrich_live_annotation()` below) rather than wired into the default `enrich()` path, so the
  required acceptance criteria never depend on an LLM call succeeding.

Grounding: `enrich()` only ever reads fields already present on `alert` (itself only ever built
by `core/rules_engine.py` from structured `Detection`/`Entity`/`TelemetryPoint` fields, never raw
frame text) and whatever the caller supplies in `context`. It never invents a fact that isn't in
one of those two inputs, and never creates, mutates in place, or deletes the `Alert` passed in —
callers should assign `alert.recommendation = enrich(alert, context)` themselves if they want the
enriched text persisted.
"""
from __future__ import annotations

from shared.models import Alert, Severity

# Rule IDs from core/rules/*.yaml that this module knows how to add context for. Any other
# rule_id still gets a sensible, non-empty enrichment (occurrence/severity line) — see
# `_generic_context_note()` — so `enrich()` never special-cases rules it doesn't recognise into
# an empty/no-op result.
_LOITERING_RULES = {"loitering_night"}
_REPEAT_VEHICLE_RULES = {"repeat_vehicle", "unknown_vehicle_night"}
_RESTRICTED_ZONE_RULES = {"restricted_zone_intrusion", "perimeter_climbing"}
_BATTERY_RULES = {"low_battery_away_from_dock"}

_NIGHT_START_HOUR = 22  # >= 22:00
_NIGHT_END_HOUR = 5  # < 05:00 (matches core/rules_engine.py's night rules' 22:00-05:00 windows)


def _is_nighttime(hour: int) -> bool:
    """True for the same "night" window the security rules use: 22:00-05:00 inclusive-ish."""
    return hour >= _NIGHT_START_HOUR or hour < _NIGHT_END_HOUR


def _ordinal(n: int) -> str:
    """1 -> '1st', 2 -> '2nd', 3 -> '3rd', 4 -> '4th', 11/12/13 -> '11th'/'12th'/'13th'."""
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _time_of_night_phrase(ts_hour: int | None) -> str | None:
    if ts_hour is None:
        return None
    if _is_nighttime(ts_hour):
        return "overnight"
    return "during the day"


def _dwell_phrase(context: dict) -> str | None:
    dwell_s = context.get("total_dwell_s")
    if dwell_s is None:
        return None
    try:
        dwell_s = float(dwell_s)
    except (TypeError, ValueError):
        return None
    minutes = int(dwell_s // 60)
    seconds = int(dwell_s % 60)
    if minutes > 0:
        return f"dwelling {minutes}m{seconds:02d}s so far"
    return f"dwelling {seconds}s so far"


def _visit_count_phrase(context: dict) -> str | None:
    visit_count = context.get("visit_count")
    if visit_count is None:
        return None
    try:
        visit_count = int(visit_count)
    except (TypeError, ValueError):
        return None
    if visit_count <= 1:
        return None
    return f"{_ordinal(visit_count)} visit today by this entity"


def _battery_phrase(context: dict, alert: Alert) -> str | None:
    battery_pct = context.get("battery_pct")
    if battery_pct is None:
        return None
    try:
        battery_pct = float(battery_pct)
    except (TypeError, ValueError):
        return None
    urgency = "critically low" if battery_pct < 20 else "low"
    return f"battery at {int(round(battery_pct))}% ({urgency}) while away from dock"


def _restricted_zone_phrase(alert: Alert) -> str | None:
    if alert.rule_id not in _RESTRICTED_ZONE_RULES:
        return None
    if alert.rule_id == "perimeter_climbing":
        return "perimeter breach in a restricted area"
    return "unauthorised presence in a restricted zone"


def _generic_context_note(alert: Alert, context: dict) -> str:
    """Fallback context note used for any rule_id this module doesn't special-case above, and
    appended (not substituted) whenever none of the specific phrases apply, so the result is
    never just the bare template with nothing added. Always non-empty."""
    bits = [f"occurrence {alert.occurrences}", f"severity {alert.severity.value}"]
    if alert.zone_id:
        bits.append(f"zone {alert.zone_id}")
    return "; ".join(bits)


def enrich(alert: Alert, context: dict | None = None) -> str:
    """Return an enriched recommendation string for `alert`, starting from its own
    `alert.recommendation` (the rule's already-rendered template from `core/rules_engine.py`)
    and appending concrete context drawn only from `context` and `alert` itself.

    Parameters
    ----------
    alert:
        An `Alert` already created by `core/rules_engine.py`. Read-only here; never mutated.
    context:
        Optional dict of facts about the triggering entity/observation, all optional:
        * ``visit_count`` (int) — `Entity.visit_count`; a repeat-vehicle note is added when > 1.
        * ``total_dwell_s`` (float) — `Entity.total_dwell_s`; a dwell-time note is added when set.
        * ``ts_hour`` (int, 0-23) — hour-of-day of the triggering observation; adds a
          time-of-night phrase. Defaults to `alert.ts.hour` when omitted.
        * ``battery_pct`` (float) — drone battery percent; adds a battery note when set.
        Any key not recognised is ignored (forward-compatible); no key is required.

    Returns
    -------
    str
        Never empty. Always starts with `alert.recommendation` (verbatim, trimmed), followed by
        " — " and one or more semicolon-joined context clauses. Falls back to
        `_generic_context_note()` if no specific clause applies, so the output always adds
        *something* beyond the bare template.
    """
    context = context or {}
    base = (alert.recommendation or "").strip()

    ts_hour = context.get("ts_hour")
    if ts_hour is None:
        ts_hour = alert.ts.hour

    clauses: list[str] = []

    visit_phrase = _visit_count_phrase(context)
    if visit_phrase:
        clauses.append(visit_phrase)

    dwell_phrase = _dwell_phrase(context)
    if dwell_phrase:
        clauses.append(dwell_phrase)

    restricted_phrase = _restricted_zone_phrase(alert)
    if restricted_phrase:
        clauses.append(restricted_phrase)

    battery_phrase = _battery_phrase(context, alert)
    if battery_phrase:
        clauses.append(battery_phrase)

    # Time-of-night context: add it whenever the rule cares about dwell/loitering, or whenever no
    # other clause has fired yet, so a bare alert still gets *some* grounded context.
    if alert.rule_id in _LOITERING_RULES or not clauses:
        tod_phrase = _time_of_night_phrase(ts_hour)
        if tod_phrase:
            clauses.append(f"observed {tod_phrase}")

    if alert.severity in (Severity.critical, Severity.high) and alert.occurrences > 1:
        clauses.append(f"escalated after {alert.occurrences} occurrences")

    if not clauses:
        clauses.append(_generic_context_note(alert, context))

    if not base:
        # Defensive only: rules_engine.py always sets a non-empty recommendation. If it were
        # ever blank, still never return an empty string ourselves.
        return "; ".join(clauses).capitalize() + "."

    return f"{base} — " + "; ".join(clauses) + "."


def enrich_live_annotation(alert: Alert, context: dict | None, *, complete_fn=None) -> str:
    """Optional live-mode path: rephrase/annotate the deterministic `enrich()` output through
    `agent/llm.py`'s `complete()` (ARCHITECTURE.md: "The LLM (live) may only rephrase/annotate").
    Never called by `enrich()` itself and not exercised by the offline acceptance criteria —
    provided only so a caller in `live` mode has a documented, optional way to ask for a
    rephrase. `complete_fn` defaults to `agent.llm.complete` (injected as a parameter so tests
    never need to import/mock `agent/llm.py` to exercise the default deterministic path above).

    Always falls back to the deterministic `enrich()` result if `complete_fn` is unavailable,
    raises, or (per CLAUDE.md) if DOCKMIND_LLM_MODE is offline — `agent/llm.py::complete()`
    itself already guarantees that via its own fallback_fn contract, so this function simply
    passes `enrich(alert, context)` as that fallback and trusts complete()'s source field.
    """
    deterministic = enrich(alert, context)
    if complete_fn is None:
        from agent.llm import complete as complete_fn  # local import: keep agent/llm.py optional

    result = complete_fn(
        f"Rephrase this security recommendation for a human guard, keeping every fact: "
        f"{deterministic!r}. Do not add new facts or frame IDs.",
        system="You annotate/rephrase drone-security recommendations. Never invent facts.",
        purpose="recommend_annotate",
        fallback_fn=lambda: deterministic,
    )
    return result.text
