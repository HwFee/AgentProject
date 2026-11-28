# -*- coding: utf-8 -*-
"""执行器协作式取消 + 断点恢复 + run_seq 隔离测试。"""
import asyncio
import os
import tempfile
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import models  # noqa: F401
from crud.report import ReportCRUD
from models.base import Base
from models.report import AgentNode, ReportChatMessage, ReportTask
from pipeline.errors import StepExecutionError, TaskCancelledError
from pipeline.executor import PipelineExecutor
from pipeline.skill_pool import SkillPool
from pipeline.types import PipelineContext, PipelinePlan, PipelineStep, SkillResult


def _make_mock_db():
    db = AsyncMock()
    db.commit = AsyncMock()
    return db


def _patch_crud(mock_crud):
    mock_node = MagicMock()
    mock_node.id = 100
    mock_crud.create_agent_node = AsyncMock(return_value=mock_node)
    mock_crud.update_node_status = AsyncMock()
    mock_crud.is_task_cancelled = AsyncMock(return_value=False)


class FakeCancelSkill:
    skill_id = "fake.cancel"
    name = "Fake Cancel"
    description = "raises TaskCancelledError mid-step"

    def execute(self, context, step):
        raise TaskCancelledError()


class FakeOkSkill:
    skill_id = "fake.ok"
    name = "Fake Ok"
    description = "ok"

    def execute(self, context, step):
        return SkillResult(output=f"result_{step.id}")


class FakeProbeCancelSkill:
    """模拟真实 Skill：循环中调用 context.check_cancelled() 检查点"""

    skill_id = "fake.probe_cancel"
    name = "Fake Probe Cancel"
    description = "uses context checkpoints"

    def execute(self, context, step):
        for _ in range(10):
            context.check_cancelled()
        return SkillResult(output="done")


class TestExecutorCancel:
    @pytest.mark.asyncio
    async def test_cancelled_step_marks_node_cancelled_and_stops_pipeline(self):
        """步骤内抛出 TaskCancelledError：节点置 cancelled、后续步骤不执行、不抛 StepExecutionError。"""
        pool = SkillPool()
        pool.register(FakeCancelSkill())
        pool.register(FakeOkSkill())
        db = _make_mock_db()

        with patch("pipeline.executor.ReportCRUD") as mock_crud:
            _patch_crud(mock_crud)
            plan = PipelinePlan(id="p", task_id=1, steps=[
                PipelineStep("step_a", "A", "fake.cancel", [], "out_a"),
                PipelineStep("step_b", "B", "fake.ok", [], "out_b"),
            ])
            executor = PipelineExecutor(plan, pool, db)
            context = PipelineContext(task_id=1, requirement="t", artifacts={})
            await executor.execute(context)

            assert executor._cancelled is True
            # 后续步骤未执行
            assert "out_b" not in context.artifacts
            # 节点状态被标记为 cancelled 而非 failed
            status_calls = [c.args[2] for c in mock_crud.update_node_status.call_args_list]
            assert "cancelled" in status_calls
            assert "failed" not in status_calls

    @pytest.mark.asyncio
    async def test_context_checkpoint_raises_when_probe_hits(self):
        """context.cancel_check 返回 True 时 check_cancelled 抛出 TaskCancelledError。"""
        context = PipelineContext(task_id=1, requirement="t", artifacts={})
        context.cancel_check = lambda: True
        with pytest.raises(TaskCancelledError):
            context.check_cancelled()

    @pytest.mark.asyncio
    async def test_probe_checkpoint_drives_cancellation(self):
        """真实 Skill 循环中的检查点命中后中断步骤执行。"""
        pool = SkillPool()
        pool.register(FakeProbeCancelSkill())
        db = _make_mock_db()

        with patch("pipeline.executor.ReportCRUD") as mock_crud:
            _patch_crud(mock_crud)
            plan = PipelinePlan(id="p", task_id=1, steps=[
                PipelineStep("step_a", "A", "fake.probe_cancel", [], "out_a"),
            ])
            executor = PipelineExecutor(plan, pool, db)
            context = PipelineContext(task_id=1, requirement="t", artifacts={})
            context.cancel_check = lambda: True  # 外部注入立即命中
            await executor.execute(context)

            assert executor._cancelled is True
            assert "out_a" not in context.artifacts

    @pytest.mark.asyncio
    async def test_normal_failure_still_raises_step_execution_error(self):
        """非取消异常仍按原路径包装为 StepExecutionError（零回归）。"""

        class BoomSkill:
            skill_id = "fake.boom"
            name = "Boom"
            description = "boom"

            def execute(self, context, step):
                raise ValueError("boom")

        pool = SkillPool()
        pool.register(BoomSkill())
        db = _make_mock_db()

        with patch("pipeline.executor.ReportCRUD") as mock_crud:
            _patch_crud(mock_crud)
            plan = PipelinePlan(id="p", task_id=1, steps=[
                PipelineStep("step_a", "A", "fake.boom", [], "out_a"),
            ])
            executor = PipelineExecutor(plan, pool, db)
            context = PipelineContext(task_id=1, requirement="t", artifacts={})
            with pytest.raises(StepExecutionError):
                await executor.execute(context)
            assert executor._cancelled is False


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


class TestGuardedStatusUpdate:
    @pytest.mark.asyncio
    async def test_guarded_update_does_not_overwrite_cancelled(self, db_engine):
        """planning -> running 窗口竞态：cancelled 不得被守卫更新覆写。"""
        Session = async_sessionmaker(db_engine, expire_on_commit=False)

        async with Session() as db:
            task = await ReportCRUD.create_task(db, user_id=1, title="t", requirement="r")
            task_id = task.id

        # 用户在规划窗口点击停止
        async with Session() as db:
            await ReportCRUD.update_task_status(db, task_id, "cancelled")

        # worker 窗口期状态推进必须被拒绝
        async with Session() as db:
            changed = await ReportCRUD.update_task_status_guarded(db, task_id, "planning")
            assert changed is False
            changed = await ReportCRUD.update_task_status_guarded(db, task_id, "running")
            assert changed is False

        async with Session() as db:
            assert await ReportCRUD.get_task_status(db, task_id) == "cancelled"

        # 非取消状态下正常推进
        async with Session() as db:
            await ReportCRUD.update_task_status(db, task_id, "pending")
        async with Session() as db:
            changed = await ReportCRUD.update_task_status_guarded(db, task_id, "running")
            assert changed is True
            assert await ReportCRUD.get_task_status(db, task_id) == "running"


class TestCancelProbe:
    @pytest.mark.asyncio
    async def test_probe_detects_cancelled_and_run_seq_mismatch(self, db_engine):
        """探针在工作线程中命中 cancelled 与 run_seq 漂移（旧执行流隔离）。"""
        from pipeline.cancel_probe import CancelProbe

        Session = async_sessionmaker(db_engine, expire_on_commit=False)
        async with Session() as db:
            task = await ReportCRUD.create_task(
                db, user_id=1, title="t", requirement="r", dag_plan={"run_seq": 3}
            )
            task_id = task.id

        # config.database 无法真实导入（同步驱动测试环境），注入桩模块
        import sys
        import types

        fake_module = types.ModuleType("config.database")
        fake_module.WorkerSession = Session

        loop = asyncio.get_running_loop()

        def probe_from_thread(probe):
            # 探针设计给 Skill 工作线程用：放到线程里调用验证跨线程编排
            return probe()

        import unittest.mock as mock_mod
        with mock_mod.patch.dict(sys.modules, {"config.database": fake_module}):
            probe = CancelProbe(task_id, loop, run_seq=3, interval=0.0)
            # run_seq 匹配且未取消 → False
            assert await asyncio.to_thread(probe_from_thread, probe) is False

            # run_seq 漂移（用户点击继续，新执行流启动）→ 旧探针命中
            async with Session() as db:
                t = await ReportCRUD.get_task(db, task_id)
                dag = dict(t.dag_plan or {})
                dag["run_seq"] = 4
                t.dag_plan = dag
                await db.commit()
            assert await asyncio.to_thread(probe_from_thread, probe) is True

            # 新执行流探针（run_seq=4）不命中；任务取消后命中
            probe2 = CancelProbe(task_id, loop, run_seq=4, interval=0.0)
            assert await asyncio.to_thread(probe_from_thread, probe2) is False
            async with Session() as db:
                await ReportCRUD.update_task_status(db, task_id, "cancelled")
            assert await asyncio.to_thread(probe_from_thread, probe2) is True

    @pytest.mark.asyncio
    async def test_probe_treats_missing_task_as_cancelled(self, db_engine):
        """任务行被删除后探针立即命中（防止删除后脏写）。"""
        from pipeline.cancel_probe import CancelProbe

        Session = async_sessionmaker(db_engine, expire_on_commit=False)
        async with Session() as db:
            task = await ReportCRUD.create_task(db, user_id=1, title="t", requirement="r")
            task_id = task.id
            await ReportCRUD.delete_task(db, task_id)

        import sys
        import types
        import unittest.mock as mock_mod

        fake_module = types.ModuleType("config.database")
        fake_module.WorkerSession = Session
        loop = asyncio.get_running_loop()
        with mock_mod.patch.dict(sys.modules, {"config.database": fake_module}):
            probe = CancelProbe(task_id, loop, run_seq=None, interval=0.0)
            assert await asyncio.to_thread(lambda: probe()) is True
