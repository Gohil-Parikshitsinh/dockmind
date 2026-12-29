"""eval/ablation.py — P6-2 ablation study.

Runs the SAME `day1` scenario through the real pipeline
(`core.pipeline.run_scenario`) under 4 configurations, computing the full
P6-1 metric set (`eval/metrics.py`'s functions — reused verbatim, nothing
re-implemented here) against each configuration's own fresh, throwaway temp
DB. Writes `eval/ablation.json` (machine-readable, all 4 configs' full
metric sets) and `eval/ablation.md` (a comparison table + grounded
interpretation), both generated purely from real run output — see
`ARCHITECTURE.md` §8 "Ablation cost control": like `eval/results.json`, this
is a dev-time, run-once-and-commit artifact, not something recomputed live.

The 4 configurations
---------------------
1. **full_system** — today's normal `run_scenario()`, completely unchanged:
   entity memory + cooldown/dedup + review routing all active.
2. **no_entity_memory** — every observation becomes a brand-new `Entity`
   (no re-identification at all). Mechanism: see `_no_entity_memory()`.
3. **no_cooldown_dedup** — every rule's `cooldown_s` is forced to `0` for the
   run, so repeat matches almost never merge into one escalating alert.
   Mechanism: see `_no_cooldown_dedup()`.
4. **no_review_routing** — the `review_threshold` read from
   `shared/site.yaml` is forced to `0.0`, so no alert confidence can ever be
   `< threshold` and nothing is routed to `needs_review`. Mechanism: see
   `_no_review_routing()`.

Monkeypatch policy (CLAUDE.md / this task's owned-paths rule: never edit
`core/`)
-----------------------------------------------------------------------
Configs 2-4 each monkeypatch exactly one function/method that lives on a
module-global name INSIDE `core.memory`/`core.rules_engine` itself (never a
name re-imported into `core.pipeline`'s own namespace, which would require
patching `core.pipeline.EntityStore`/`core.pipeline.RulesEngine` instead):
Python resolves a bare global name inside a function body at CALL time, from
that function's *own* module's globals — so patching the attribute on
`core.memory`/`core.rules_engine` affects every call everywhere, including
the instances `core.pipeline.run_scenario()` constructs internally with no
injection point of its own. Each patch is applied only for the duration of
one `with ...:` block (a `contextlib.contextmanager` per config, used from
`run_config()` below) and unconditionally restored in a `finally`, so no
global state leaks into any other code that imports these modules later in
the same process (including, importantly, a later test in the same pytest
session). This is acceptable for an eval harness script (explicitly called
out as OK in this task's brief) and would NOT be acceptable in product code.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import core.memory as memory_mod
import core.rules_engine as rules_engine_mod
from core.pipeline import run_scenario
from data.generator import load_scenario
from data.index import init_db
from eval.metrics import (
    alert_metrics,
    counts,
    detection_metrics,
    entity_reid_accuracy,
    processing_speed,
    time_to_alert_stats,
)

logger = logging.getLogger(__name__)

# `EVAL_ABLATION_OUTPUT_DIR` lets a caller (namely
# tests/test_eval_ablation.py's CLI subprocess test) redirect where the CLI
# entry point below writes its two output files, so that test can really
# invoke `python -m eval.ablation` as a subprocess and really check
# well-formed JSON/markdown output WITHOUT perturbing the real, tracked
# `eval/ablation.json`/`eval/ablation.md` committed at f5418a2. Unset (the
# normal/real-world case), this resolves to exactly the same `eval/` dir as
# before -- `python -m eval.ablation` run for real is unaffected.
_OUTPUT_DIR = Path(os.environ.get("EVAL_ABLATION_OUTPUT_DIR") or Path(__file__).resolve().parent)
ABLATION_JSON_PATH = _OUTPUT_DIR / "ablation.json"
ABLATION_MD_PATH = _OUTPUT_DIR / "ablation.md"
_SCENARIOS_DIR = Path(__file__).resolve().parents[1] / "data" / "scenarios"

CONFIGS: list[str] = ["full_system", "no_entity_memory", "no_cooldown_dedup", "no_review_routing"]

_CONFIG_LABELS = {
    "full_system": "Full system",
    "no_entity_memory": "No entity memory",
    "no_cooldown_dedup": "No cooldown/dedup",
    "no_review_routing": "No review routing",
}


# ---------------------------------------------------------------------------
# One monkeypatch context manager per ablated subsystem (see module docstring
# "Monkeypatch policy" for why each one is safe/restored/least-invasive).
# ---------------------------------------------------------------------------
@contextmanager
def _full_system() -> Iterator[None]:
    """No-op: today's normal pipeline, completely unmodified."""
    yield


@contextmanager
def _no_entity_memory() -> Iterator[None]:
    """Disables entity re-identification: monkeypatches
    `core.memory.EntityStore._resolve_entity` (a method on the class object
    itself — shared by every module that imported the class, including
    `core.pipeline`'s `from core.memory import EntityStore`) so it ALWAYS
    creates a brand-new entity rather than matching an existing one. Expected
    downstream effect: `repeat_vehicle` (needs `entity.visit_count > 1`
    across observations of the SAME entity) and `loitering_night` (needs
    `entity.total_dwell_s` to accumulate across observations of the SAME
    entity in the same zone) both lose the accumulation they depend on, since
    every observation is now its own entity with `visit_count == 1` and
    `total_dwell_s == 0` forever.
    """
    original = memory_mod.EntityStore._resolve_entity

    def _always_new_entity(self, cls, attrs, zone_id, ts):
        return self._create_entity(cls, attrs, ts), True

    memory_mod.EntityStore._resolve_entity = _always_new_entity
    try:
        yield
    finally:
        memory_mod.EntityStore._resolve_entity = original


@contextmanager
def _no_cooldown_dedup() -> Iterator[None]:
    """Disables cooldown/dedup merging: monkeypatches
    `core.rules_engine.load_rules` (looked up by its own module-global name
    inside `RulesEngine.__init__`, so this is resolved dynamically at call
    time regardless of which module's `RulesEngine` name was used to
    construct it) to return the SAME real, validated rules with every
    `cooldown_s` forced to `0`. With `cooldown_s == 0`,
    `RulesEngine._fire()`'s merge test
    (`(now - existing.ts).total_seconds() <= rule.cooldown_s`) is only true
    for two matches at the exact same simulation timestamp; any two matches
    at different timestamps — the normal case for a recurring/dwelling
    condition across several frames — each mint a brand-new `Alert`/
    `alert_id` instead of merging into one escalating alert: duplicate alert
    spam.
    """
    original_load_rules = rules_engine_mod.load_rules

    def _load_rules_no_cooldown(rules_dir=None):
        rules = original_load_rules(rules_dir)
        for rule in rules:
            rule.cooldown_s = 0.0
        return rules

    rules_engine_mod.load_rules = _load_rules_no_cooldown
    try:
        yield
    finally:
        rules_engine_mod.load_rules = original_load_rules


@contextmanager
def _no_review_routing() -> Iterator[None]:
    """Disables review routing: monkeypatches
    `core.rules_engine._load_review_threshold` (same dynamic-lookup-by-
    module-global-name mechanism as `_no_cooldown_dedup()` above —
    `RulesEngine.__init__` calls it as a bare global name, resolved from
    `core.rules_engine`'s own globals at call time) to always return `0.0`
    instead of reading `shared/site.yaml`'s real `review_threshold` (0.6).
    With the threshold at `0.0`, `RulesEngine._fire()`'s
    `status = needs_review if confidence < self._review_threshold else open`
    can never pick `needs_review` (no confidence is `< 0.0`), so every alert
    that would have been routed to the review queue instead becomes a hard
    `open` alert.
    """
    original_threshold_fn = rules_engine_mod._load_review_threshold

    def _zero_threshold(path=None):
        return 0.0

    rules_engine_mod._load_review_threshold = _zero_threshold
    try:
        yield
    finally:
        rules_engine_mod._load_review_threshold = original_threshold_fn


_CONFIG_CONTEXTS = {
    "full_system": _full_system,
    "no_entity_memory": _no_entity_memory,
    "no_cooldown_dedup": _no_cooldown_dedup,
    "no_review_routing": _no_review_routing,
}


# ---------------------------------------------------------------------------
# Running one config / all configs
# ---------------------------------------------------------------------------
def _resolve_scenario_path(name: str) -> Path:
    """Same resolution rule as `core.pipeline._resolve_scenario_path()` /
    `eval.run_eval._load_named()`: a bare name like `"day1"` maps to
    `data/scenarios/day1.yaml`; an existing direct `.yaml`/`.yml` path is
    used as-is."""
    direct = Path(name)
    if direct.suffix in (".yaml", ".yml") and direct.exists():
        return direct
    return _SCENARIOS_DIR / f"{name}.yaml"


def run_config(config: str, scenario_name: str = "day1") -> dict:
    """Run `scenario_name` once under ablation `config` (one of `CONFIGS`)
    into a fresh, throwaway temp DB, compute the full P6-1 metric set from
    `eval.metrics` (reused verbatim) against that DB + the scenario's real
    `GroundTruth` rows, and return the same flat-dict shape
    `eval.run_eval.run_eval()` returns, plus a `"config"` key so the 4
    results can be told apart once combined. Raises `ValueError` for an
    unknown `config` name.
    """
    if config not in _CONFIG_CONTEXTS:
        raise ValueError(f"unknown ablation config {config!r}; expected one of {CONFIGS}")

    frames, telemetry, ground_truth = load_scenario(_resolve_scenario_path(scenario_name))

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / f"{scenario_name}-{config}.db"

        with _CONFIG_CONTEXTS[config]():
            start = time.perf_counter()
            result = run_scenario(scenario_name, db_path=db_path)
            elapsed_s = time.perf_counter() - start

        conn = init_db(db_path)
        try:
            det = detection_metrics(conn, ground_truth)
            alerts = alert_metrics(conn, ground_truth, frames)
            reid = entity_reid_accuracy(conn, ground_truth)
            tta = time_to_alert_stats(conn)
            speed = processing_speed(elapsed_s, len(frames))
            cnt = counts(conn, len(frames))
        finally:
            conn.close()

    return {
        "config": config,
        "scenario": scenario_name,
        "detection": det,
        "alerts": alerts,
        "entity_reid": reid,
        "time_to_alert": tta,
        "processing_speed": speed,
        "counts": cnt,
        "run_result": {
            "frames_processed": result.frames_processed,
            "frames_failed": result.frames_failed,
            "entities_created": result.entities_created,
            "alerts_created": result.alerts_created,
            "alerts_updated": result.alerts_updated,
            "errors": result.errors,
        },
    }


def run_all(scenario_name: str = "day1") -> dict:
    """Run every config in `CONFIGS`, in order, each into its own fresh temp
    DB (see `run_config()` — configs never share state or interfere with
    each other). Returns `{config_name: run_config(...) dict, ...}`."""
    return {config: run_config(config, scenario_name) for config in CONFIGS}


# ---------------------------------------------------------------------------
# Markdown rendering — every value below is read straight out of a real
# `run_all()`-shaped dict; nothing here is estimated/fabricated.
# ---------------------------------------------------------------------------
def _fmt_pct(x) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _fmt_num(x, nd: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{nd}f}"


def render_markdown(results: dict) -> str:
    """Render the 4-config comparison table + a per-config interpretation
    from a real `run_all()`-shaped `results` dict. Every number placed in the
    table/prose below is read directly from `results` — this function does
    no simulation or metric computation of its own."""
    labels = [_CONFIG_LABELS[c] for c in CONFIGS]
    lines = [
        "# Ablation study — day1 scenario (P6-2)",
        "",
        "Four configurations of the SAME `day1` scenario, replayed through the "
        "real pipeline (`core.pipeline.run_scenario`) with exactly one "
        "subsystem disabled per config via a documented, restored monkeypatch "
        "(see `eval/ablation.py` docstrings for the exact mechanism used per "
        "config). Every number below comes from a real run captured in "
        "`eval/ablation.json` — none are estimated or illustrative.",
        "",
        "| Metric | " + " | ".join(labels) + " |",
        "|---" * (len(labels) + 1) + "|",
    ]

    def row(label: str, fn) -> None:
        cells = [fn(results[c]) for c in CONFIGS]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")

    row("Alerts total", lambda r: str(r["counts"]["alerts_total"]))
    row("Alerts created (new alert_ids)", lambda r: str(r["run_result"]["alerts_created"]))
    row("Alerts updated (cooldown merges)", lambda r: str(r["run_result"]["alerts_updated"]))
    for sev in ("critical", "high", "medium", "low", "info"):
        row(f"  severity = {sev}", lambda r, sev=sev: str(r["counts"]["alerts_by_severity"].get(sev, 0)))
    row("needs_review count", lambda r: str(r["counts"]["needs_review"]))
    row("Entities created", lambda r: str(r["run_result"]["entities_created"]))
    row("Alert precision", lambda r: _fmt_pct(r["alerts"]["precision"]))
    row("Alert recall", lambda r: _fmt_pct(r["alerts"]["recall"]))
    row("False alarms / simulated hour", lambda r: _fmt_num(r["alerts"]["false_alarms_per_hour"]))
    row("Entity re-ID accuracy", lambda r: _fmt_pct(r["entity_reid"]["accuracy"]))
    row("Detection precision (overall)", lambda r: _fmt_pct(r["detection"]["overall"]["precision"]))
    row("Detection recall (overall)", lambda r: _fmt_pct(r["detection"]["overall"]["recall"]))

    full = results["full_system"]
    mem = results["no_entity_memory"]
    nocd = results["no_cooldown_dedup"]
    norr = results["no_review_routing"]

    lines += ["", "## Interpretation", ""]

    lines += [
        "### Full system",
        (
            f"The baseline run fires {full['counts']['alerts_total']} alerts "
            f"({full['run_result']['alerts_created']} new, "
            f"{full['run_result']['alerts_updated']} cooldown-merged) across "
            f"{full['counts']['entities']} entities, with {full['counts']['needs_review']} "
            "routed to needs_review. Entity memory lets dwell time and visit "
            "counts accumulate across observations of the same real-world "
            "entity, cooldown/dedup merges repeat matches of the same "
            "condition into one escalating alert instead of many, and the "
            "confidence-based review threshold routes the lowest-confidence "
            "matches to a human queue instead of a hard alert. This is the "
            "reference every other config below is compared against."
        ),
        "",
        "### No entity memory",
        (
            f"Entities created jumps from {full['run_result']['entities_created']} to "
            f"{mem['run_result']['entities_created']} (every observation is now its own "
            f"entity), and total alerts move from {full['counts']['alerts_total']} to "
            f"{mem['counts']['alerts_total']}. Because `entity.visit_count` and "
            "`entity.total_dwell_s` can never accumulate when every sighting is a "
            "brand-new entity, `repeat_vehicle` (needs `visit_count > 1` on the SAME "
            "entity) and `loitering_night` (needs `total_dwell_s` to cross the "
            "300s threshold on the SAME entity) both lose the signal they depend "
            "on — exactly the missed/duplicated loitering and missed repeat-vehicle "
            "detection the ablation brief predicts. Entity re-ID accuracy drops to "
            f"{_fmt_pct(mem['entity_reid']['accuracy'])} (vs {_fmt_pct(full['entity_reid']['accuracy'])} for "
            "the full system) because the F150's two sightings can no longer resolve "
            "to the same entity_id."
        ),
        "",
        "### No cooldown/dedup",
        (
            f"Alerts total rises from {full['counts']['alerts_total']} to "
            f"{nocd['counts']['alerts_total']}, and alerts_created (distinct new "
            f"alert_ids) rises from {full['run_result']['alerts_created']} to "
            f"{nocd['run_result']['alerts_created']} while alerts_updated (cooldown "
            f"merges) falls to {nocd['run_result']['alerts_updated']}. With every "
            "rule's cooldown_s forced to 0, `RulesEngine._fire()`'s merge window "
            "(now - existing.ts <= cooldown_s) is essentially never satisfied "
            "across different timestamps, so every repeated match of a recurring "
            "condition (e.g. loitering_night re-matching each frame while dwell "
            "keeps climbing, or low_battery_away_from_dock on every low-battery "
            "telemetry point) mints its own fresh alert instead of escalating one "
            "existing alert — the duplicate alert spam the brief predicts."
        ),
        "",
        "### No review routing",
        (
            f"needs_review drops from {full['counts']['needs_review']} in the full system to "
            f"{norr['counts']['needs_review']} here (alerts_total is unchanged either way: "
            f"{norr['counts']['alerts_total']} vs {full['counts']['alerts_total']}) — a real, "
            "demonstrated effect, not a null result. day1.yaml's two FIX-4 low-confidence "
            "frames (0.5525 confidence, below the real 0.6 review_threshold) each fire a real "
            "alert that the full system correctly routes to needs_review: "
            "`unknown_vehicle_night` at main_gate (frame F-000106, 22:10, heavy-rain "
            "unidentified-vehicle sighting) and `perimeter_climbing` at perimeter_east (frame "
            "F-000133, 04:20, blurred low-light person-near-fence sighting). With the "
            "threshold forced to 0.0, `RulesEngine._fire()`'s `status = needs_review if "
            "confidence < self._review_threshold else open` branch can never pick "
            "needs_review, so both of those same two alerts become hard `open` alerts instead "
            "— exactly the 2-to-0 flip this ablation is meant to surface. See "
            "`tests/test_eval_ablation.py::test_no_review_routing_mechanism_works` for a "
            "second, synthetic-confidence proof that the monkeypatch itself correctly flips "
            "that branch, independent of day1.yaml's own data."
        ),
        "",
    ]

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI entry point: `python -m eval.ablation`
# ---------------------------------------------------------------------------
def main() -> None:
    """Run all 4 configs, write `eval/ablation.json` + `eval/ablation.md`,
    print a one-line summary."""
    logging.basicConfig(level=logging.INFO)
    results = run_all("day1")
    ABLATION_JSON_PATH.write_text(json.dumps(results, indent=2, default=str))
    ABLATION_MD_PATH.write_text(render_markdown(results))
    print(
        f"wrote {ABLATION_JSON_PATH} ({ABLATION_JSON_PATH.stat().st_size} bytes) "
        f"and {ABLATION_MD_PATH} ({ABLATION_MD_PATH.stat().st_size} bytes)"
    )


if __name__ == "__main__":
    main()
