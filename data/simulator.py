"""data/simulator.py — replays generated frames + telemetry onto an
asyncio.Queue, respecting relative timing but compressed by a `speed`
multiplier (speed=60 -> 1 simulated hour passes in 1 real minute).

Hardening (ARCHITECTURE.md §8):
  * Frames and telemetry are always re-sorted by `ts` before replay, so a
    deliberately out-of-order item in the source data ends up emitted in the
    right order regardless of its physical position in the scenario file.
  * A gap in `seq` (a deliberately missing frame) is tolerated with no special
    handling: it is simply a gap in the numbering, nothing to detect or fix,
    and replay continues normally.

Queue item shape: ("frame", RawFrame) | ("telemetry", TelemetryPoint), emitted
in merged ts order (ties broken telemetry-before-frame, then by seq/telemetry_id)
so a frame's paired telemetry point is never emitted after it.
"""
from __future__ import annotations

import asyncio
from typing import Iterable

from shared.models import RawFrame, TelemetryPoint

QueueItem = tuple[str, RawFrame | TelemetryPoint]


def _sort_key_frame(f: RawFrame):
    return (f.ts, 0, f.seq)


def _sort_key_telemetry(t: TelemetryPoint):
    return (t.ts, -1, t.telemetry_id)  # telemetry sorts just before a same-ts frame


def merge_sorted(frames: Iterable[RawFrame], telemetry: Iterable[TelemetryPoint]) -> list[QueueItem]:
    """Return a single ts-ordered list of ("frame"|"telemetry", obj) tuples.
    This is the one place replay order is decided; both simulate_async() and
    replay_all() go through it so their output order is identical."""
    items: list[QueueItem] = []
    items += [("telemetry", t) for t in telemetry]
    items += [("frame", f) for f in frames]

    def key(item: QueueItem):
        kind, obj = item
        if kind == "frame":
            return _sort_key_frame(obj)
        return _sort_key_telemetry(obj)

    items.sort(key=key)
    return items


def replay_all(frames: Iterable[RawFrame], telemetry: Iterable[TelemetryPoint]) -> list[QueueItem]:
    """Synchronous, instant "replay": returns the full ts-ordered item list with
    no delays at all. Use this in tests instead of sleeping through
    simulate_async()."""
    return merge_sorted(frames, telemetry)


async def simulate_async(
    frames: Iterable[RawFrame],
    telemetry: Iterable[TelemetryPoint],
    queue: asyncio.Queue,
    speed: float = 60.0,
) -> None:
    """Replay frames+telemetry onto `queue` in ts order, sleeping between items
    for (delta_seconds / speed) real seconds. speed<=0 means "no delay at all"
    (fast/synchronous-for-tests mode, equivalent to replay_all() but async)."""
    items = merge_sorted(frames, telemetry)
    if not items:
        return

    prev_ts = items[0][1].ts
    for kind, obj in items:
        if speed and speed > 0:
            delta = (obj.ts - prev_ts).total_seconds()
            if delta > 0:
                await asyncio.sleep(delta / speed)
        prev_ts = obj.ts
        await queue.put((kind, obj))
