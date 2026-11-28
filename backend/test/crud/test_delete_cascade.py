import os
import tempfile

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import models  # noqa: F401  # 注册所有模型表
from crud.report import ReportCRUD
from models.base import Base
from models.report import (
    AgentNode,
    ArtifactVersion,
    ReportArtifact,
    ReportAttachment,
    ReportChatMessage,
    ReportSource,
    ReportTask,
    ReportToolEvent,
)


@pytest_asyncio.fixture
async def db_engine():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{path.replace(os.sep, '/')}",
        poolclass=NullPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()
    try:
        os.unlink(path)
    except OSError:
        pass


async def _seed_full_task(db, user_id=1) -> int:
    """创建一份带全部关联数据的任务（模拟用户生成报告 + 共创对话后的状态）"""
    task = await ReportCRUD.create_task(db, user_id=user_id, title="演示报告", requirement="r")
    task_id = task.id
    db.add(ReportChatMessage(report_id=task_id, role="user", content="在末尾加一句总结", status="completed"))
    db.add(ReportChatMessage(report_id=task_id, role="assistant", content="已完成", status="completed"))
    db.add(AgentNode(task_id=task_id, node_id="n1", agent_type="plan", model_used="deepseek", status="completed"))
    db.add(ReportAttachment(task_id=task_id, filename="a.pdf", file_path="/tmp/a.pdf", file_type="pdf"))
    db.add(ReportSource(report_id=task_id, title="s", url="http://x", citation_index=1))
    db.add(ReportToolEvent(report_id=task_id, step_id="s", skill_id="web_search", event_type="web_search", title="搜索", status="completed"))
    art = ReportArtifact(
        report_id=task_id,
        step_id="draft_report",
        skill_id="report_writer",
        logical_name="最终报告",
        filename="final_report.md",
        artifact_type="markdown",
    )
    db.add(art)
    await db.flush()
    v = ArtifactVersion(artifact_id=art.id, version=1, content="md", source_type="generated")
    db.add(v)
    await db.flush()
    art.current_version_id = v.id
    await db.commit()
    return task_id


class TestDeleteCascade:
    @pytest.mark.asyncio
    async def test_delete_removes_all_children_and_no_resurrection(self, db_engine):
        """用户场景回归：删除报告后重新生成，新报告不得继承旧报告的共创对话等数据。

        SQLite 会复用已删除的最大 rowid，因此只要存在孤儿行，同 id 新报告就会
        把旧数据"复活"。删除必须显式清空所有子表。
        """
        Session = async_sessionmaker(db_engine, expire_on_commit=False)

        async with Session() as db:
            task_id = await _seed_full_task(db)

        async with Session() as db:
            assert await ReportCRUD.delete_task(db, task_id) is True

        # 所有子表必须零残留
        async with Session() as db:
            for model, col in [
                (ReportChatMessage, ReportChatMessage.report_id),
                (ReportToolEvent, ReportToolEvent.report_id),
                (ReportSource, ReportSource.report_id),
                (ReportArtifact, ReportArtifact.report_id),
                (ReportAttachment, ReportAttachment.task_id),
                (AgentNode, AgentNode.task_id),
            ]:
                rows = (await db.execute(select(model).where(col == task_id))).scalars().all()
                assert rows == [], f"{model.__tablename__} 残留 {len(rows)} 行"
            versions = (await db.execute(select(ArtifactVersion))).scalars().all()
            assert versions == [], f"artifact_versions 残留 {len(versions)} 行"

        # 重新生成（SQLite 可能复用同一 id）：新报告的对话必须为空
        async with Session() as db:
            new_task = await ReportCRUD.create_task(db, user_id=1, title="新演示", requirement="r")
            msgs = (
                await db.execute(
                    select(ReportChatMessage).where(ReportChatMessage.report_id == new_task.id)
                )
            ).scalars().all()
            assert msgs == []

    @pytest.mark.asyncio
    async def test_is_task_cancelled_true_for_deleted_task(self, db_engine, monkeypatch):
        """任务删除后，后台 worker 的取消探针必须视为已取消，阻止继续写孤儿数据。"""
        Session = async_sessionmaker(db_engine, expire_on_commit=False)

        async with Session() as db:
            task_id = await _seed_full_task(db)

        import sys
        import types

        # is_task_cancelled 内部惰性导入 config.database；测试环境的 DATABASE_URL
        # 是同步驱动无法真实导入该模块，这里注入桩模块提供 WorkerSession。
        fake_module = types.ModuleType("config.database")
        fake_module.WorkerSession = Session
        monkeypatch.setitem(sys.modules, "config.database", fake_module)
        assert await ReportCRUD.is_task_cancelled(task_id) is False

        async with Session() as db:
            assert await ReportCRUD.delete_task(db, task_id) is True

        assert await ReportCRUD.is_task_cancelled(task_id) is True

    @pytest.mark.asyncio
    async def test_delete_nonexistent_task_returns_false(self, db_engine):
        Session = async_sessionmaker(db_engine, expire_on_commit=False)
        async with Session() as db:
            assert await ReportCRUD.delete_task(db, 99999) is False
