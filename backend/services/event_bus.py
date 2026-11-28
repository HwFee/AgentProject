import asyncio
import json
import logging
import time
from collections import defaultdict
from typing import AsyncIterator, Dict, List, Optional

from config.settings import settings

logger = logging.getLogger(__name__)


def format_sse_frame(event_type: str, data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event_type}\ndata: {payload}\n\n"


class ReportEventBus:
    """报告实时事件总线：优先使用 Redis Pub/Sub，不可达时自动降级进程内队列广播。"""

    _REDIS_COOLDOWN_SECONDS = 30.0

    def __init__(self) -> None:
        self._local_subscribers: Dict[int, List[asyncio.Queue]] = defaultdict(list)
        self._main_loop: Optional[asyncio.AbstractEventLoop] = None
        self._redis_down_until: float = 0.0

    def register_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._main_loop = loop

    @staticmethod
    def channel_name(task_id: int) -> str:
        return f"report:{task_id}:events"

    def _is_redis_cooled_down(self) -> bool:
        return time.monotonic() < self._redis_down_until

    def _mark_redis_down(self) -> None:
        self._redis_down_until = time.monotonic() + self._REDIS_COOLDOWN_SECONDS

    async def publish(self, task_id: int, event_type: str, data: dict) -> None:
        payload = {"event": event_type, "data": data}
        for q in list(self._local_subscribers.get(task_id, [])):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass

        if self._is_redis_cooled_down():
            return

        try:
            import redis.asyncio as aioredis

            client = aioredis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=0.3,
                socket_timeout=0.5,
            )
            try:
                await client.publish(
                    self.channel_name(task_id),
                    json.dumps(payload, ensure_ascii=False, default=str),
                )
            finally:
                await client.aclose()
        except Exception as e:
            self._mark_redis_down()
            logger.debug(f"[EventBus] Redis publish skipped/unavailable: {e}")

    def publish_sync(self, task_id: int, event_type: str, data: dict) -> None:
        """供同步线程调用的发布接口"""
        if self._main_loop and self._main_loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(
                    self.publish(task_id, event_type, data), self._main_loop
                )
                return
            except Exception:
                pass

        if self._is_redis_cooled_down():
            return

        try:
            import redis as sync_redis

            client = sync_redis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=0.3,
                socket_timeout=0.5,
            )
            try:
                payload = {"event": event_type, "data": data}
                client.publish(
                    self.channel_name(task_id),
                    json.dumps(payload, ensure_ascii=False, default=str),
                )
            finally:
                client.close()
        except Exception as e:
            self._mark_redis_down()
            logger.debug(f"[EventBus] Sync publish fallback failed: {e}")

    async def subscribe(
        self, task_id: int, heartbeat_seconds: float = 15.0
    ) -> AsyncIterator[Optional[dict]]:
        """订阅指定报告事件；超时无消息时产出 None 供外层发心跳。"""
        local_q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._local_subscribers[task_id].append(local_q)

        redis_client = None
        pubsub = None
        use_redis = False
        if not self._is_redis_cooled_down():
            try:
                import redis.asyncio as aioredis

                redis_client = aioredis.from_url(
                    settings.redis_url,
                    decode_responses=True,
                    socket_connect_timeout=0.3,
                    socket_timeout=0.5,
                )
                await redis_client.ping()
                pubsub = redis_client.pubsub()
                await pubsub.subscribe(self.channel_name(task_id))
                use_redis = True
            except Exception as e:
                self._mark_redis_down()
                logger.debug(f"[EventBus] Redis subscribe unavailable, using local queue: {e}")
                if redis_client:
                    try:
                        await redis_client.aclose()
                    except Exception:
                        pass
                    redis_client = None

        try:
            if not use_redis:
                while True:
                    try:
                        item = await asyncio.wait_for(local_q.get(), timeout=heartbeat_seconds)
                        yield item
                    except asyncio.TimeoutError:
                        yield None
            else:
                last_sig: Optional[str] = None
                while True:
                    try:
                        if not local_q.empty():
                            item = local_q.get_nowait()
                            sig = json.dumps(item, sort_keys=True, default=str)
                            if sig != last_sig:
                                last_sig = sig
                                yield item
                            continue

                        msg = await pubsub.get_message(
                            ignore_subscribe_messages=True, timeout=0.25
                        )
                        if msg and msg.get("data"):
                            raw = msg["data"]
                            parsed = json.loads(raw) if isinstance(raw, str) else raw
                            sig = json.dumps(parsed, sort_keys=True, default=str)
                            if sig != last_sig:
                                last_sig = sig
                                yield parsed
                            continue

                        await asyncio.sleep(0.05)
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:
                        logger.debug(f"[EventBus] PubSub read error: {e}")
                        yield None
        finally:
            subs = self._local_subscribers.get(task_id, [])
            if local_q in subs:
                subs.remove(local_q)
            if pubsub:
                try:
                    await pubsub.unsubscribe(self.channel_name(task_id))
                    await pubsub.aclose()
                except Exception:
                    pass
            if redis_client:
                try:
                    await redis_client.aclose()
                except Exception:
                    pass


event_bus = ReportEventBus()
