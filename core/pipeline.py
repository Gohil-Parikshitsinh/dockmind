"""core/pipeline.py — Phase 3 pipeline + persistence (P3-5).

Wires every already-built Phase 3 module into one deterministic, crash-
isolated run over one scenario: `data/generator.py` -> `data/parser.py` ->
`core/fusion.py` -> `core/memory.py` -> `core/logger.py` -> `core/rules_engine.py`
-> `data/index.py`. This is the one place in the codebase that calls all of
them together for a full simulation run.

Flow per frame (`run_scenario()`'s main loop), in this fixed order:
  1. `data.parser.parse_frame(raw_frame)` -> `list[Detection]` (0 or 1 today).
  2. `core.fusion.fuse(raw_frame, detections, telemetry)` -> fused `Frame`
     (nearest-telemetry match, zone fallback, confidence adjustment).
  3. For every detection in the fused frame (if any), `core.memory.
     EntityStore.observe()` -> `(Entity, list[Event])`, captured per
     detection for re-use in step 6 below. `observe()` back-fills
     `Detection.entity_id` **in place** on the fused frame's own `Detection`
     objects (FIX-2: this must run BEFORE step 4's `write_detections()`,
     or the persisted `detections.entity_id` column is always `NULL` even
     though the in-memory object was updated).
  4. `data.index.write_frame()` + `write_detections()` for the fused frame —
     now with every resolvable detection's `entity_id` already back-filled
     by step 3.
  5. A frame/telemetry-only `RulesEngine.evaluate()` call (`detection=None,
     entity=None`) so telemetry-gated rules (`low_battery_away_from_dock`,
     `telemetry_loss`) fire even on frames with zero detections — per
     `core.rules_engine`'s own documented calling contract ("once more per
     frame in addition to the per-detection calls").
  6. For each (detection, entity, events) captured in step 3: `write_entity()`
     + one `write_event()` per event; `core.logger.EntryLogger.
     log_for_observation()` -> optional `LogLine` written via `write_log()`;
     then a second, detection-gated `RulesEngine.evaluate()` call for rules
     keyed on `when.cls`/`activity`/dwell/count.
  7. Every `Alert` returned by either `evaluate()` call is written via
     `data.index.write_alert()` — an `INSERT OR REPLACE`, so a cooldown-
     merged/escalated alert (same `alert_id`, mutated in place by the
     engine) is just re-written, never duplicated — EXCEPT for a rule whose
     `when` is `None` (frame/telemetry-only: `low_battery_away_from_dock`,
     `telemetry_loss`). `RulesEngine._matches_when()` returns `True` for such
     a rule regardless of `detection`/`entity`, so it already fired (if it
     was going to) via step 5's frame-level call; the per-detection call in
     step 6 would re-match it under a *different*, detection-keyed
     `dedup_key` and produce an exact-duplicate alert row for the same real
     condition. `run_scenario()` computes the set of such rule ids once, up
     front, from `rules_engine.rules` (`{r.id for r in rules if r.when is
     None}` — generic, never a hardcoded rule_id), and drops any alert with
     one of those `rule_id`s out of the per-detection call's results before
     writing.

Ordering: frames are replayed in `ts` order (ties: seq), reusing
`data.simulator.merge_sorted()` — the one place replay order is decided
elsewhere in the codebase — and filtering it down to just the `"frame"`
items (telemetry is looked up directly against the full `telemetry` list,
both for fusion and for the rules engine's own nearest-match below, so the
interleaved telemetry items from `merge_sorted()` don't need separate
handling here).

Clock source (ARCHITECTURE.md §8): every `now`/`ts` passed to `EntityStore`,
`EntryLogger` and `RulesEngine` is the frame's own simulation-clock `ts` —
never wall-clock. This file contains no `datetime.now()` call.

Crash isolation (ARCHITECTURE.md §8): one frame's *entire* processing (steps
1-6 above) is wrapped in a single try/except. A failing frame is logged
(`RunResult.frames_failed`/`errors`) and the loop continues — confirmed by
this module's own tests to cover the known prompt-injection frame in
`day1.yaml` (`data/parser.py` already guarantees it parses to zero
detections, so it simply produces no log/alert and never reaches the
except branch at all) as well as a frame that genuinely raises.

Determinism: `EntityStore`, `EntryLogger` and `RulesEngine` are each
constructed fresh (no persisted/shared state) at the top of `run_scenario()`,
so running it twice against two separate fresh `db_path`s with the same
scenario YAML produces byte-identical entity/alert ids and rows — there is
no randomness and no wall-clock dependency anywhere in this module or the
modules it calls.

Streaming hook (for Phase 5's SSE layer): pass `on_event(kind, payload)`,
called once per `"frame"` (the fused `Frame`), `"log"` (a `LogLine`) and
`"alert"` (an `Alert`, new or updated) as they are produced, in the same
order they are written to the index. A callback that raises is logged and
ignored — it can never abort a run. This fires synchronously inline with
processing (no queue/thread of its own); a live SSE server is expected to
run `run_scenario()` in a background task/thread and forward each
`on_event()` call onto its own `asyncio.Queue`/subscriber list.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from core.fusion import fuse
from core.logger import EntryLogger
from core.memory import EntityStore
from core.rules_engine import RulesEngine
from data.generator import load_scenario
from data.index import (
    init_db,
    write_alert,
    write_detections,
    write_entity,
    write_event,
    write_frame,
    write_log,
    write_telemetry,
)
from data.parser import parse_frame
from data.simulator import merge_sorted
from shared.models import Alert, Frame, LogLine, RawFrame, TelemetryPoint

logger = logging.getLogger(__name__)

_SCENARIOS_DIR = Path(__file__).resolve().parents[1] / "data" / "scenarios"

EventKind = str  # "frame" | "log" | "alert"
OnEvent = Callable[[EventKind, "Frame | LogLine | Alert"], None]


@dataclass
class RunResult:
    """Summary counts + ids returned by `run_scenario()`.

    * `frames_processed` — RawFrames whose full per-frame pipeline completed
      without raising (see module docstring's crash-isolation note).
    * `frames_failed` — frames whose processing raised and was skipped; the
      run always continues (`len(errors) == frames_failed`).
    * `detections_written` — total Detection rows written across all frames.
    * `entities_created` — count of *distinct* `entity_id`s newly observed
      this run (NOT every `write_entity()` call, which also re-writes an
      existing entity on each later sighting) — see `entity_ids`.
    * `events_written` — total Event rows written (enter/seen/dwell/exit).
    * `logs_written` — total LogLine rows written.
    * `alerts_created` — count of distinct new `alert_id`s created.
    * `alerts_updated` — count of `write_alert()` calls for an `alert_id`
      already created earlier this run (cooldown merge / escalation).
    * `errors` — one `"frame <id>: <repr(exception)>"` string per
      `frames_failed` entry.
    * `entity_ids` / `alert_ids` — every distinct id created this run, in
      creation order (deterministic across repeated runs of the same
      scenario — see module docstring).
    * `scenario` / `db_path` — the scenario name and db_path this run used.
    """

    scenario: str = ""
    db_path: str = ""
    frames_processed: int = 0
    frames_failed: int = 0
    detections_written: int = 0
    entities_created: int = 0
    events_written: int = 0
    logs_written: int = 0
    alerts_created: int = 0
    alerts_updated: int = 0
    errors: list[str] = field(default_factory=list)
    entity_ids: list[str] = field(default_factory=list)
    alert_ids: list[str] = field(default_factory=list)


def _resolve_scenario_path(name: str) -> Path:
    """`"day1"` -> `data/scenarios/day1.yaml`. `name` may also be a direct
    path to a scenario YAML (if it exists as given, it is used as-is) so
    callers/tests can point at a throwaway scenario file."""
    direct = Path(name)
    if direct.suffix in (".yaml", ".yml") and direct.exists():
        return direct
    return _SCENARIOS_DIR / f"{name}.yaml"


def _nearest_telemetry(ts: datetime, telemetry: list[TelemetryPoint]) -> TelemetryPoint | None:
    """Nearest-by-`ts` telemetry point, with NO max-gap limit (unlike
    `core.fusion.fuse()`'s stricter 10 s fusion-match gap) — the rules
    engine's `telemetry_loss` rule needs the real, possibly-large gap to
    measure it. Returns `None` only when `telemetry` is empty, exactly like
    `core.rules_engine.RulesEngine.evaluate()`'s documented `telemetry=None`
    meaning "no telemetry data at all"."""
    if not telemetry:
        return None
    return min(telemetry, key=lambda tp: abs((tp.ts - ts).total_seconds()))


def _emit(on_event: OnEvent | None, kind: EventKind, payload) -> None:
    """Fire the streaming hook, if any; a callback that raises is logged and
    swallowed so it can never abort a run (same crash-isolation spirit as
    the per-frame try/except below)."""
    if on_event is None:
        return
    try:
        on_event(kind, payload)
    except Exception:
        logger.exception("run_scenario: on_event callback raised for kind=%r", kind)


def run_scenario(
    name: str = "day1",
    *,
    db_path: str | Path,
    speed: float | None = None,
    on_event: OnEvent | None = None,
) -> RunResult:
    """Run one full scenario end to end (see module docstring for the exact
    per-frame flow) and return a `RunResult` summary.

    `db_path` is keyword-only and required (the phase brief's signature
    `run_scenario(name="day1", db_path, speed=None)` is not valid Python
    syntax as a positional default list, since a required parameter cannot
    follow one with a default — made keyword-only here instead, with the
    exact same effective call shape `run_scenario("day1", db_path=...)`).

    `speed`: `None` (the default) or any non-positive value means "replay as
    fast as possible", with zero delay between frames — this is what every
    test in this module uses, and is what makes a full-day run complete
    in well under a second. A positive `speed` paces replay in real wall-
    clock time, sleeping `(ts_delta_seconds / speed)` between frames (same
    semantics as `data.simulator.simulate_async()`'s `speed` parameter) —
    for a live `/api/run?speed=60` style demo; no replay logic itself
    changes, only the inter-frame delay.

    `on_event`: see module docstring "Streaming hook".

    Raises only if the scenario YAML itself cannot be found/parsed (that is
    a setup error, not a per-frame runtime fault, so it is NOT caught here);
    every individual frame's processing is crash-isolated internally.
    """
    scenario_path = _resolve_scenario_path(name)
    frames, telemetry, _ground_truth = load_scenario(scenario_path)

    conn = init_db(db_path)
    for tp in telemetry:
        write_telemetry(conn, tp)

    ordered_frames: list[RawFrame] = [obj for kind, obj in merge_sorted(frames, telemetry) if kind == "frame"]

    entity_store = EntityStore()
    entry_logger = EntryLogger()
    rules_engine = RulesEngine()

    # Rules with `when is None` (today: `low_battery_away_from_dock`,
    # `telemetry_loss`) are frame/telemetry-only: `RulesEngine._matches_when()`
    # returns True for them regardless of `detection`/`entity`, so they would
    # otherwise fire a SECOND time (under a different, detection-keyed
    # `dedup_key`) on every per-detection `evaluate()` call below, producing
    # an exact-duplicate alert for the one real condition the frame-level
    # call (step 4) already covers. Computed once here, generically, from
    # whatever rules happen to be loaded — never by hardcoding rule_id
    # strings — so any future `when: null` rule is covered automatically.
    frame_only_rule_ids = {rule.id for rule in rules_engine.rules if rule.when is None}

    result = RunResult(scenario=name, db_path=str(db_path))
    seen_entity_ids: set[str] = set()
    seen_alert_ids: set[str] = set()

    prev_ts: datetime | None = ordered_frames[0].ts if ordered_frames else None

    for raw_frame in ordered_frames:
        if speed is not None and speed > 0 and prev_ts is not None:
            delta = (raw_frame.ts - prev_ts).total_seconds()
            if delta > 0:
                time.sleep(delta / speed)
        prev_ts = raw_frame.ts

        try:
            detections = parse_frame(raw_frame)
            fused = fuse(raw_frame, detections, telemetry)
            nearest_tp = _nearest_telemetry(fused.ts, telemetry)

            # FIX-2: resolve every detection to an entity BEFORE persisting
            # the frame's detections row. `EntityStore.observe()` back-fills
            # `Detection.entity_id` in place on each `Detection` object in
            # `fused.detections`, so by the time `write_detections()` runs
            # below, the DB column is populated instead of always NULL. The
            # `(entity, events)` pair is captured here and reused in the
            # per-detection loop further down so `observe()` is never called
            # twice for the same detection (see module docstring steps 3/6).
            observations = [
                (det, *entity_store.observe(det, fused.ts, fused.frame_id)) for det in fused.detections
            ]

            write_frame(conn, fused)
            result.detections_written += write_detections(conn, fused.frame_id, fused.detections)
            _emit(on_event, "frame", fused)

            # Frame/telemetry-only rules fire once per frame regardless of
            # detection count (see module docstring step 5).
            frame_alerts = rules_engine.evaluate(
                fused, detection=None, entity=None, events=[], now=fused.ts, telemetry=nearest_tp
            )
            for alert in frame_alerts:
                _write_alert(conn, alert, seen_alert_ids, result, on_event)

            for det, entity, events in observations:
                if entity.entity_id not in seen_entity_ids:
                    seen_entity_ids.add(entity.entity_id)
                    result.entity_ids.append(entity.entity_id)
                    result.entities_created += 1
                write_entity(conn, entity)

                for ev in events:
                    if write_event(conn, ev):
                        result.events_written += 1

                line = entry_logger.log_for_observation(entity, events, fused.frame_id)
                if line is not None:
                    if write_log(conn, line):
                        result.logs_written += 1
                    _emit(on_event, "log", line)

                det_alerts = rules_engine.evaluate(
                    fused, detection=det, entity=entity, events=events, now=fused.ts, telemetry=nearest_tp
                )
                for alert in det_alerts:
                    # Drop frame/telemetry-only rules here: they already
                    # fired (if they were going to) via the frame-level call
                    # above, under a different dedup_key, so writing them
                    # again from this per-detection call would be an exact
                    # duplicate (see frame_only_rule_ids comment above).
                    if alert.rule_id in frame_only_rule_ids:
                        continue
                    _write_alert(conn, alert, seen_alert_ids, result, on_event)

            result.frames_processed += 1

        except Exception as exc:  # per-frame crash isolation (ARCHITECTURE.md §8)
            result.frames_failed += 1
            fid = getattr(raw_frame, "frame_id", "<unknown>")
            result.errors.append(f"frame {fid}: {exc!r}")
            logger.exception("run_scenario: frame %r failed, skipping", fid)
            continue

    conn.close()
    return result


def _write_alert(
    conn,
    alert: Alert,
    seen_alert_ids: set[str],
    result: RunResult,
    on_event: OnEvent | None,
) -> None:
    """Write one alert (INSERT-or-UPDATE, see `data.index.write_alert()`),
    bucket it into `result.alerts_created`/`alerts_updated` by whether this
    run has seen its `alert_id` before, and fire the streaming hook."""
    write_alert(conn, alert)
    if alert.alert_id not in seen_alert_ids:
        seen_alert_ids.add(alert.alert_id)
        result.alert_ids.append(alert.alert_id)
        result.alerts_created += 1
    else:
        result.alerts_updated += 1
    _emit(on_event, "alert", alert)
