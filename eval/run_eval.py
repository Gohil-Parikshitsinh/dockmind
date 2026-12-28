"""eval/run_eval.py — P6-1 entry point: `python -m eval.run_eval`.

Runs `core.pipeline.run_scenario("day1")` against a fresh temp SQLite index,
computes every metric from `eval/metrics.py` against the real resulting DB +
`data/scenarios/day1.yaml`'s `GroundTruth` rows, and writes the combined
result as one flat, JSON-serialisable dict to `eval/results.json` — the exact
file `api/routes.py`'s `GET /api/metrics` already reads and serves as-is (no
reshaping needed: this module's own top-level keys ARE the response body).

Read-only w.r.t. the project's real data: the temp DB this creates is thrown
away (a `tempfile.TemporaryDirectory`); nothing here ever touches a checked-in
`.db` file or `data/scenarios/day1.yaml` itself.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import tempfile
import time
from pathlib import Path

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

RESULTS_PATH = Path(__file__).resolve().parent / "results.json"


def run_eval(scenario_name: str = "day1") -> dict:
    """Run `scenario_name` end to end against a fresh temp DB, compute every
    P6-1 metric, and return the combined flat dict (does not write the file —
    see `main()` for that). Pure w.r.t. the project's checked-in data: only a
    throwaway temp DB is created and removed."""
    scenario_path = Path(scenario_name)
    if scenario_path.suffix in (".yaml", ".yml") and scenario_path.exists():
        frames, telemetry, ground_truth = load_scenario(scenario_path)
    else:
        frames, telemetry, ground_truth = _load_named(scenario_name)

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / f"{scenario_name}.db"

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


def _load_named(name: str):
    """`load_scenario()` takes a path, defaulting to `day1.yaml`; this resolves
    a bare scenario name (e.g. `"day1"`) the same way `core.pipeline.
    run_scenario()` does, so `run_eval("day1")` and `run_eval("day1.yaml")`
    both work without duplicating `core/pipeline.py`'s own path-resolution
    logic."""
    path = Path(__file__).resolve().parents[1] / "data" / "scenarios" / f"{name}.yaml"
    return load_scenario(path)


def main() -> None:
    """`python -m eval.run_eval`: run the eval, write `eval/results.json`,
    print a one-line summary."""
    logging.basicConfig(level=logging.INFO)
    result = run_eval("day1")
    RESULTS_PATH.write_text(json.dumps(result, indent=2, default=str))
    print(f"wrote {RESULTS_PATH} ({RESULTS_PATH.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
