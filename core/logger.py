"""core/logger.py — activity logger (phases/PHASE_3_CORE.md P3-4).

Turns the `(Entity, list[Event])` returned by `core.memory.EntityStore.observe()`
into a single `LogLine` (shared/models.py) exactly when the observation lands
on a "new sighting" boundary — a brand-new entity, or a new *visit* of an
already-known entity — and `None` on every other, routine sighting of an
ongoing visit. This keeps the activity log readable (one line per arrival,
not one per frame) while still surfacing every re-visit.

Design (documented per the P3-4 brief, "your call"):

* Signal used: `Entity.visit_count`, compared against the value this logger
  last recorded for that `entity_id` (tracked in `EntryLogger._last_visit_count`,
  one instance per run — see Usage below). A log line fires when:
    - the `entity_id` has never been seen by this logger before (covers both
      a genuinely new `Entity` from `EntityStore._create_entity()`, and the
      first observation an `EntryLogger` happens to see of a pre-existing
      entity_id e.g. after a restart), OR
    - `entity.visit_count` differs from the last recorded value for that
      `entity_id` (a new visit, per `EntityStore.observe()`'s
      `VISIT_GAP_MIN` gap rule).
  Why not just "any `EventType.enter` in `events`"? `core/memory.py`
  also emits `enter` (preceded by `exit`) whenever an entity merely leaves
  and later re-enters a zone within the *same* visit (gap > `ZONE_EXIT_GAP_S`
  == 15 min but <= `VISIT_GAP_MIN` == 30 min — see
  `tests/test_core_memory.py::test_zone_exit_after_long_absence_same_zone`).
  Keying off `enter` events directly would therefore double-log a single
  visit's routine zone-to-zone movement; keying off `visit_count` does not,
  because `visit_count` only increments on the actual >30 min gap.
* Zone for the message: the zone of *this* observation. Read from the
  triggering `enter` event in `events` when present (the exact zone this
  sighting just entered); falls back to `entity.zones[-1]` if, for some
  reason, no `enter` event is present on a boundary call (defensive only —
  in the current `EntityStore` every new-entity/new-visit boundary always
  produces an `enter` event when the detection carries a `zone_id`). If
  there is no zone at all (detection had no `zone_id`), no `LogLine` is
  produced — the exact message format requires one.
* Time: `HH:MM` is taken from `entity.last_seen`, which `EntityStore.observe()`
  sets to this observation's own `ts` (simulation time) before returning —
  never wall-clock.

Usage (by the P3-5 pipeline builder), one `EntryLogger` per simulation run:

    logger = EntryLogger()
    for frame in frames:
        for detection in detections:
            entity, events = store.observe(detection, frame.ts, frame.frame_id)
            line = logger.log_for_observation(entity, events, frame.frame_id)
            if line is not None:
                data.index.write_log(line)   # or stream as an SSE "log" event
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import yaml

from shared.models import Entity, Event, EventType, LogLine

_SITE_YAML_DEFAULT = Path(__file__).resolve().parents[1] / "shared" / "site.yaml"


def _load_zone_display_names(path: str | Path | None = None) -> dict[str, str]:
    """Load `{zone_id: display_name}` from `shared/site.yaml`. Defensive:
    any read/parse failure yields an empty map (callers fall back to the raw
    `zone_id`) rather than raising, so a broken config never crashes a run."""
    try:
        p = Path(path) if path else _SITE_YAML_DEFAULT
        with open(p, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        return {
            z["zone_id"]: z.get("display_name", z["zone_id"])
            for z in raw.get("zones", []) or []
            if z.get("zone_id")
        }
    except Exception:
        return {}


def format_log_message(display_name: str, zone_display: str, ts: datetime) -> str:
    """Render the exact SCHEMA.md log format:
    `"{Display name} spotted at {zone display name}, {HH:MM}."`
    e.g. `"Blue Ford F150 spotted at garage, 12:00."`. `ts` is formatted as
    24h `HH:MM` using its own stored hour/minute (simulation time, never
    converted or treated as wall-clock)."""
    return f"{display_name} spotted at {zone_display}, {ts:%H:%M}."


class EntryLogger:
    """Stateful, per-run helper that decides, for each `EntityStore.observe()`
    result, whether a `LogLine` should be emitted — see module docstring for
    the full design rationale. Not persisted itself; `core/pipeline.py`
    (P3-5) is expected to write the returned `LogLine`s into `data/index.py`
    (or stream them) per frame.
    """

    def __init__(self, site_yaml_path: str | Path | None = None):
        self._zone_names = _load_zone_display_names(site_yaml_path)
        self._last_visit_count: dict[str, int] = {}

    def log_for_observation(self, entity: Entity, events: list[Event], frame_id: str) -> LogLine | None:
        """Return a `LogLine` for this observation if it is a new-entity or
        new-visit boundary (first time this `entity.entity_id` is seen by
        this logger, or its `visit_count` changed since last recorded for
        it); otherwise return `None` (routine sighting of an ongoing visit —
        no duplicate log line). See module docstring for the zone/time
        sourcing rules. Never raises on a malformed `entity`/`events` pair:
        worst case it returns `None` rather than crash a frame's processing.
        """
        try:
            entity_id = entity.entity_id
            visit_count = entity.visit_count
        except Exception:
            return None

        prior = self._last_visit_count.get(entity_id)
        self._last_visit_count[entity_id] = visit_count
        if prior is not None and prior == visit_count:
            return None  # same ongoing visit -> no duplicate log line

        zone_id = self._zone_from_events(events)
        if zone_id is None:
            zone_id = entity.zones[-1] if entity.zones else None
        if zone_id is None:
            return None  # exact format needs a zone; nothing sensible to log

        zone_display = self._zone_names.get(zone_id, zone_id)
        message = format_log_message(entity.display_name, zone_display, entity.last_seen)
        return LogLine(ts=entity.last_seen, frame_id=frame_id, entity_id=entity_id, message=message)

    @staticmethod
    def _zone_from_events(events: list[Event]) -> str | None:
        """The zone_id of this observation's `enter` event, if any."""
        for ev in events or []:
            if ev.type == EventType.enter:
                return ev.zone_id
        return None
