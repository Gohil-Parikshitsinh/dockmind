# Ablation study — day1 scenario (P6-2)

Four configurations of the SAME `day1` scenario, replayed through the real pipeline (`core.pipeline.run_scenario`) with exactly one subsystem disabled per config via a documented, restored monkeypatch (see `eval/ablation.py` docstrings for the exact mechanism used per config). Every number below comes from a real run captured in `eval/ablation.json` — none are estimated or illustrative.

| Metric | Full system | No entity memory | No cooldown/dedup | No review routing |
|---|---|---|---|---|
| Alerts total | 13 | 11 | 18 | 13 |
| Alerts created (new alert_ids) | 13 | 11 | 18 | 13 |
| Alerts updated (cooldown merges) | 5 | 1 | 0 | 5 |
|   severity = critical | 4 | 3 | 2 | 4 |
|   severity = high | 6 | 6 | 13 | 6 |
|   severity = medium | 2 | 2 | 2 | 2 |
|   severity = low | 0 | 0 | 0 | 0 |
|   severity = info | 1 | 0 | 1 | 1 |
| needs_review count | 0 | 0 | 0 | 0 |
| Entities created | 77 | 84 | 77 | 77 |
| Alert precision | 92.3% | 90.9% | 94.4% | 92.3% |
| Alert recall | 100.0% | 64.7% | 100.0% | 100.0% |
| False alarms / simulated hour | 0.05 | 0.05 | 0.05 | 0.05 |
| Entity re-ID accuracy | 100.0% | 0.0% | 100.0% | 100.0% |
| Detection precision (overall) | 100.0% | 100.0% | 100.0% | 100.0% |
| Detection recall (overall) | 100.0% | 100.0% | 100.0% | 100.0% |

## Interpretation

### Full system
The baseline run fires 13 alerts (13 new, 5 cooldown-merged) across 77 entities, with 0 routed to needs_review. Entity memory lets dwell time and visit counts accumulate across observations of the same real-world entity, cooldown/dedup merges repeat matches of the same condition into one escalating alert instead of many, and the confidence-based review threshold routes the lowest-confidence matches to a human queue instead of a hard alert. This is the reference every other config below is compared against.

### No entity memory
Entities created jumps from 77 to 84 (every observation is now its own entity), and total alerts move from 13 to 11. Because `entity.visit_count` and `entity.total_dwell_s` can never accumulate when every sighting is a brand-new entity, `repeat_vehicle` (needs `visit_count > 1` on the SAME entity) and `loitering_night` (needs `total_dwell_s` to cross the 300s threshold on the SAME entity) both lose the signal they depend on — exactly the missed/duplicated loitering and missed repeat-vehicle detection the ablation brief predicts. Entity re-ID accuracy drops to 0.0% (vs 100.0% for the full system) because the F150's two sightings can no longer resolve to the same entity_id.

### No cooldown/dedup
Alerts total rises from 13 to 18, and alerts_created (distinct new alert_ids) rises from 13 to 18 while alerts_updated (cooldown merges) falls to 0. With every rule's cooldown_s forced to 0, `RulesEngine._fire()`'s merge window (now - existing.ts <= cooldown_s) is essentially never satisfied across different timestamps, so every repeated match of a recurring condition (e.g. loitering_night re-matching each frame while dwell keeps climbing, or low_battery_away_from_dock on every low-battery telemetry point) mints its own fresh alert instead of escalating one existing alert — the duplicate alert spam the brief predicts.

### No review routing
needs_review stays at 0 in both configs here (alerts_total unchanged too: 13 vs 13), because every real alert confidence in day1.yaml happens to be >= 0.8 — already above the real 0.6 review_threshold even without this ablation, so there is nothing for forcing the threshold to 0.0 to change on THIS dataset (a genuine, honestly-reported null result, not a broken mechanism — see `tests/test_eval_ablation.py::test_no_review_routing_mechanism_works` for a direct, synthetic-confidence proof that the monkeypatch itself correctly flips `RulesEngine._fire()`'s `status = needs_review if confidence < threshold else open` branch when a low-confidence match is actually present).
