from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from config.settings import settings

_is_sqlite = settings.database_url.startswith("sqlite")
if _is_sqlite and ":///" in settings.database_url:
    _db_rel = settings.database_url.split(":///", 1)[1]
    if _db_rel and _db_rel != ":memory:":
        Path(_db_rel).parent.mkdir(parents=True, exist_ok=True)

# 创建异步数据库引擎（PostgreSQL 用连接池，SQLite dev 模式省略 pool_size/max_overflow）
if _is_sqlite:
    async_engine = create_async_engine(settings.database_url, echo=False)
    worker_engine = create_async_engine(settings.database_url, echo=False)
else:
    async_engine = create_async_engine(
        settings.database_url, echo=False, max_overflow=20, pool_size=10
    )
    # Worker 使用独立引擎，禁用连接池，避免 Celery solo pool 复用进程时的并发问题
    worker_engine = create_async_engine(
        settings.database_url, echo=False, poolclass=NullPool
    )

LocalSession = async_sessionmaker(
    bind=async_engine, expire_on_commit=False, class_=AsyncSession
)
WorkerSession = async_sessionmaker(
    bind=worker_engine, expire_on_commit=False, class_=AsyncSession
)
