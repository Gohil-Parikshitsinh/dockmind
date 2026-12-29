"""agent/baseline.py — P4-8: pattern-of-life baseline anomaly annotation (Could/innovation).

SPEC.md §4 row 7: "01:30 Unknown vehicle at loading dock, no lights" -> "MEDIUM alert +
pattern-of-life note". This module produces exactly that note, as a value the caller
*attaches* to an already-fired `Alert` -- it never creates, mutates or deletes one.

CLAUDE.md / ARCHITECTURE.md: "Rules own alerts." `core/rules_engine.py` is the one and
only place in this codebase that creates an `Alert`. Consistent with `agent/recommend.py`'s
own design note, this module is a pure, read-only annotator: `anomaly_notes(alert, baseline)`
takes an already-created `Alert` (read-only) and a `Baseline` and returns `str | None`. There
is no write path from this module into `core/` or `data/` at all -- it imports only
`shared.models.Alert` (types) and the Python standard library.

Why this is a *separate* piece of data, never a new `Alert` field
-------------------------------------------------------------------
`shared/models.py` is frozen (CLAUDE.md) and `Alert` has no "annotation"/"note" field, and
this task is explicitly not allowed to add one. So the note returned by `anomaly_notes()` is
meant to be merged in by whatever renders alerts (dashboard/report), e.g.
`{alert.alert_id: anomaly_notes(alert, baseline)}`, external to the stored `Alert` row.

Why a lightweight in-memory synthesis instead of reusing `data/generator.py`
-----------------------------------------------------------------------------
`data/generator.py::load_scenario()` parses a scenario YAML file under `data/scenarios/`
into full `RawFrame`/`TelemetryPoint`/`GroundTruth` objects. Reusing it faithfully for "7
prior normal days" would mean either (a) writing 7 new scenario YAML files -- but
`data/scenarios/` is outside this task's owned paths (`agent/baseline.py`,
`tests/test_agent_baseline.py` only), or (b) monkey-patching/duplicating its YAML-parsing
machinery from outside `data/`, which is more coupling and more code for no benefit: the
acceptance criteria only need a correct zone-hour *activity count*, not full Frame/Detection
objects, parsing, fusion or entity re-identification.

So this module synthesizes a simple in-memory stream of `(zone_id, hour)` tuples directly,
seeded and fully deterministic (`random.Random(SEED)`, `SEED` fixed below -- same run always
produces the same baseline), modelling exactly the kind of "routine traffic" `day1.yaml`
itself encodes for daytime hours: patrol sweeps, known-delivery-van passes, guard rounds,
stray animals -- all through the zones in `shared/site.yaml`, during a fixed "daytime"
window (07:00-20:59, matching `day1.yaml`'s own first guard patrol at 07:30 and the last
clearly-daytime routine sighting before night-only content begins at 19:40+). Night hours
(21:00-06:59) get **zero** scheduled routine activity in this profile -- by construction,
not by chance -- which is exactly what makes the 01:30 loading_dock case correctly resolve
to "near-zero baseline activity" below, and the 09:15 daytime case correctly resolve to
"routine" (loading_dock has scheduled daytime activity in the profile, see `_ZONE_PROFILE`).
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from shared.models import Alert

# Fixed, documented seed -- every call with the default seed produces an identical baseline,
# run to run (CLAUDE.md "deterministic fallback", phase brief "seeded (deterministic)").
# Deliberately a different constant from data/generator.py's SEED (20261228): this module's
# synthesis is unrelated to that module's scenario-YAML parsing and jitter, so there is no
# reason to couple the two seeds together.
SEED = 70108

BASELINE_DAYS = 7  # "7 prior normal days" per phases/PHASE_4_AGENT.md P4-8.

# Daytime routine-activity window, matching day1.yaml's own routine (non-alerting) frames:
# the first guard patrol is 07:30, and clearly-routine daytime sightings continue up to the
# 19:40 battery-alert frame. Hours in [DAY_START_HOUR, DAY_END_HOUR) get routine activity;
# every other hour (21:00-06:59) gets none, by construction, in this synthetic profile.
DAY_START_HOUR = 7
DAY_END_HOUR = 21

# Zones from shared/site.yaml (duplicated here, not parsed from that file, to keep this
# module's only runtime dependency `shared.models` -- see module docstring). Every zone gets
# routine daytime patrol-sweep traffic; `loading_dock` additionally gets the known-delivery-
# van visits day1.yaml shows repeatedly during the day (e.g. the 09:15 case this task's
# acceptance criteria checks).
_ZONES = (
    "main_gate",
    "garage",
    "parking",
    "loading_dock",
    "perimeter_east",
    "warehouse",
    "storage",
    "dock",
)

# Zones with extra, higher-traffic daytime activity beyond the baseline patrol sweep every
# zone gets (e.g. loading_dock's known delivery van, multiple passes per day in day1.yaml).
_EXTRA_TRAFFIC_ZONES = ("loading_dock",)


@dataclass
class Baseline:
    """A 7-day (by default) pattern-of-life baseline: activity counts per `(zone_id, hour)`.

    Attributes
    ----------
    counts:
        `{(zone_id, hour): total_sightings_across_all_days}`. A bucket absent from this dict
        is equivalent to a count of 0 (no routine activity ever observed in that zone-hour).
    num_days:
        How many synthetic "normal" days this baseline was built from (used only to phrase
        `anomaly_notes()`'s output, e.g. "...in 7 days.").
    """

    counts: dict[tuple[str, int], int] = field(default_factory=dict)
    num_days: int = BASELINE_DAYS


def generate_normal_days(num_days: int = BASELINE_DAYS, seed: int = SEED) -> list[tuple[str, int]]:
    """Synthesize `num_days` of routine-traffic-only activity as a flat list of
    `(zone_id, hour)` tuples -- one entry per routine sighting (guard patrol, known delivery
    van pass, routine camera sweep, stray animal, etc.), seeded and deterministic.

    Every zone in `_ZONES` gets 1-3 routine sightings (`1 + rng.randrange(3)`, seeded) in each
    hour of the daytime window `[DAY_START_HOUR, DAY_END_HOUR)`, for every one of `num_days`
    days; zones in `_EXTRA_TRAFFIC_ZONES` (`loading_dock`) get 1-2 additional sightings per
    daytime hour on top of that (modelling the known delivery van's repeated daytime passes).
    No zone gets any activity outside the daytime window -- this is what "routine-traffic-
    only (no alert-triggering noise/emergencies ... nothing at 01:30 unmarked/no-lights)"
    means in practice: night hours are simply never populated.

    Deterministic: calling this twice with the same `(num_days, seed)` always returns the
    exact same list, in the same order (the one source of "randomness", `random.Random(seed)`,
    is freshly seeded on every call -- no module-level shared RNG state).
    """
    rng = random.Random(seed)
    activity: list[tuple[str, int]] = []
    for _day in range(num_days):
        for zone_id in _ZONES:
            for hour in range(DAY_START_HOUR, DAY_END_HOUR):
                sightings = 1 + rng.randrange(3)  # 1-3 routine sightings this zone-hour-day
                for _ in range(sightings):
                    activity.append((zone_id, hour))
                if zone_id in _EXTRA_TRAFFIC_ZONES:
                    extra = 1 + rng.randrange(2)  # 1-2 extra (e.g. known delivery van)
                    for _ in range(extra):
                        activity.append((zone_id, hour))
    return activity


def build_baseline(num_days: int = BASELINE_DAYS, seed: int = SEED) -> Baseline:
    """Build a `Baseline` by counting `generate_normal_days(num_days, seed)` into
    `(zone_id, hour) -> count` buckets. Deterministic for the same `(num_days, seed)`
    (see `generate_normal_days()`). No DB/file I/O: the whole thing is cheap enough
    (`len(_ZONES) * 14 daytime hours * num_days` synthetic sightings) to rebuild on every
    call; callers that want to avoid recomputation may simply hold onto the returned
    `Baseline` themselves (it is a plain, picklable dataclass) -- this module does not persist
    it to a file itself, since the phase brief says in-memory is fine and nothing else in this
    codebase needs the baseline to survive a process restart.
    """
    counts: dict[tuple[str, int], int] = {}
    for zone_id, hour in generate_normal_days(num_days, seed):
        key = (zone_id, hour)
        counts[key] = counts.get(key, 0) + 1
    return Baseline(counts=counts, num_days=num_days)


# Rule ids whose alerts concern a vehicle vs. a person -- used only to phrase the anomaly
# note's subject word ("vehicle"/"person") naturally; any rule_id not listed here (or an
# alert fired with no rule_id match) falls back to the generic word "activity" so the
# function is never wrong, only less specific.
_VEHICLE_RULES = {"unknown_vehicle_night", "repeat_vehicle"}
_PERSON_RULES = {"loitering_night", "restricted_zone_intrusion", "perimeter_climbing"}


def _subject_word(alert: Alert) -> str:
    if alert.rule_id in _VEHICLE_RULES:
        return "vehicle"
    if alert.rule_id in _PERSON_RULES:
        return "person"
    return "activity"


def anomaly_notes(
    alert: Alert,
    baseline: Baseline,
    *,
    window_hours: int = 3,
    near_zero_threshold: int = 1,
) -> str | None:
    """Return a pattern-of-life annotation string for `alert`, or `None` if its
    `(zone_id, hour)` bucket is routine (not anomalous) per `baseline`.

    This function is purely a read-only lookup: it never creates, mutates or deletes `alert`
    or any `Alert` row, and has no write path into `core/`/`data/` at all (CLAUDE.md "Rules
    own alerts"; this is the P4-8 annotation layer, called by whatever renders alerts).

    Parameters
    ----------
    alert:
        An `Alert` already created by `core/rules_engine.py`. Read-only here.
    baseline:
        A `Baseline` from `build_baseline()` (or hand-built with the same shape, e.g. in a
        test), giving `(zone_id, hour) -> count` routine-activity counts.
    window_hours:
        Width of the human-readable time window quoted in the note (default 3, matching the
        phase brief's own example "01:00-04:00" for an 01:30 alert).
    near_zero_threshold:
        A `(zone_id, hour)` bucket with a baseline count strictly below this (default 1, i.e.
        count == 0) is treated as anomalous. `alert.zone_id` missing from `baseline.counts`
        is equivalent to a count of 0.

    Returns
    -------
    str | None
        `None` when `alert.zone_id` is `None`, or when the bucket's baseline count is
        `>= near_zero_threshold` (routine for that zone-hour -- no note). Otherwise a note of
        the form `"First {subject} at {zone} between {HH:00}-{HH:00} in {N} days."`, where
        `{subject}` is "vehicle"/"person"/"activity" depending on `alert.rule_id` (see
        `_subject_word()`), `{zone}` is `alert.zone_id` with underscores replaced by spaces,
        and the window is `[hour, hour + window_hours)` (wrapping past midnight with `% 24`).
    """
    if alert.zone_id is None:
        return None

    hour = alert.ts.hour
    count = baseline.counts.get((alert.zone_id, hour), 0)
    if count >= near_zero_threshold:
        return None

    zone_display = alert.zone_id.replace("_", " ")
    window_start = f"{hour:02d}:00"
    window_end = f"{(hour + window_hours) % 24:02d}:00"
    subject = _subject_word(alert)
    return (
        f"First {subject} at {zone_display} between {window_start}-{window_end} "
        f"in {baseline.num_days} days."
    )
