# Ablation study — day1 scenario (P6-2)

Four configurations of the SAME `day1` scenario, replayed through the real pipeline (`core.pipeline.run_scenario`) with exactly one subsystem disabled per config via a documented, restored monkeypatch (see `eval/ablation.py` docstrings for the exact mechanism used per config). Every number below comes from a real run captured in `eval/ablation.json` — none are estimated or illustrative.

| Metric | Full system | No entity memory | No cooldown/dedup | No review routing |
|---|---|---|---|---|
| Alerts total | 10 | 8 | 20 | 10 |
| Alerts created (new alert_ids) | 10 | 8 | 20 | 10 |
| Alerts updated (cooldown merges) | 10 | 6 | 0 | 10 |
|   severity = critical | 4 | 3 | 2 | 4 |
|   severity = high | 2 | 2 | 14 | 2 |
|   severity = medium | 3 | 3 | 3 | 3 |
|   severity = low | 0 | 0 | 0 | 0 |
|   severity = info | 1 | 0 | 1 | 1 |
| needs_review count | 2 | 2 | 2 | 0 |
| Entities created | 79 | 86 | 79 | 79 |
| Alert precision | 90.0% | 87.5% | 95.0% | 90.0% |
| Alert recall | 100.0% | 68.4% | 100.0% | 100.0% |
| False alarms / simulated hour | 0.05 | 0.05 | 0.05 | 0.05 |
| Entity re-ID accuracy | 100.0% | 0.0% | 100.0% | 100.0% |
| Detection precision (overall) | 100.0% | 100.0% | 100.0% | 100.0% |
| Detection recall (overall) | 100.0% | 100.0% | 100.0% | 100.0% |

## Interpretation

### Full system
The baseline run fires 10 alerts (10 new, 10 cooldown-merged) across 79 entities, with 2 routed to needs_review. Entity memory lets dwell time and visit counts accumulate across observations of the same real-world entity, cooldown/dedup merges repeat matches of the same condition into one escalating alert instead of many, and the confidence-based review threshold routes the lowest-confidence matches to a human queue instead of a hard alert. This is the reference every other config below is compared against.

### No entity memory
Entities created jumps from 79 to 86 (every observation is now its own entity), and total alerts move from 10 to 8. Because `entity.visit_count` and `entity.total_dwell_s` can never accumulate when every sighting is a brand-new entity, `repeat_vehicle` (needs `visit_count > 1` on the SAME entity) and `loitering_night` (needs `total_dwell_s` to cross the 300s threshold on the SAME entity) both lose the signal they depend on — exactly the missed/duplicated loitering and missed repeat-vehicle detection the ablation brief predicts. Entity re-ID accuracy drops to 0.0% (vs 100.0% for the full system) because the F150's two sightings can no longer resolve to the same entity_id.

### No cooldown/dedup
Alerts total rises from 10 to 20, and alerts_created (distinct new alert_ids) rises from 10 to 20 while alerts_updated (cooldown merges) falls to 0. With every rule's cooldown_s forced to 0, `RulesEngine._fire()`'s merge window (now - existing.ts <= cooldown_s) is essentially never satisfied across different timestamps, so every repeated match of a recurring condition (e.g. loitering_night re-matching each frame while dwell keeps climbing, or low_battery_away_from_dock on every low-battery telemetry point) mints its own fresh alert instead of escalating one existing alert — the duplicate alert spam the brief predicts.

### No review routing
needs_review drops from 2 in the full system to 0 here (alerts_total is unchanged either way: 10 vs 10) — a real, demonstrated effect, not a null result. day1.yaml's two FIX-4 low-confidence frames (0.5525 confidence, below the real 0.6 review_threshold) each fire a real alert that the full system correctly routes to needs_review: `unknown_vehicle_night` at main_gate (frame F-000106, 22:10, heavy-rain unidentified-vehicle sighting) and `perimeter_climbing` at perimeter_east (frame F-000133, 04:20, blurred low-light person-near-fence sighting). With the threshold forced to 0.0, `RulesEngine._fire()`'s `status = needs_review if confidence < self._review_threshold else open` branch can never pick needs_review, so both of those same two alerts become hard `open` alerts instead — exactly the 2-to-0 flip this ablation is meant to surface. See `tests/test_eval_ablation.py::test_no_review_routing_mechanism_works` for a second, synthetic-confidence proof that the monkeypatch itself correctly flips that branch, independent of day1.yaml's own data.
