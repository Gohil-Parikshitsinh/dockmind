"""Tests for data/simulator.py: out-of-order replay ordering and tolerance of
a missing-frame seq gap, without real-time sleeping."""
import asyncio
from datetime import datetime, timedelta

from data.generator import load_scenario
from data.simulator import merge_sorted, replay_all, simulate_async
from shared.models import FrameSource, RawFrame, TelemetryPoint

FRAMES, TELEMETRY, _ = load_scenario()


def test_replay_all_is_sorted_by_ts_even_though_source_is_out_of_order():
    assert [f.seq for f in FRAMES] != [f.seq for f in sorted(FRAMES, key=lambda f: f.ts)]
    items = replay_all(FRAMES, TELEMETRY)
    timestamps = [obj.ts for _, obj in items]
    assert timestamps == sorted(timestamps)


def test_replay_all_contains_every_frame_and_telemetry_point():
    items = replay_all(FRAMES, TELEMETRY)
    frame_ids = {obj.frame_id for kind, obj in items if kind == "frame"}
    telem_ids = {obj.telemetry_id for kind, obj in items if kind == "telemetry"}
    assert frame_ids == {f.frame_id for f in FRAMES}
    assert telem_ids == {t.telemetry_id for t in TELEMETRY}


def test_simple_out_of_order_list_replayed_in_ts_order():
    base = datetime.fromisoformat("2026-12-28T10:00:00+05:30")
    f1 = RawFrame(frame_id="F-000001", seq=1, ts=base, mission_id="M-01", description="a", source=FrameSource.simulated)
    f3 = RawFrame(frame_id="F-000003", seq=3, ts=base + timedelta(minutes=10), mission_id="M-01", description="c", source=FrameSource.simulated)
    # f2 physically placed last, but its ts is between f1 and f3 -> out of order
    f2 = RawFrame(frame_id="F-000002", seq=2, ts=base + timedelta(minutes=5), mission_id="M-01", description="b", source=FrameSource.simulated)
    out_of_order = [f1, f3, f2]

    items = replay_all(out_of_order, [])
    assert [obj.frame_id for _, obj in items] == ["F-000001", "F-000002", "F-000003"]


def test_missing_frame_gap_does_not_crash_replay():
    base = datetime.fromisoformat("2026-12-28T10:00:00+05:30")
    # seq jumps 1 -> 3 (seq 2 never exists)
    f1 = RawFrame(frame_id="F-000001", seq=1, ts=base, mission_id="M-01", description="a", source=FrameSource.simulated)
    f3 = RawFrame(frame_id="F-000003", seq=3, ts=base + timedelta(minutes=10), mission_id="M-01", description="c", source=FrameSource.simulated)
    items = replay_all([f1, f3], [])
    assert [obj.frame_id for _, obj in items] == ["F-000001", "F-000003"]


def test_simulate_async_fast_mode_emits_everything_without_real_delay():
    async def _run():
        queue: asyncio.Queue = asyncio.Queue()
        small_frames = FRAMES[:20]
        small_telem = TELEMETRY[:20]
        await simulate_async(small_frames, small_telem, queue, speed=0)
        items = []
        while not queue.empty():
            items.append(queue.get_nowait())
        return items

    items = asyncio.run(_run())
    assert len(items) == 40
    timestamps = [obj.ts for _, obj in items]
    assert timestamps == sorted(timestamps)


def test_simulate_async_handles_full_day1_scenario_without_crashing():
    async def _run():
        queue: asyncio.Queue = asyncio.Queue()
        await simulate_async(FRAMES, TELEMETRY, queue, speed=0)
        return queue.qsize()

    size = asyncio.run(_run())
    assert size == len(FRAMES) + len(TELEMETRY)
