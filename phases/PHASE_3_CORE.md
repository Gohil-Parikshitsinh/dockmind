# Phase 3 — Core Intelligence (owner: sde-core)

Goal: turn parsed frames + telemetry into **entities, events, logs and rule-based alerts** that keep
context across the whole video. This is where the "keeps and uses context" (25%) and "relevant alerts"
(25%) scores are earned.

Inputs available: `data/generator.py`, `data/simulator.py`, `data/parser.py` (→ `list[Detection]`,
`needs_llm_extraction()` hook), `data/index.py` (SQLite WAL + FTS5), `shared/models.py`, `shared/site.yaml`
(zones, authorised entities, `review_threshold: 0.6`).

Accepted critique items to honour (see PROGRESS.md): per-frame crash isolation, synonym
canonicalisation before entity merge, SQLite WAL / single writer.

---

## P3-1 — Telemetry fusion (`core/fusion.py`) · Must · deps: none
- `fuse(frame: RawFrame, detections, telemetry: list[TelemetryPoint]) -> Frame`
- Attach the nearest telemetry point by timestamp (max gap 10 s; else `telemetry_id=None` and flag).
- Zone: detection's own zone if parsed, else the drone's zone from telemetry.
- Confidence adjustment (document the factors in the docstring): altitude > 60 m ×0.85;
  battery < 20% ×0.9; telemetry missing ×0.8. Clamp to [0, 1].
**Acceptance:** tests for nearest-match, missing telemetry, zone fallback, each confidence factor.

## P3-2 — Entity memory (`core/memory.py`) · Must · deps: none
- `EntityStore` with `observe(detection, ts, frame_id) -> (Entity, list[Event])`.
- Canonical signature: `cls|color|make|model` with synonym canonicalisation
  ("F-150"/"F150"/"f 150" → `f150`; "pickup"/"truck" → `truck` for vehicles with make/model).
- Vehicles: match on canonical signature. People: match on attributes (e.g. clothing) if present;
  else link to the most recent person in the same zone within 10 min; else new entity.
- Visits: new visit when the gap since `last_seen` > `VISIT_GAP_MIN` (30 min) → `visit_count += 1`.
- Dwell: consecutive sightings in the same zone accumulate `dwell_s`; emit `enter`, `seen`, `dwell`, `exit` events.
- Status from `site.yaml` authorised entities (guard, known delivery van) → `authorised`; others `unknown`.
- Display names: "Blue Ford F150", "Person", "Unknown van".
**Acceptance:** blue Ford F150 at 12:00 and "blue F-150 pickup" at 14:05 → same `VEH-xxx`, `visit_count == 2`;
loitering person 23:50–00:10 → one entity with dwell ≥ 600 s; guard → `authorised`.

## P3-3 — Rules engine + rules (`core/rules_engine.py`, `core/rules/*.yaml`) · Must · deps: P3-2 interface
**This is the REQUIRED "AI-generated component". The PM must log the exact prompt used in PROMPT_LOG.md.**
- Load YAML rules (format in SCHEMA.md). Validate with a Pydantic `RuleSpec` (lives in `core/`).
- Evaluate per frame with the entity + its history: `when`, `where`, `time_window` (crosses midnight),
  `dwell_gt_s`, `count_gt`, `telemetry` (`battery_pct_lt`, `mode_not`, telemetry gap).
- Cooldown + dedup by `dedup_key = rule_id|entity_id|zone_id`: repeat triggers inside the cooldown
  increment `occurrences` on the existing alert instead of creating a new one; escalate severity after
  `escalate_after`.
- **Review routing:** confidence < `review_threshold` → `status = needs_review`; else `open`.
- Message rendered EXACTLY: `"Person loitering at main gate, 00:01."`; explanation names the rule, the
  entity, the dwell/count and the evidence; recommendation from the rule template.
- Rules to ship (security.yaml + safety.yaml):
  `loitering_night`, `restricted_zone_intrusion`, `repeat_vehicle` (info, count_gt 1),
  `unknown_vehicle_night`, `perimeter_climbing`, `fire_smoke` (critical, safety),
  `person_down` (activity lying, safety), `low_battery_away_from_dock` (safety, telemetry),
  `telemetry_loss` (gap > 60 s, safety).
**Acceptance:** each rule has a firing test and a non-firing test; midnight window test; cooldown test
(one loitering alert with `occurrences > 1`, not duplicates); escalation test; needs_review test with a
low-confidence detection; guard at night → no alert; delivery van daytime → no alert.

## P3-4 — Logger (`core/logger.py`) · Must · deps: P3-2
- Emit a `LogLine` on new entity or new visit (not every frame): `"Blue Ford F150 spotted at garage, 12:00."`
**Acceptance:** exact string for the 12:00 F150 frame; no duplicate log lines for consecutive frames of one visit.

## P3-5 — Pipeline + persistence (`core/pipeline.py`, append to `data/index.py`) · Must · deps: P3-1..P3-4
- `run_scenario(name="day1", db_path, speed=None) -> RunResult` (counts + ids). `speed=None` = as fast as possible.
- Flow per frame: parser → fusion → memory → rules → logger → index writes.
- Append to `data/index.py`: `write_entity`, `write_event`, `write_alert`, `update_alert_status`,
  `write_log`, `list_alerts`, `list_entities`, `list_logs`, `get_entity` (don't change existing functions).
- Per-frame try/except: a bad frame is logged and skipped; the run continues.
- Expose an async generator/callback hook so the API can stream `log`/`alert`/`frame` events (Phase 5 SSE).
**Acceptance:** `run_scenario("day1")` completes; DB has frames, detections, entities, events, alerts, logs;
injection frame causes no alert changes; re-running on a fresh DB is deterministic (same alert IDs).

## P3-6 — Core scenario tests (`tests/test_core_scenario.py`) · Must · deps: P3-5
Assert every row of SPEC.md §4 produces its expected outcome after `run_scenario("day1")`.

### Phase 3 exit criteria
All P3 tasks DONE · `pytest -q` green · PM has logged the rules-engine generation prompt in PROMPT_LOG.md.
