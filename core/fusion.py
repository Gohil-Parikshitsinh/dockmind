"""core/fusion.py — telemetry fusion (P3-1).

Combines a parsed `RawFrame` + its `Detection`s with the drone's telemetry
stream into a single indexable `Frame` (shared/models.py).

Responsibilities:
  * Attach the nearest-in-time `TelemetryPoint` to the frame (max gap 10 s).
  * Resolve each detection's `zone_id`: keep the parser's own zone if present,
    else fall back to the matched telemetry point's `zone_id` (the zone under
    the drone). The `Frame.zone_id` itself is resolved the same way, using the
    first detection's resolved zone if any, else the telemetry zone.
  * Adjust each detection's `confidence` for drone-side uncertainty factors
    (altitude, battery, missing telemetry) and clamp to [0, 1].

"No telemetry match" flag: `shared/models.py`'s `Frame` has no dedicated
boolean flag field for this (SCHEMA.md is frozen), so the "missing telemetry"
condition is surfaced via `Frame.telemetry_id is None` -- callers (pipeline,
rules engine, dashboard) treat `telemetry_id is None` as the flag. It is also
why confidence drops by the "telemetry missing" factor below: the confidence
value itself carries the uncertainty forward into alerting/review routing.
"""
from __future__ import annotations

from shared.models import Detection, Frame, RawFrame, TelemetryPoint

# Max allowed gap, in seconds, between a frame's timestamp and a telemetry
# point's timestamp for the two to be considered "matched".
MAX_TELEMETRY_GAP_S = 10.0

# Confidence adjustment factors (SCHEMA.md / phases/PHASE_3_CORE.md P3-1).
ALTITUDE_THRESHOLD_M = 60.0
ALTITUDE_FACTOR = 0.85          # applied when matched telemetry alt_m > 60
BATTERY_THRESHOLD_PCT = 20.0
BATTERY_FACTOR = 0.9            # applied when matched telemetry battery_pct < 20
TELEMETRY_MISSING_FACTOR = 0.8  # applied when no telemetry point is within the max gap


def _nearest_telemetry(ts, telemetry: list[TelemetryPoint]) -> TelemetryPoint | None:
    """Return the telemetry point whose `ts` is closest to `ts`, or None if
    `telemetry` is empty. Ties are broken by list order (first wins), which is
    stable because `min()` keeps the first minimal element."""
    if not telemetry:
        return None
    return min(telemetry, key=lambda tp: abs((tp.ts - ts).total_seconds()))


def fuse(frame: RawFrame, detections: list[Detection], telemetry: list[TelemetryPoint]) -> Frame:
    """Fuse a `RawFrame` + its parsed `Detection`s with the telemetry stream
    into an indexable `Frame`.

    Telemetry matching: the nearest `TelemetryPoint` by absolute `ts` gap is
    selected from `telemetry`. If the nearest point is still more than
    `MAX_TELEMETRY_GAP_S` (10 s) away -- or `telemetry` is empty -- no match is
    made: `Frame.telemetry_id` is `None`. Callers treat `telemetry_id is None`
    as the "telemetry missing" flag (see module docstring); there is no
    separate boolean field since `Frame` in shared/models.py is frozen.

    Zone resolution: a detection keeps its own `zone_id` if the parser found
    one. Otherwise it falls back to the matched telemetry point's `zone_id`
    (the zone the drone itself was over). `Frame.zone_id` is resolved the same
    way using the first detection's resolved zone (if any detections exist),
    else falling back directly to the telemetry zone.

    Confidence adjustment: each detection's `confidence` is multiplied, in
    this fixed order, by every factor that applies (multiplicative, so two or
    three factors compound):
      1. altitude > 60 m at the matched telemetry point -> x0.85
      2. battery < 20% at the matched telemetry point -> x0.9
      3. no telemetry match within the 10 s gap -> x0.8
    (Factors 1 and 2 only apply when a telemetry point was matched; factor 3
    only applies when none was.) The result is clamped to [0, 1].

    Never raises on well-formed inputs; `detections`/`telemetry` may be empty.
    """
    matched = _nearest_telemetry(frame.ts, telemetry)
    if matched is not None:
        gap_s = abs((matched.ts - frame.ts).total_seconds())
        if gap_s > MAX_TELEMETRY_GAP_S:
            matched = None

    telemetry_id = matched.telemetry_id if matched is not None else None
    telemetry_zone = matched.zone_id if matched is not None else None

    fused_detections: list[Detection] = []
    for det in detections:
        resolved_zone = det.zone_id if det.zone_id is not None else telemetry_zone

        confidence = det.confidence
        if matched is not None:
            if matched.alt_m > ALTITUDE_THRESHOLD_M:
                confidence *= ALTITUDE_FACTOR
            if matched.battery_pct < BATTERY_THRESHOLD_PCT:
                confidence *= BATTERY_FACTOR
        else:
            confidence *= TELEMETRY_MISSING_FACTOR
        confidence = max(0.0, min(1.0, confidence))

        fused_detections.append(det.model_copy(update={"zone_id": resolved_zone, "confidence": confidence}))

    if fused_detections:
        frame_zone = fused_detections[0].zone_id
    else:
        frame_zone = telemetry_zone

    return Frame(
        frame_id=frame.frame_id,
        seq=frame.seq,
        ts=frame.ts,
        mission_id=frame.mission_id,
        description=frame.description,
        source=frame.source,
        zone_id=frame_zone,
        telemetry_id=telemetry_id,
        detections=fused_detections,
    )
