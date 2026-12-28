"""tests/test_eval_run_eval.py — P6-1 acceptance check: runs the REAL
`eval.run_eval.run_eval()` against the full `data/scenarios/day1.yaml`
scenario (not a hand-built fixture — see tests/test_eval_metrics.py for the
math-correctness tests) and sanity-checks that the numbers it produces are
reasonable (not absurd like 0%/NaN where real signal exists), plus confirms
`python -m eval.run_eval` itself writes valid JSON to eval/results.json.
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from eval.run_eval import RESULTS_PATH, run_eval

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def result():
    return run_eval("day1")


def _no_nan(x):
    return not (isinstance(x, float) and math.isnan(x))


def test_detection_precision_recall_are_sane(result):
    """day1.yaml's expected_classes are the ground truth data/parser.py was
    built against, so overall detection precision/recall should both be high
    (not an absurd 0%) -- confirmed against the real, full pipeline run."""
    overall = result["detection"]["overall"]
    assert _no_nan(overall["precision"]) and _no_nan(overall["recall"])
    assert overall["precision"] is not None and overall["precision"] > 0.9
    assert overall["recall"] is not None and overall["recall"] > 0.9
    assert overall["tp"] > 0


def test_alerts_metrics_present_and_sane(result):
    """day1.yaml's `ground_truth` section currently has zero non-null
    `expected_alert_rule` rows (a real, documented data gap -- see
    eval/metrics.py's alert_metrics() docstring), so recall is correctly
    `None` here even though the pipeline itself demonstrably fires every
    SPEC.md §4 alert (tests/test_core_scenario.py proves that at the pipeline
    level). This test only asserts the metric computed without crashing/NaN
    and that real alerts were in fact raised."""
    alerts = result["alerts"]
    assert alerts["alerts_total"] > 0
    assert alerts["recall"] is None
    assert _no_nan(alerts["precision"])
    assert alerts["simulated_hours"] > 0


def test_entity_reid_accuracy_is_sane(result):
    """The one real expected_entity group in day1.yaml (the F150's two
    sightings) must resolve to a single consistent real entity_id -- the
    FIX-2 scenario this metric was specifically designed to get right."""
    reid = result["entity_reid"]
    assert reid["groups_total"] >= 1
    assert reid["accuracy"] is not None and reid["accuracy"] == 1.0
    assert reid["merge_errors"] == 0


def test_time_to_alert_and_processing_speed_are_sane(result):
    tta = result["time_to_alert"]
    assert tta["n"] > 0
    assert tta["p50_s"] is not None and tta["p50_s"] >= 0
    assert tta["p95_s"] is not None and tta["p95_s"] >= tta["p50_s"]

    speed = result["processing_speed"]
    assert speed["frame_count"] == 150
    assert speed["ms_per_frame"] is not None and speed["ms_per_frame"] > 0
    # A single-process, offline, in-memory-SQLite day run should be well
    # under a second per frame -- a generous sanity ceiling, not a tight perf
    # assertion (this is a correctness test, not a benchmark).
    assert speed["ms_per_frame"] < 1000


def test_counts_are_sane(result):
    cnt = result["counts"]
    assert cnt["frames"] == 150
    assert cnt["entities"] > 0
    assert cnt["alerts_total"] == sum(cnt["alerts_by_severity"].values())
    assert cnt["needs_review"] >= 0


def test_run_result_matches_pipeline(result):
    rr = result["run_result"]
    assert rr["frames_processed"] == 150
    assert rr["frames_failed"] == 0
    assert rr["errors"] == []


def test_cli_writes_valid_json_to_results_json():
    """Acceptance criterion: `python -m eval.run_eval` writes valid JSON to
    eval/results.json. Actually runs the module as a subprocess (not just
    calling run_eval() in-process) so this is a real end-to-end check of the
    documented entry point."""
    proc = subprocess.run(
        [sys.executable, "-m", "eval.run_eval"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert RESULTS_PATH.exists()
    data = json.loads(RESULTS_PATH.read_text())
    assert data["scenario"] == "day1"
    assert "detection" in data and "alerts" in data and "entity_reid" in data
    assert "time_to_alert" in data and "processing_speed" in data and "counts" in data
