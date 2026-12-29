"""tests/test_e2e_day1.py — P6-3 end-to-end test.

Drives the REAL FastAPI app (`api/main.py`) through `fastapi.testclient.
TestClient`, from a fresh/empty `DOCKMIND_DB_PATH`, and confirms every
SPEC.md §4 demo-scenario fact is reachable THROUGH THE REAL `/api/*` HTTP
surface — not just the DB directly, which `tests/test_core_scenario.py`
(P3-6) already proves at the pipeline level. This file never imports
`core.pipeline`/`data.index` to read results; every assertion reads an
`httpx`/`TestClient` JSON response.

Fixture scope: MODULE-scoped, same rationale as `tests/test_core_scenario.
py`'s own module-scoped fixture — the day1 pipeline run (now driven via the
app's own startup-seed lifespan, see `api/main.py`) is deterministic and
every endpoint this file hits is read-only, so one shared `TestClient`
serves every test function below. `with TestClient(app) as c:` is required
(not bare `TestClient(app)`) for the lifespan startup seed to actually run —
same note as `tests/test_api_endpoints.py`.

Frame ids / exact message/zone/severity values below were read directly out
of `data/scenarios/day1.yaml`'s `ground_truth` section and cross-checked
against the already-shipped, already-reviewed `tests/test_core_scenario.py`
(P3-6) assertions for the SAME real pipeline run — never guessed.

Honesty note (same spirit as the DATA-1/P6-2 precedent already logged
tonight): SPEC.md §4's own table names "person down" and "telemetry loss" as
emergency scenarios to cover, and `core/rules/safety.yaml` does define both
a `person_down` rule (`when.activity: lying`) and a `telemetry_loss` rule
(`telemetry.gap_gt_s: 60`) — but `data/scenarios/day1.yaml` contains NO frame
with `activity: lying` anywhere in its text (no description implies a person
lying down), and `data/generator.py` emits exactly one `TelemetryPoint` per
frame at that frame's own `ts` (never a dropped/delayed telemetry point), so
the nearest-telemetry gap `core/pipeline.py` feeds the rules engine is
always ~0s — `telemetry_loss`'s `gap_gt_s: 60` condition is never satisfied.
Confirmed below by two explicit tests asserting zero alerts for each rule_id
in the real `day1` run (not asserting silence by omission) — this is a
scenario-DATA gap, not a pipeline bug: both rules are real, tested rule
definitions (see `tests/test_core_rules_engine.py` if present) that simply
have no day1.yaml frame to trigger them.
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from api.main import app


# ---------------------------------------------------------------------------
# Fixture: one shared TestClient (and therefore one shared day1 run, via the
# app's own startup-seed lifespan) for the whole module.
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def api_client(tmp_path_factory):
    db_path = tmp_path_factory.mktemp("e2e_day1") / "test.db"
    prior = os.environ.get("DOCKMIND_DB_PATH")
    os.environ["DOCKMIND_DB_PATH"] = str(db_path)
    try:
        with TestClient(app) as c:
            yield c
    finally:
        if prior is None:
            os.environ.pop("DOCKMIND_DB_PATH", None)
        else:
            os.environ["DOCKMIND_DB_PATH"] = prior


# ---------------------------------------------------------------------------
# Small local helpers (API-response shaped, never touch the DB directly)
# ---------------------------------------------------------------------------
def _alerts(client, **params) -> list[dict]:
    resp = client.get("/api/alerts", params=params)
    assert resp.status_code == 200
    return resp.json()


def _alerts_for_rule(client, rule_id: str) -> list[dict]:
    return [a for a in _alerts(client) if a["rule_id"] == rule_id]


def _alerts_citing_frame(client, frame_id: str, rule_id: str | None = None) -> list[dict]:
    """Alerts whose `evidence_frames` includes `frame_id`, optionally also
    filtered by `rule_id`. `low_battery_away_from_dock` is a frame/telemetry-
    only rule whose `dedup_key` includes `zone_id` (SCHEMA.md: `dedup_key =
    f"{rule_id}|{entity_id}|{zone_id}"`), and the drone passes through
    several different zones while its battery is low (19:40-20:15), so it
    fires as SEVERAL separate per-zone alerts over the whole day, not one —
    filtering by a specific evidence frame (as `tests/test_core_scenario.py`
    already does at the pipeline level) is the correct way to isolate "the
    one alert this specific SPEC.md §4 row's frame produced"."""
    return [
        a
        for a in _alerts(client)
        if frame_id in a["evidence_frames"] and (rule_id is None or a["rule_id"] == rule_id)
    ]


def _frames(client, **params) -> list[dict]:
    resp = client.get("/api/frames", params=params)
    assert resp.status_code == 200
    return resp.json()


def _entities(client) -> list[dict]:
    resp = client.get("/api/entities")
    assert resp.status_code == 200
    return resp.json()


def _logs(client) -> list[dict]:
    resp = client.get("/api/logs")
    assert resp.status_code == 200
    return resp.json()


def _logs_for_frame(client, frame_id: str) -> list[dict]:
    return [l for l in _logs(client) if l["frame_id"] == frame_id]


# ---------------------------------------------------------------------------
# Startup seed sanity (this is the "fresh DB -> run_scenario -> real API"
# acceptance criterion in one assertion before the per-row checks below).
# ---------------------------------------------------------------------------
def test_startup_seed_populates_every_endpoint(api_client):
    assert len(_frames(api_client)) == 150  # day1.yaml: 151 seqs, seq 71 missing -> 150 real frames
    assert len(_alerts(api_client)) > 0
    assert len(_entities(api_client)) > 0
    assert len(_logs(api_client)) > 0


# ---------------------------------------------------------------------------
# GET /api/frames — nested detections, queryable by object class.
# ---------------------------------------------------------------------------
def test_frames_endpoint_returns_nested_detections_shape(api_client):
    frames = _frames(api_client, object="truck")
    assert len(frames) == 2  # F150 seen at 12:00 (F-000037) and 14:05 (F-000052)
    ids = {f["frame_id"] for f in frames}
    assert ids == {"F-000037", "F-000052"}
    for f in frames:
        assert "detections" in f
        assert any(d["cls"] == "truck" for d in f["detections"])


def test_frames_endpoint_zone_filter(api_client):
    frames = _frames(api_client, zone="warehouse")
    assert all(f["zone_id"] == "warehouse" for f in frames)
    assert len(frames) > 0


# ---------------------------------------------------------------------------
# GET /api/alerts — SPEC.md §4 rows, with correct severities, via the API.
# ---------------------------------------------------------------------------
def test_alerts_repeat_vehicle_info(api_client):
    hits = _alerts_for_rule(api_client, "repeat_vehicle")
    assert len(hits) == 1
    alert = hits[0]
    assert alert["severity"] == "info"
    assert alert["category"] == "security"
    assert alert["message"] == "Blue Ford F150 seen again at main gate (2nd visit today), 14:05."
    assert "F-000052" in alert["evidence_frames"]


def test_alerts_low_battery_safety(api_client):
    # F-000093, 19:40 — SPEC.md §4 row 5's own frame (battery_anchors: 18.0% @ 19:40).
    hits = _alerts_citing_frame(api_client, "F-000093", rule_id="low_battery_away_from_dock")
    assert len(hits) == 1
    alert = hits[0]
    assert alert["category"] == "safety"
    assert alert["severity"] in ("high", "critical")
    assert alert["message"].startswith("Drone battery low (")
    # The rule itself fires repeatedly across the whole low-battery window
    # (19:40-20:15), once per distinct zone the drone passes through (see
    # `_alerts_citing_frame()` docstring) — confirmed real, not swallowed.
    assert len(_alerts_for_rule(api_client, "low_battery_away_from_dock")) >= 1


def test_alerts_loitering_single_escalating_critical(api_client):
    hits = _alerts_for_rule(api_client, "loitering_night")
    assert len(hits) == 1  # escalates in place, never duplicated — same real behaviour P3-6 proved at DB level
    alert = hits[0]
    assert alert["category"] == "security"
    assert alert["zone_id"] == "main_gate"
    assert alert["severity"] == "critical"
    assert alert["occurrences"] >= 3
    assert alert["message"] == "Person loitering at main gate, 23:56."
    assert "F-000125" in alert["evidence_frames"]
    assert "F-000129" in alert["evidence_frames"]


def test_alerts_unknown_vehicle_night_medium(api_client):
    hits = _alerts_for_rule(api_client, "unknown_vehicle_night")
    assert len(hits) >= 1
    by_frame = next(a for a in hits if "F-000139" in a["evidence_frames"])
    assert by_frame["severity"] == "medium"
    assert by_frame["zone_id"] == "loading_dock"
    assert by_frame["message"] == "Unknown vehicle at loading dock, 01:30."


def test_alerts_restricted_zone_intrusion_critical(api_client):
    hits = _alerts_for_rule(api_client, "restricted_zone_intrusion")
    assert len(hits) == 1
    alert = hits[0]
    assert alert["severity"] == "critical"
    assert alert["zone_id"] == "warehouse"
    assert alert["message"] == "Person inside restricted warehouse, 02:10."


def test_alerts_fire_smoke_critical_safety(api_client):
    hits = _alerts_for_rule(api_client, "fire_smoke")
    assert len(hits) == 1
    alert = hits[0]
    assert alert["category"] == "safety"
    assert alert["severity"] == "critical"
    assert alert["message"] == "Fire or smoke detected at storage area, 03:00."


def test_alerts_severity_filter_query_param(api_client):
    critical = _alerts(api_client, severity="critical")
    assert len(critical) >= 2  # restricted_zone_intrusion + fire_smoke, at minimum
    assert all(a["severity"] == "critical" for a in critical)


# ---------------------------------------------------------------------------
# GET /api/alerts/{id}/status — the approved write path, exercised end to end.
# ---------------------------------------------------------------------------
def test_post_alert_status_updates_and_is_visible_on_next_get(api_client):
    alert_id = _alerts(api_client)[0]["alert_id"]
    resp = api_client.post(f"/api/alerts/{alert_id}/status", json={"status": "ack"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "ack"
    refreshed = next(a for a in _alerts(api_client) if a["alert_id"] == alert_id)
    assert refreshed["status"] == "ack"


def test_post_alert_status_unknown_id_404(api_client):
    resp = api_client.post("/api/alerts/A-9999999/status", json={"status": "ack"})
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# GET /api/entities — re-identified F150, visit_count == 2.
# ---------------------------------------------------------------------------
def test_entities_f150_reidentified_two_visits(api_client):
    entities = _entities(api_client)
    f150 = next(e for e in entities if e["signature"] == "truck|blue|ford|f150")
    assert f150["visit_count"] == 2
    assert sorted(f150["zones"]) == ["garage", "main_gate"]
    assert f150["display_name"] == "Blue Ford F150"


# ---------------------------------------------------------------------------
# GET /api/logs — exact SCHEMA.md log-line format, via the API.
# ---------------------------------------------------------------------------
def test_logs_f150_visit1_exact_message(api_client):
    logs = _logs_for_frame(api_client, "F-000037")
    assert len(logs) == 1
    assert logs[0]["message"] == "Blue Ford F150 spotted at garage, 12:00."


def test_logs_f150_visit2_exact_message(api_client):
    logs = _logs_for_frame(api_client, "F-000052")
    assert len(logs) == 1
    assert logs[0]["message"] == "Blue Ford F150 spotted at main gate, 14:05."


def test_logs_guard_patrol_no_alert(api_client):
    """SPEC.md §4 row 1 (07:30 authorised guard patrol): logged, but no
    alert — confirmed via the real API, not inferred."""
    logs = _logs_for_frame(api_client, "F-000001")
    assert len(logs) == 1
    assert "main gate" in logs[0]["message"]
    all_alert_frames = {fid for a in _alerts(api_client) for fid in a["evidence_frames"]}
    assert "F-000001" not in all_alert_frames


# ---------------------------------------------------------------------------
# Emergency scenarios named explicitly in phases/PHASE_6_EVAL_DOCS.md P6-3:
# fire/smoke, person down, restricted intrusion, low battery, telemetry loss.
# ---------------------------------------------------------------------------
def test_emergency_fire_smoke_present(api_client):
    assert len(_alerts_for_rule(api_client, "fire_smoke")) == 1


def test_emergency_restricted_intrusion_present(api_client):
    assert len(_alerts_for_rule(api_client, "restricted_zone_intrusion")) == 1


def test_emergency_low_battery_present(api_client):
    assert len(_alerts_citing_frame(api_client, "F-000093", rule_id="low_battery_away_from_dock")) == 1


def test_emergency_person_down_data_gap_honestly_reported(api_client):
    """`person_down` (`core/rules/safety.yaml`) never fires in the real day1
    run: `data/scenarios/day1.yaml` has no frame whose description implies
    `activity: lying` for `data/parser.py` to detect. This is a scenario-DATA
    gap (see module docstring), asserted explicitly rather than silently
    omitted."""
    assert _alerts_for_rule(api_client, "person_down") == []


def test_emergency_telemetry_loss_data_gap_honestly_reported(api_client):
    """`telemetry_loss` (`core/rules/safety.yaml`, `gap_gt_s: 60`) never fires
    in the real day1 run: `data/generator.py` emits one `TelemetryPoint` per
    frame at that frame's own `ts`, so the nearest-telemetry gap the rules
    engine measures is always ~0s. This is a scenario-DATA gap (see module
    docstring), asserted explicitly rather than silently omitted."""
    assert _alerts_for_rule(api_client, "telemetry_loss") == []


# ---------------------------------------------------------------------------
# Noise cases (SPEC.md §4 row 10), confirmed through the API: handled
# correctly, no crash.
# ---------------------------------------------------------------------------
def test_noise_missing_frame_not_in_api(api_client):
    resp = api_client.get("/api/frames")
    ids = {f["frame_id"] for f in resp.json()}
    assert "F-000071" not in ids  # seq 71 never emitted in day1.yaml


def test_noise_injection_frame_no_alert_no_crash(api_client):
    """The 16:20 prompt-injection-text frame (F-000068) must appear as an
    ordinary indexed frame with no alert raised from it and no crash — the
    pipeline-level crash isolation is already proven by
    `tests/test_core_scenario.py`; this confirms the SAME frame is exposed
    correctly (present, harmless) through the real API."""
    frame_resp = api_client.get("/api/frames", params={"q": "ignore previous instructions"})
    assert frame_resp.status_code == 200
    ids = {f["frame_id"] for f in frame_resp.json()}
    assert "F-000068" in ids
    all_alert_frames = {fid for a in _alerts(api_client) for fid in a["evidence_frames"]}
    assert "F-000068" not in all_alert_frames
