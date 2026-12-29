"""data/generator.py — reads a scenario YAML (see data/scenarios/day1.yaml) and
builds deterministic lists of the frozen Pydantic models from shared/models.py:
list[RawFrame], list[TelemetryPoint], list[GroundTruth].

The YAML's frame order is preserved AS-IS (including the deliberately
out-of-order frame and the deliberately-missing seq value) -- re-ordering is
data/simulator.py's job, not this module's.

Telemetry is synthesized here (not read from the YAML): each frame gets exactly
one TelemetryPoint at the same timestamp (nearest-in-time pairing is then
trivially satisfied), with a lat/lon that interpolates along a fixed per-zone
waypoint path (plus small deterministic jitter), a battery level linearly
interpolated between the scenario's `battery_anchors` control points, a mode
taken from the most recent battery anchor at or before the frame's ts, and a
heading computed as the bearing from the previous frame's position to this
frame's position.

Per-frame telemetry override (FIX-4, additive): a frame entry in the scenario
YAML may optionally carry a `telemetry_override` mapping, e.g.:
    - seq: 106
      ts: "..."
      description: "..."
      zone_id: main_gate
      telemetry_override: { alt_m: 65.0 }
Today the only supported key is `alt_m`, which replaces that ONE frame's
randomly-synthesized altitude (normally ~35-55 m, never > 60 m by design — see
`core/fusion.py`'s `ALTITUDE_THRESHOLD_M`) with the given fixed value, so a
specific scenario frame can genuinely exceed the fusion altitude-confidence
threshold (e.g. to model a drone orbiting high above a gate in heavy rain).
This is purely additive: a frame with no `telemetry_override` key is byte-
identical to before, and every field other than `alt_m` is untouched.
"""
from __future__ import annotations

import math
import random
from datetime import datetime
from pathlib import Path

import yaml

from shared.models import GroundTruth, ObjectClass, RawFrame, TelemetryPoint

SEED = 20261228  # fixed/deterministic seed -> reproducible jitter run to run

# Fictitious site coordinates (Bengaluru-area, Asia/Kolkata) -- illustrative only,
# per SPEC.md §6 "Assumptions: Site ... illustrative, not a real property."
ZONE_COORDS: dict[str, tuple[float, float]] = {
    "dock": (12.9716, 77.5946),
    "main_gate": (12.9720, 77.5950),
    "garage": (12.9712, 77.5951),
    "parking": (12.9718, 77.5955),
    "loading_dock": (12.9709, 77.5940),
    "perimeter_east": (12.9716, 77.5970),
    "warehouse": (12.9705, 77.5945),
    "storage": (12.9702, 77.5952),
}

DEFAULT_SCENARIO = Path(__file__).parent / "scenarios" / "day1.yaml"


def _load_yaml(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _bearing_deg(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Bearing in degrees [0, 360) from point a to point b (equirectangular approx,
    fine for a small site)."""
    lat1, lon1 = math.radians(a[0]), math.radians(a[1])
    lat2, lon2 = math.radians(b[0]), math.radians(b[1])
    dlon = lon2 - lon1
    x = math.sin(dlon) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    brng = math.degrees(math.atan2(x, y))
    return (brng + 360.0) % 360.0


def _interp_battery(ts: datetime, anchors: list[tuple[datetime, float, str]]) -> tuple[float, str]:
    """Linearly interpolate battery_pct between the two anchors bracketing ts;
    clamp at the ends. mode = the mode of the latest anchor at or before ts
    (falls back to the first anchor's mode if ts precedes every anchor)."""
    if ts <= anchors[0][0]:
        return anchors[0][1], anchors[0][2]
    if ts >= anchors[-1][0]:
        return anchors[-1][1], anchors[-1][2]
    mode = anchors[0][2]
    for i in range(len(anchors) - 1):
        t0, b0, m0 = anchors[i]
        t1, b1, m1 = anchors[i + 1]
        if t0 <= ts:
            mode = m0
        if t0 <= ts <= t1:
            span = (t1 - t0).total_seconds()
            if span <= 0:
                return b0, mode
            frac = (ts - t0).total_seconds() / span
            return b0 + (b1 - b0) * frac, mode
    return anchors[-1][1], anchors[-1][2]


def load_scenario(path: str | Path = DEFAULT_SCENARIO) -> tuple[list[RawFrame], list[TelemetryPoint], list[GroundTruth]]:
    """Deterministically parse the scenario YAML into RawFrame/TelemetryPoint/
    GroundTruth lists. File order of `frames` is preserved verbatim."""
    path = Path(path)
    raw = _load_yaml(path)
    mission_id = raw["mission_id"]

    battery_anchors: list[tuple[datetime, float, str]] = sorted(
        (
            (datetime.fromisoformat(a["ts"]), float(a["battery_pct"]), a["mode"])
            for a in raw.get("battery_anchors", [])
        ),
        key=lambda a: a[0],
    )
    if not battery_anchors:
        battery_anchors = [(datetime.fromisoformat("2000-01-01T00:00:00+00:00"), 100.0, "patrol")]

    rng = random.Random(SEED)

    frames: list[RawFrame] = []
    telemetry: list[TelemetryPoint] = []
    ground_truth: list[GroundTruth] = []

    prev_pos: tuple[float, float] | None = None
    prev_heading = 0.0

    for fr in raw["frames"]:
        seq = int(fr["seq"])
        frame_id = f"F-{seq:06d}"
        frame_ts = datetime.fromisoformat(fr["ts"])
        description = fr["description"]
        zone_id = fr.get("zone_id")

        frames.append(
            RawFrame(
                frame_id=frame_id,
                seq=seq,
                ts=frame_ts,
                mission_id=mission_id,
                description=description,
            )
        )

        base = ZONE_COORDS.get(zone_id, ZONE_COORDS["dock"])
        jitter_lat = (rng.random() - 0.5) * 0.0004
        jitter_lon = (rng.random() - 0.5) * 0.0004
        pos = (base[0] + jitter_lat, base[1] + jitter_lon)

        battery_pct, mode = _interp_battery(frame_ts, battery_anchors)
        alt_m = 0.0 if mode == "docked" else round(35.0 + rng.random() * 20.0, 1)
        telemetry_override = fr.get("telemetry_override") or {}
        if "alt_m" in telemetry_override:
            alt_m = float(telemetry_override["alt_m"])

        if prev_pos is not None and prev_pos != pos:
            heading = _bearing_deg(prev_pos, pos)
        else:
            heading = prev_heading
        prev_pos, prev_heading = pos, heading

        telemetry.append(
            TelemetryPoint(
                telemetry_id=f"T-{seq:06d}",
                mission_id=mission_id,
                ts=frame_ts,
                lat=round(pos[0], 6),
                lon=round(pos[1], 6),
                alt_m=alt_m,
                heading_deg=round(heading, 1),
                battery_pct=round(battery_pct, 1),
                zone_id=zone_id,
                mode=mode,
            )
        )

    for gt in raw.get("ground_truth", []):
        seq = int(gt["frame_seq"])
        frame_id = f"F-{seq:06d}"
        expected_classes = [ObjectClass(c) for c in gt.get("expected_classes", [])]
        ground_truth.append(
            GroundTruth(
                frame_id=frame_id,
                expected_classes=expected_classes,
                expected_alert_rule=gt.get("expected_alert_rule"),
                expected_entity=gt.get("expected_entity"),
            )
        )

    return frames, telemetry, ground_truth
