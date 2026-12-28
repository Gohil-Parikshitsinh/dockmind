"""api/sse.py — minimal in-process pub/sub for P5-2's live replay + SSE.

`core.pipeline.run_scenario()` already has a built-in `on_event(kind, payload)`
callback hook (fired synchronously, inline, once per `"frame"`/`"log"`/
`"alert"` it produces — see that module's own "Streaming hook" docstring
section). `POST /api/run` (in `api/routes.py`) drives a full `run_scenario()`
call on a background worker thread (via `asyncio.to_thread`, since
`run_scenario()`'s own real-time pacing uses blocking `time.sleep`, which must
never run on the asyncio event loop's own thread). `GET /api/stream` is the
SSE endpoint any number of dashboard clients connect to, each wanting to see
every event emitted by whichever replay is currently running.

This module is the glue between those two: a `Broadcaster` that `/api/run`'s
background job publishes into (from its worker thread) and `/api/stream`
subscribes to (one `asyncio.Queue` per connected client), plus a tiny
`format_sse()` helper for the wire format itself.

No new dependency: `sse-starlette` is not in `requirements.txt` (checked
before writing this), so this hand-rolls the minimal SSE format
(`event: <kind>\ndata: <json>\n\n`) via FastAPI's own `StreamingResponse`
rather than requesting a dependency for three lines of string formatting.
This exact format is what `ui/api.js`'s `createStream()` already expects:
a browser `EventSource` with `.addEventListener("frame"|"log"|"alert", ...)`
and `JSON.parse(e.data)` on each.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

logger = logging.getLogger(__name__)


def format_sse(kind: str, payload: Any) -> str:
    """Format one Server-Sent Event: `event: <kind>\ndata: <json>\n\n`.

    `payload` may be a Pydantic model (`shared.models.Frame`/`LogLine`/
    `Alert` — anything with `.model_dump()`), in which case it's serialised
    via `model_dump(mode="json")` (handles `datetime`/`Enum` fields
    correctly), or a plain JSON-safe value otherwise. `json.dumps(...,
    default=str)` is the final fallback so a stray non-JSON-safe value can
    never crash the stream -- worst case it's stringified instead of
    structured.
    """
    if hasattr(payload, "model_dump"):
        data = payload.model_dump(mode="json")
    else:
        data = payload
    body = json.dumps(data, default=str)
    return f"event: {kind}\ndata: {body}\n\n"


class Broadcaster:
    """In-process pub/sub fanning `core.pipeline.run_scenario()`'s
    `on_event(kind, payload)` calls out to every connected `GET /api/stream`
    client.

    One producer (the background replay's worker thread) and any number of
    consumers (one `asyncio.Queue` per connected SSE client). `publish_
    threadsafe()` is explicitly safe to call from a non-event-loop thread --
    exactly the situation `/api/run`'s `asyncio.to_thread(...)`-driven
    `run_scenario()` call is in -- by handing the enqueue back to the loop
    via `call_soon_threadsafe`.
    """

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Record the running asyncio event loop so a later
        `publish_threadsafe()` call (from a worker thread) can safely hand
        events back to it. Safe to call repeatedly (e.g. once per `/api/run`
        and once per `/api/stream` call) -- it's the same loop every time in
        this single-process app."""
        self._loop = loop

    def subscribe(self) -> asyncio.Queue:
        """Register one new subscriber queue (one per connected SSE
        client)."""
        q: asyncio.Queue = asyncio.Queue()
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        """Remove a subscriber queue -- called once its SSE client
        disconnects (or the stream generator exits for any other reason)."""
        self._subscribers.discard(q)

    def publish_threadsafe(self, kind: str, payload: Any) -> None:
        """Fan one event out to every currently-connected subscriber.

        Safe to call from any thread: once a loop has been bound via
        `bind_loop()`, uses `loop.call_soon_threadsafe(...)` to enqueue on
        the loop's own thread; if no loop has been bound yet (e.g. a unit
        test calling this directly, synchronously, with no event loop
        running), falls back to a direct `put_nowait()`. Never raises -- a
        broken subscriber queue or malformed payload must not abort the
        in-flight replay, mirroring `run_scenario()`'s own guarantee that a
        raising `on_event` callback can never abort a run.
        """
        for q in list(self._subscribers):
            try:
                if self._loop is not None:
                    self._loop.call_soon_threadsafe(q.put_nowait, (kind, payload))
                else:
                    q.put_nowait((kind, payload))
            except Exception:
                logger.exception("Broadcaster.publish_threadsafe: failed to enqueue kind=%r", kind)
