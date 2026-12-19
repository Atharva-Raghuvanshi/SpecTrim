"""SSE endpoint with Last-Event-ID replay (M6.1). Poll every 500ms (PRD Open Q4)."""
from __future__ import annotations

import asyncio
import json
from typing import Any, Callable, Coroutine

from fastapi import Request
from fastapi.responses import StreamingResponse

POLL_INTERVAL_S = 0.5
HEARTBEAT_INTERVAL_S = 15.0


async def event_stream(
    request: Request,
    session_id: str,
    events,
    last_seq: int,
    serverless_runner: Callable[[], Coroutine[Any, Any, None]] | None = None,
):
    seq = last_seq
    task: asyncio.Task[None] | None = None
    last_beat = asyncio.get_running_loop().time()
    if serverless_runner is not None:
        yield ": heartbeat\n\n"
        task = asyncio.create_task(serverless_runner())
    try:
        while True:
            if await request.is_disconnected():
                return
            batch = await events.after(session_id, seq, limit=100)
            for ev in batch:
                payload = json.dumps({"type": ev["type"], "payload": ev["payload"]})
                yield f"id: {ev['seq']}\nevent: {ev['type']}\ndata: {payload}\n\n"
                seq = ev["seq"]
            if task is not None and task.done():
                # Flush any final events emitted right before completion
                tail = await events.after(session_id, seq, limit=100)
                for ev in tail:
                    payload = json.dumps({"type": ev["type"], "payload": ev["payload"]})
                    yield f"id: {ev['seq']}\nevent: {ev['type']}\ndata: {payload}\n\n"
                    seq = ev["seq"]
                exc = task.exception()
                if exc is not None:
                    from app.security import redact_secrets

                    err_payload = json.dumps(
                        {"type": "error", "payload": {"message": redact_secrets(str(exc))[:200]}}
                    )
                    yield f"event: error\ndata: {err_payload}\n\n"
                return
            if not batch:
                now = asyncio.get_running_loop().time()
                if now - last_beat >= HEARTBEAT_INTERVAL_S:
                    yield ": heartbeat\n\n"
                    last_beat = now
                await asyncio.sleep(POLL_INTERVAL_S)
    finally:
        if task is not None and not task.done():
            task.cancel()


def sse_response(
    request: Request,
    session_id: str,
    events,
    last_event_id: int | None,
    serverless_runner: Callable[[], Coroutine[Any, Any, None]] | None = None,
):
    """Stream events after last_event_id (0 = from the beginning)."""
    return StreamingResponse(
        event_stream(
            request,
            session_id,
            events,
            last_event_id or 0,
            serverless_runner=serverless_runner,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
