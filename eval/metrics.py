"""eval/metrics.py — P6-1 metrics harness: pure, read-only functions computing
every eval/results.json metric from a built SQLite index + a scenario's
`GroundTruth` rows (loaded via `data.generator.load_scenario()`).

Every function here only *reads* the DB (through `data/index.py`'s existing
query functions — `get_frame`, `query_frames`, `list_alerts`, `list_entities`,
`list_logs`, `get_entity` — never raw SQL) and the scenario's already-parsed
`RawFrame`/`GroundTruth` lists. Nothing here writes to the DB or the scenario
file. Every return value is a plain, JSON-serialisable dict so `eval/run_eval.py`
can just `json.dumps()` the combined result and `api/routes.py`'s
`GET /api/metrics` can pass it straight through.

IMPORTANT — entity re-ID metric design (see module docstring further down in
`entity_reid_accuracy()` for the full rationale, this is the short version):
`GroundTruth.expected_entity` labels (e.g. "VEH-001") are scenario-author
shorthand for "these frames are the same real-world vehicle" — they are NOT
literal predictions of the pipeline's own sequential entity ids (the real
pipeline may assign e.g. "VEH-012" to those same frames, because other
vehicles were created earlier in the day-wide replay). This metric therefore
groups ground-truth rows by their shared non-null label and checks that all
frames in a group were in fact assigned the SAME real `entity_id` by the
pipeline — a group-consistency check, never a literal string comparison
against `expected_entity`.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import datetime

from data.index import get_frame, list_alerts, list_entities
from shared.models import GroundTruth


# ---------------------------------------------------------------------------
# Detection precision / recall per class
# ---------------------------------------------------------------------------
def detection_metrics(conn: sqlite3.Connection, ground_truth: list[GroundTruth]) -> dict:
    """Detection precision/recall, overall and per `ObjectClass`.

    For each `GroundTruth` row, the expected classes (a multiset — usually 0
    or 1 items in `day1.yaml`, but handled generically for any count) are
    compared against the real `Detection.cls` values persisted for that frame
    (read back via `get_frame()`). Per class `c`, across every frame:
      * `tp_c += min(expected_count_c, actual_count_c)`
      * `fp_c += max(0, actual_count_c - expected_count_c)`   (extra/wrong detections)
      * `fn_c += max(0, expected_count_c - actual_count_c)`   (missed detections)
    `precision_c = tp_c / (tp_c + fp_c)` (`None` if that class was never
    actually detected AND never expected — no evidence either way).
    `recall_c = tp_c / (tp_c + fn_c)` (`None` if that class was never expected
    at all).

    Frame with 0 expected classes (a "log only, no object" ground-truth row,
    e.g. `day1.yaml` frame_seq 2's "Nothing notable observed...") vs 0 actual
    detections: this is a true negative for every class and contributes
    nothing to any class's tp/fp/fn — it is correctly "no signal", not scored
    as a miss. If the frame instead has 0 expected classes but N>0 actual
    detections, each of those N becomes a false positive for its own class
    (precision penalty, no recall impact). If the frame has M>0 expected
    classes but 0 actual detections, each of those M becomes a false negative
    (recall penalty, no precision impact).

    Returns `{"overall": {"precision":, "recall":, "tp":, "fp":, "fn":},
    "per_class": {cls: {"precision":, "recall":, "tp":, "fp":, "fn":}, ...}}`.
    """
    tp: dict[str, int] = defaultdict(int)
    fp: dict[str, int] = defaultdict(int)
    fn: dict[str, int] = defaultdict(int)

    for gt in ground_truth:
        expected_counts: dict[str, int] = defaultdict(int)
        for c in gt.expected_classes:
            expected_counts[c.value if hasattr(c, "value") else c] += 1

        actual_counts: dict[str, int] = defaultdict(int)
        frame = get_frame(conn, gt.frame_id)
        if frame is not None:
            for det in frame["detections"]:
                actual_counts[det["cls"]] += 1

        classes = set(expected_counts) | set(actual_counts)
        for c in classes:
            exp_n = expected_counts.get(c, 0)
            act_n = actual_counts.get(c, 0)
            tp[c] += min(exp_n, act_n)
            fp[c] += max(0, act_n - exp_n)
            fn[c] += max(0, exp_n - act_n)

    per_class = {}
    for c in sorted(set(tp) | set(fp) | set(fn)):
        c_tp, c_fp, c_fn = tp[c], fp[c], fn[c]
        per_class[c] = {
            "tp": c_tp,
            "fp": c_fp,
            "fn": c_fn,
            "precision": (c_tp / (c_tp + c_fp)) if (c_tp + c_fp) > 0 else None,
            "recall": (c_tp / (c_tp + c_fn)) if (c_tp + c_fn) > 0 else None,
        }

    total_tp, total_fp, total_fn = sum(tp.values()), sum(fp.values()), sum(fn.values())
    overall = {
        "tp": total_tp,
        "fp": total_fp,
        "fn": total_fn,
        "precision": (total_tp / (total_tp + total_fp)) if (total_tp + total_fp) > 0 else None,
        "recall": (total_tp / (total_tp + total_fn)) if (total_tp + total_fn) > 0 else None,
    }
    return {"overall": overall, "per_class": per_class}


# ---------------------------------------------------------------------------
# Alert precision / recall vs expected alerts + false alarms/hour
# ---------------------------------------------------------------------------
def alert_metrics(
    conn: sqlite3.Connection,
    ground_truth: list[GroundTruth],
    frames: list,
) -> dict:
    """Alert precision/recall against `GroundTruth.expected_alert_rule`, plus
    false alarms per simulated hour.

    Ground truth: every `GroundTruth` row with a non-null `expected_alert_rule`
    is one expectation "rule `R` should fire citing frame `F` as evidence".

    Real alerts: read via `list_alerts()`; an alert "covers" expectation
    (`R`, `F`) iff `alert.rule_id == R` and `F in alert.evidence_frames`.

    * **Recall** = (number of GT expectations covered by at least one real
      alert) / (total GT expectations). `None` if there are zero GT
      expectations (nothing to recall) — this is a real, documented
      limitation: `data/scenarios/day1.yaml`'s current `ground_truth` section
      has zero non-null `expected_alert_rule` rows, so recall is `None` for
      that scenario even though the pipeline demonstrably fires every
      SPEC.md §4 alert (see `tests/test_core_scenario.py`) — the gap is in
      the ground-truth *labels*, not the pipeline.
    * **Precision** = (number of real alerts that cover at least one GT
      expectation) / (total real alerts raised). `None` if zero alerts were
      raised.
    * **False alarms per simulated hour** = (number of real alerts that cover
      ZERO GT expectations) / (scenario's total simulated duration in hours,
      from `min(ts)`..`max(ts)` across `frames`). An alert with no
      `evidence_frames` at all counts as a false alarm (it cannot cover any
      expectation). Duration is computed from the scenario's own frames, not
      wall-clock, per the phase brief ("per simulated hour").

    Returns `{"precision":, "recall":, "false_alarms_per_hour":,
    "alerts_total":, "false_alarms_total":, "expectations_total":,
    "expectations_covered":, "simulated_hours":}`.
    """
    expectations = [
        (gt.expected_alert_rule, gt.frame_id) for gt in ground_truth if gt.expected_alert_rule is not None
    ]
    alerts = list_alerts(conn)

    covered = 0
    for rule_id, frame_id in expectations:
        if any(a["rule_id"] == rule_id and frame_id in a["evidence_frames"] for a in alerts):
            covered += 1

    def _alert_covers_any_expectation(alert: dict) -> bool:
        return any(
            alert["rule_id"] == rule_id and frame_id in alert["evidence_frames"]
            for rule_id, frame_id in expectations
        )

    covering_alerts = sum(1 for a in alerts if _alert_covers_any_expectation(a))
    false_alarms = len(alerts) - covering_alerts

    if frames:
        tss = [f.ts for f in frames]
        simulated_hours = (max(tss) - min(tss)).total_seconds() / 3600.0
    else:
        simulated_hours = 0.0

    return {
        "precision": (covering_alerts / len(alerts)) if alerts else None,
        "recall": (covered / len(expectations)) if expectations else None,
        "false_alarms_per_hour": (false_alarms / simulated_hours) if simulated_hours > 0 else None,
        "alerts_total": len(alerts),
        "false_alarms_total": false_alarms,
        "expectations_total": len(expectations),
        "expectations_covered": covered,
        "simulated_hours": simulated_hours,
    }


# ---------------------------------------------------------------------------
# Entity re-ID accuracy — group-consistency, NOT literal string match
# ---------------------------------------------------------------------------
def entity_reid_accuracy(conn: sqlite3.Connection, ground_truth: list[GroundTruth]) -> dict:
    """Entity re-ID accuracy, using the GROUP-CONSISTENCY algorithm (see module
    docstring and the FIX-2 design note that motivated it — NOT literal string
    equality against `expected_entity`).

    Algorithm:
      1. Group every `GroundTruth` row with a non-null `expected_entity` label
         by that label — rows sharing a label are scenario-author shorthand
         for "these frames are the same real-world entity".
      2. For each group, read back (via `get_frame()`) the real `entity_id`(s)
         the pipeline actually assigned to that frame's detection(s) —
         `Detection.entity_id`, persisted by `core/pipeline.py` per FIX-2.
         A frame contributes its detections' non-null `entity_id`s (usually
         exactly one, since `data/parser.py` emits 0 or 1 detection/frame
         today; a frame with 0 or >1 distinct non-null ids is recorded as
         "ambiguous" and excluded from the consistency check rather than
         silently guessed at).
      3. A group is **consistent** iff every one of its unambiguous frames
         resolved to the SAME single real `entity_id` (and at least one frame
         resolved to *some* entity_id — an all-ambiguous group cannot be
         judged consistent).
      4. **Accuracy** = (consistent groups) / (total groups with >=1
         unambiguous frame).
      5. **Over-merging check**: separately, collect each consistent group's
         single resolved `entity_id`; if two DIFFERENT `expected_entity`
         labels resolve to the same real `entity_id`, that is also a re-ID
         error (the pipeline wrongly merged two distinct real-world entities)
         — counted in `merge_errors` and NOT counted as a consistent group
         for either label.

    Returns `{"accuracy":, "groups_total":, "groups_consistent":,
    "merge_errors":, "groups_ambiguous":, "details": {label: {...}, ...}}`.
    """
    groups: dict[str, list[str]] = defaultdict(list)  # label -> [frame_id, ...]
    for gt in ground_truth:
        if gt.expected_entity is not None:
            groups[gt.expected_entity].append(gt.frame_id)

    details: dict[str, dict] = {}
    resolved_entity_by_label: dict[str, str] = {}
    ambiguous_count = 0

    for label, frame_ids in groups.items():
        entity_ids_per_frame: list[set[str]] = []
        for fid in frame_ids:
            frame = get_frame(conn, fid)
            ids = set()
            if frame is not None:
                ids = {d["entity_id"] for d in frame["detections"] if d["entity_id"]}
            entity_ids_per_frame.append(ids)

        unambiguous = [ids for ids in entity_ids_per_frame if len(ids) == 1]
        is_ambiguous_group = len(unambiguous) == 0
        unique_ids = {next(iter(ids)) for ids in unambiguous}
        consistent = len(unique_ids) == 1

        if is_ambiguous_group:
            ambiguous_count += 1
        details[label] = {
            "frame_ids": frame_ids,
            "resolved_entity_ids": sorted(unique_ids),
            "consistent": consistent and not is_ambiguous_group,
        }
        if consistent and not is_ambiguous_group:
            resolved_entity_by_label[label] = next(iter(unique_ids))

    # Over-merging: two different labels resolving to the same entity_id.
    entity_to_labels: dict[str, list[str]] = defaultdict(list)
    for label, eid in resolved_entity_by_label.items():
        entity_to_labels[eid].append(label)
    merged_labels = {label for labels in entity_to_labels.values() if len(labels) > 1 for label in labels}
    merge_errors = sum(1 for labels in entity_to_labels.values() if len(labels) > 1)

    groups_consistent = sum(
        1 for label, d in details.items() if d["consistent"] and label not in merged_labels
    )
    for label in merged_labels:
        details[label]["consistent"] = False

    judged_groups = len(groups) - ambiguous_count
    accuracy = (groups_consistent / judged_groups) if judged_groups > 0 else None

    return {
        "accuracy": accuracy,
        "groups_total": len(groups),
        "groups_consistent": groups_consistent,
        "groups_ambiguous": ambiguous_count,
        "merge_errors": merge_errors,
        "details": details,
    }


# ---------------------------------------------------------------------------
# Simulated time-to-alert (p50/p95) + wall-clock processing ms/frame
# ---------------------------------------------------------------------------
def _percentile(values: list[float], pct: float) -> float | None:
    """Linear-interpolation percentile (numpy `"linear"` method), `pct` in
    [0, 100]. Returns `None` for an empty input. Deterministic, dependency-free
    (no numpy import needed for one small list)."""
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    rank = (pct / 100.0) * (len(s) - 1)
    lo = int(rank)
    hi = min(lo + 1, len(s) - 1)
    frac = rank - lo
    return s[lo] + (s[hi] - s[lo]) * frac


def time_to_alert_stats(conn: sqlite3.Connection) -> dict:
    """Simulated time-to-alert p50/p95 (seconds), across every real alert.

    For each alert (via `list_alerts()`), the "triggering frame" is the
    EARLIEST frame in its `evidence_frames` list by `ts` (read back via
    `get_frame()`; `evidence_frames` is not guaranteed sorted by `ts` for an
    escalated/cooldown-merged alert, whose list can accumulate across many
    occurrences — see `core/rules_engine.py`). `time_to_alert` =
    `alert.ts - triggering_frame.ts`, in seconds (simulated clock, never
    wall-clock — see `core/pipeline.py`'s "Clock source" note). An alert with
    an empty `evidence_frames` list, or whose evidence frames are not found in
    the index, is skipped (logged in `skipped`) rather than guessed at.

    Returns `{"p50_s":, "p95_s":, "n":, "skipped":}`."""
    deltas: list[float] = []
    skipped = 0
    for alert in list_alerts(conn):
        frame_tss = []
        for fid in alert["evidence_frames"]:
            frame = get_frame(conn, fid)
            if frame is not None:
                frame_tss.append(datetime.fromisoformat(frame["ts"]))
        if not frame_tss:
            skipped += 1
            continue
        trigger_ts = min(frame_tss)
        alert_ts = datetime.fromisoformat(alert["ts"])
        deltas.append((alert_ts - trigger_ts).total_seconds())

    return {
        "p50_s": _percentile(deltas, 50),
        "p95_s": _percentile(deltas, 95),
        "n": len(deltas),
        "skipped": skipped,
    }


def processing_speed(elapsed_s: float, frame_count: int) -> dict:
    """Wall-clock processing speed of the harness itself: `elapsed_s` is a
    real `time.perf_counter()` duration measured by the caller around its own
    `run_scenario()` call (this function does no timing itself — it is pure
    arithmetic so it stays trivially testable). Returns
    `{"ms_per_frame":, "frame_count":, "elapsed_s":}` — `ms_per_frame` is
    `None` if `frame_count` is 0."""
    ms_per_frame = (elapsed_s * 1000.0 / frame_count) if frame_count > 0 else None
    return {"ms_per_frame": ms_per_frame, "frame_count": frame_count, "elapsed_s": elapsed_s}


# ---------------------------------------------------------------------------
# Counts
# ---------------------------------------------------------------------------
def counts(conn: sqlite3.Connection, frame_count: int) -> dict:
    """Plain counts: total frames (`frame_count`, passed in by the caller —
    `len(ordered_frames)` from the scenario, since `data/index.py` has no
    dedicated "count frames" query and this module never writes raw SQL),
    total entities, alerts by severity, and `needs_review` alert count.

    Returns `{"frames":, "entities":, "alerts_by_severity": {sev: n, ...},
    "needs_review":}`."""
    entities = list_entities(conn)
    alerts = list_alerts(conn)

    by_severity: dict[str, int] = defaultdict(int)
    for a in alerts:
        by_severity[a["severity"]] += 1

    needs_review = sum(1 for a in alerts if a["status"] == "needs_review")

    return {
        "frames": frame_count,
        "entities": len(entities),
        "alerts_total": len(alerts),
        "alerts_by_severity": dict(by_severity),
        "needs_review": needs_review,
    }
