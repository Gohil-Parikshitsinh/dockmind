"""tests/test_eval_ablation.py — P6-2 acceptance checks for eval/ablation.py.

Style mirrors tests/test_eval_run_eval.py (real pipeline runs, not hand-built
fixtures) for the config-running logic, plus a synthetic-confidence
mechanism test (style mirrors tests/test_core_rules.py's direct `RulesEngine`
construction) that proves the `no_review_routing` monkeypatch itself works
correctly, independent of day1.yaml's real confidence distribution (every
real day1 alert confidence happens to be >= 0.8, well above the 0.6
review_threshold, so that one ablation config is a genuine null result on
THIS dataset — see eval/ablation.md's "No review routing" interpretation).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import core.memory as memory_mod
import core.rules_engine as rules_engine_mod
from core.rules_engine import RulesEngine, load_rules
from eval.ablation import (
    ABLATION_JSON_PATH,
    ABLATION_MD_PATH,
    CONFIGS,
    render_markdown,
    run_all,
    run_config,
)
from shared.models import AlertStatus, Detection, Entity, EntityStatus, Frame, FrameSource, ObjectClass

REPO_ROOT = Path(__file__).resolve().parents[1]
TZ = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture(scope="module")
def results():
    """Run all 4 real configs ONCE for this test module (each into its own
    fresh temp DB inside run_config()) and share the result across tests —
    real pipeline runs, not fixtures, but no need to re-run 4x per test."""
    return run_all("day1")


# ---------------------------------------------------------------------------
# All 4 configs actually run and produce real, differing numbers.
# ---------------------------------------------------------------------------
def test_all_four_configs_present_and_internally_consistent(results):
    assert set(results.keys()) == set(CONFIGS)
    for name, r in results.items():
        assert r["config"] == name
        assert r["run_result"]["frames_processed"] == 150
        assert r["run_result"]["frames_failed"] == 0
        assert r["counts"]["alerts_total"] == sum(r["counts"]["alerts_by_severity"].values())


def test_configs_produce_different_real_results(results):
    """The whole point of the ablation: disabling each subsystem must
    actually change real pipeline output versus the full system baseline —
    if any of these were equal, the monkeypatch wouldn't be doing anything."""
    full = results["full_system"]
    mem = results["no_entity_memory"]
    nocd = results["no_cooldown_dedup"]

    # no_entity_memory: every observation becomes its own entity.
    assert mem["run_result"]["entities_created"] > full["run_result"]["entities_created"]
    assert mem["entity_reid"]["accuracy"] != full["entity_reid"]["accuracy"]
    assert mem["alerts"]["recall"] is not None and full["alerts"]["recall"] is not None
    assert mem["alerts"]["recall"] < full["alerts"]["recall"]

    # no_cooldown_dedup: duplicate alert spam -- more total alerts, no merges.
    assert nocd["counts"]["alerts_total"] > full["counts"]["alerts_total"]
    assert nocd["run_result"]["alerts_updated"] < full["run_result"]["alerts_updated"]


def test_no_entity_memory_breaks_reentity_consistency(results):
    """The F150's two day1.yaml sightings (the one real expected_entity
    group) must stop resolving to the same entity_id once matching is
    disabled -- the exact "repeat vehicle missed" effect the brief predicts."""
    mem = results["no_entity_memory"]
    full = results["full_system"]
    assert full["entity_reid"]["accuracy"] == 1.0
    assert mem["entity_reid"]["accuracy"] == 0.0
    f150_detail = mem["entity_reid"]["details"]["VEH-001"]
    assert len(f150_detail["resolved_entity_ids"]) == 2  # two sightings, two different entities now


def test_run_config_rejects_unknown_config():
    with pytest.raises(ValueError):
        run_config("not_a_real_config")


# ---------------------------------------------------------------------------
# Monkeypatches must be fully restored after every run (eval harness hygiene:
# no global state leaks into any other code importing these modules later).
# ---------------------------------------------------------------------------
def test_monkeypatches_are_restored_after_run_all(results):
    assert memory_mod.EntityStore._resolve_entity.__name__ == "_resolve_entity"
    assert rules_engine_mod.load_rules.__name__ == "load_rules"
    assert rules_engine_mod._load_review_threshold.__name__ == "_load_review_threshold"
    # And the restored functions must still work normally (not left broken).
    engine = RulesEngine()
    assert engine._review_threshold == 0.6


# ---------------------------------------------------------------------------
# Direct, synthetic-confidence proof that the no_review_routing mechanism
# itself works (independent of day1.yaml's real confidence distribution,
# which never drops below 0.6 on this particular dataset).
# ---------------------------------------------------------------------------
def _ts(hh, mm):
    return datetime(2026, 12, 28, hh, mm, tzinfo=TZ)


def _frame() -> Frame:
    return Frame(
        frame_id="F-000001", seq=1, ts=_ts(2, 10), mission_id="M-01",
        description="irrelevant: rules never read frame text",
        source=FrameSource.simulated, zone_id="warehouse", telemetry_id=None,
    )


def _low_confidence_det() -> Detection:
    return Detection(
        frame_id="F-000001", cls=ObjectClass.person, zone_id="warehouse",
        confidence=0.4, activity=None,
    )


def _entity() -> Entity:
    return Entity(
        entity_id="PER-001", cls=ObjectClass.person, signature="person|test",
        display_name="Test Entity", status=EntityStatus.unknown,
        first_seen=_ts(2, 10), last_seen=_ts(2, 10), visit_count=1, zones=[], total_dwell_s=0.0,
    )


def test_no_review_routing_mechanism_works():
    """Without the ablation: a 0.4-confidence match (below the real 0.6
    review_threshold) gets AlertStatus.needs_review (same fixture style as
    tests/test_core_rules.py's own needs_review test). With the
    `_no_review_routing()` monkeypatch applied directly: the SAME match gets
    AlertStatus.open instead, proving the mechanism works -- this is what
    makes eval/ablation.md's honestly-reported null result (day1.yaml's real
    alerts are all >= 0.8 confidence) trustworthy rather than a silently
    broken ablation."""
    from eval.ablation import _no_review_routing

    single_rule = [r for r in load_rules() if r.id == "restricted_zone_intrusion"]

    engine = RulesEngine(rules=single_rule)
    assert engine._review_threshold == 0.6
    alerts = engine.evaluate(_frame(), _low_confidence_det(), _entity(), [], now=_ts(2, 10))
    assert len(alerts) == 1
    assert alerts[0].status == AlertStatus.needs_review

    with _no_review_routing():
        patched_engine = RulesEngine(rules=single_rule)
        assert patched_engine._review_threshold == 0.0
        patched_alerts = patched_engine.evaluate(_frame(), _low_confidence_det(), _entity(), [], now=_ts(2, 10))
        assert len(patched_alerts) == 1
        assert patched_alerts[0].status == AlertStatus.open

    # restored after the `with` block exits
    restored_engine = RulesEngine()
    assert restored_engine._review_threshold == 0.6


# ---------------------------------------------------------------------------
# Markdown rendering + CLI entry point
# ---------------------------------------------------------------------------
def test_render_markdown_contains_real_numbers_not_placeholders(results):
    md = render_markdown(results)
    assert "Full system" in md and "No entity memory" in md
    assert str(results["full_system"]["counts"]["alerts_total"]) in md
    assert str(results["no_entity_memory"]["run_result"]["entities_created"]) in md
    assert "## Interpretation" in md


def test_cli_writes_valid_json_and_markdown():
    """Acceptance criterion: all 4 configs run and the table is generated
    from real numbers -- actually runs the module as a subprocess (real
    end-to-end check of `python -m eval.ablation`, same style as
    tests/test_eval_run_eval.py's CLI test).

    Redirects output via `EVAL_ABLATION_OUTPUT_DIR` (see eval/ablation.py) to
    a throwaway temp dir instead of the real `eval/ablation.json`/
    `eval/ablation.md` paths: those two files are tracked in git (committed
    at f5418a2, a deliberate "run-once-and-commit" artifact per
    ARCHITECTURE.md §8), and every run of this test produces small
    timing-dependent numeric diffs (e.g. processing-speed ms/frame) that
    would otherwise leave the working tree dirty after every `pytest`
    invocation. This still really invokes `python -m eval.ablation` as a
    subprocess with no code path skipped -- only the output location moves."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        env = dict(os.environ)
        env["EVAL_ABLATION_OUTPUT_DIR"] = tmp_dir
        proc = subprocess.run(
            [sys.executable, "-m", "eval.ablation"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
        )
        assert proc.returncode == 0, proc.stderr

        json_path = Path(tmp_dir) / "ablation.json"
        md_path = Path(tmp_dir) / "ablation.md"
        assert json_path.exists()
        assert md_path.exists()

        data = json.loads(json_path.read_text())
        assert set(data.keys()) == set(CONFIGS)
        for name in CONFIGS:
            assert data[name]["config"] == name

        md_text = md_path.read_text()
        assert "| Metric |" in md_text
        assert str(data["full_system"]["counts"]["alerts_total"]) in md_text

    # The real, tracked artifacts must be untouched by this test run.
    assert ABLATION_JSON_PATH.exists()
    assert ABLATION_MD_PATH.exists()
