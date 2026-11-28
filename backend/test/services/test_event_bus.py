import asyncio
import json
from unittest.mock import patch

import pytest

from services.event_bus import ReportEventBus, format_sse_frame


class TestEventBusAndSSE:
    def test_format_sse_frame(self):
        frame = format_sse_frame("tool.event", {"step_id": "research_collect", "title": "搜索"})
        assert frame.startswith("event: tool.event\n")
        assert "data: " in frame
        assert frame.endswith("\n\n")
        data_line = frame.split("\n")[1][len("data: "):]
        assert json.loads(data_line)["step_id"] == "research_collect"

    @pytest.mark.asyncio
    async def test_local_queue_fallback_delivers_events_without_redis(self):
        bus = ReportEventBus()

        async def _consume_one():
            async for item in bus.subscribe(task_id=777, heartbeat_seconds=1.0):
                if item is not None:
                    return item

        with patch("redis.asyncio.from_url", side_effect=ConnectionError("redis down")):
            consumer = asyncio.create_task(_consume_one())
            await asyncio.sleep(0.05)
            await bus.publish(777, "step.started", {"step_id": "outline_plan"})
            received = await asyncio.wait_for(consumer, timeout=2.0)

        assert received["event"] == "step.started"
        assert received["data"]["step_id"] == "outline_plan"
