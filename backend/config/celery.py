import logging
import time

logger = logging.getLogger(__name__)

_celery_down_until: float = 0.0
_CELERY_COOLDOWN_SECONDS = 30.0

try:
    from celery import Celery
    from config.settings import settings

    celery_app = Celery(
        "report_worker",
        broker=settings.redis_url,
        backend=settings.redis_url,
        include=["workers.report_worker"],
    )

    celery_app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="Asia/Shanghai",
        enable_utc=True,
        task_track_started=True,
        task_time_limit=600,
        worker_prefetch_multiplier=1,
    )

    def is_celery_available() -> bool:
        """快速探测 Celery broker (Redis) 是否可达，失败后短时缓存避免阻塞请求。"""
        global _celery_down_until
        if time.monotonic() < _celery_down_until:
            return False
        try:
            import redis as sync_redis

            client = sync_redis.from_url(
                settings.redis_url, socket_connect_timeout=0.3, socket_timeout=0.3
            )
            try:
                client.ping()
                return True
            finally:
                client.close()
        except Exception as e:
            _celery_down_until = time.monotonic() + _CELERY_COOLDOWN_SECONDS
            logger.debug(f"Celery broker 连接失败: {e}")
            return False

except ImportError:
    from uuid import uuid4

    class MockAsyncResult:
        def __init__(self):
            self.id = f"mock-{uuid4()}"

    class MockCelery:
        is_mock = True

        def send_task(self, name, args=None, kwargs=None):
            return MockAsyncResult()

    def is_celery_available() -> bool:
        return False

    celery_app = MockCelery()
    logger.warning("Celery 未安装，使用 mock 模式")
