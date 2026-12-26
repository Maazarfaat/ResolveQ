"""In-process async event bus for live Server-Sent Events (SSE) updates."""
from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, AsyncGenerator


class EventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self._history: dict[str, list[dict[str, Any]]] = defaultdict(list)

    async def publish(self, investigation_id: str, event_type: str, data: dict[str, Any]) -> None:
        event = {
            "event": event_type,
            "investigation_id": investigation_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        hist = self._history[investigation_id]
        hist.append(event)
        if len(hist) > 250:
            del hist[:-250]
        for queue in list(self._subscribers.get(investigation_id, ())):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass

    async def subscribe(self, investigation_id: str) -> AsyncGenerator[dict[str, str], None]:
        queue: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._subscribers[investigation_id].add(queue)
        try:
            # Replay recent events so late subscribers see live state immediately
            for past in list(self._history.get(investigation_id, [])):
                yield {"event": past["event"], "data": json.dumps(past)}
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield {"event": event["event"], "data": json.dumps(event)}
                except asyncio.TimeoutError:
                    yield {"event": "heartbeat", "data": json.dumps({"ts": datetime.now(timezone.utc).isoformat()})}
        finally:
            self._subscribers[investigation_id].discard(queue)
            if not self._subscribers[investigation_id]:
                self._subscribers.pop(investigation_id, None)


event_bus = EventBus()
