# -*- coding: utf-8 -*-
"""Handoff 第二轮 Review 修复的回归测试：

1. cancelled 状态重跑步骤不再必败（rerun_step 提交时置 running + 清 error_msg）
2. auto_approve=False 任务在大纲确认门之前取消，恢复后跑到 outline_plan 停在 awaiting_approval
3. failed 恢复并完成后 error_msg 被清空（路由层 + update_task_result 层）
4. 并发层一路 TaskCancelledError 时等兄弟步骤收束后退出，cancelled 节点写入 completed_at
"""
import asyncio
import os
import sys
import tempfile
import types
import unittest.mock as mock_mod

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import models  # noqa: F401
from crud.artifact import ArtifactCRUD
from crud.report import ReportCRUD
from models.base import Base
from models.report import AgentNode
from pipeline.errors import TaskCancelledError
from pipeline.types import SkillResult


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


class RecordingSkill:
    def __init__(self, skill_id, name, output, extra_artifacts=None):
        self.skill_id = skill_id
        self.name = name
        self.description = "fake"
        self.output = output
        self.extra_artifacts = extra_artifacts or {}
        self.calls = 0

    def execute(self, context, step):
        self.calls += 1
        return SkillResult(output=self.output, artifacts=dict(self.extra_artifacts))


def _make_tracked_skills():
    return {
        "requirement.intake": RecordingSkill("requirement.intake", "需求理解", "{}"),
        "planning.outline": RecordingSkill("planning.outline", "生成大纲", "# outline"),
        "research.collect": RecordingSkill("research.collect", "资料收集", "notes"),
        "writing.draft_report": RecordingSkill("writing.draft_report", "撰写初稿", "# 初稿正文\n\n内容"),
        "writing.de_ai_polish": RecordingSkill("writing.de_ai_polish", "润色", "# 润色稿正文\n\n内容"),
        "review.quality_check": RecordingSkill(
            "review.quality_check", "质检", "PASS",
            extra_artifacts={"quality_passed": True},
        ),
        "export.report_files": RecordingSkill(
            "export.report_files", "导出", {"pdf_path": "reports/x.pdf", "docx_path": "reports/x.docx"},
            extra_artifacts={"exported_files": {"pdf_path": "reports/x.pdf", "docx_path": "reports/x.docx"}},
        ),
    }


def _build_fake_pool(tracked: dict):
    from pipeline.skill_pool import SkillPool

    pool = SkillPool()
    for skill in tracked.values():
        pool.register(skill)
    return pool


def _install_fake_db_module(monkeypatch, Session):
    """安装 config.database 桩模块（测试环境 DATABASE_URL 为同步驱动，真实模块导入即崩）。

    必须在首次 import routers/workers 之前调用；同时满足模块级（LocalSession）
    与运行时（WorkerSession，is_task_cancelled 内）两类引用。
    """
    fake_module = types.ModuleType("config.database")
    fake_module.WorkerSession = Session
    fake_module.LocalSession = Session
    fake_module.async_engine = None
    fake_module.worker_engine = None
    monkeypatch.setitem(sys.modules, "config.database", fake_module)
    return fake_module


def _patch_worker_env(monkeypatch, tracked, Session):
    """ Monkeypatch worker/executor 的外部依赖（技能池、WorkerSession、event_bus）。"""
    import workers.report_worker as worker_mod

    monkeypatch.setattr(worker_mod, "_build_skill_pool", lambda: _build_fake_pool(tracked))

    fake_module = types.ModuleType("config.database")
    fake_module.WorkerSession = Session

    async def _noop_publish(*args, **kwargs):
        return None

    ctx = mock_mod.patch.dict(sys.modules, {"config.database": fake_module})
    ctx.__enter__()
    monkeypatch.setattr(worker_mod.event_bus, "publish", _noop_publish)
    monkeypatch.setattr(worker_mod.event_bus, "publish_sync", lambda *a, **k: None)
    import pipeline.executor as exec_mod
    monkeypatch.setattr(exec_mod.event_bus, "publish", _noop_publish)
    monkeypatch.setattr(exec_mod.event_bus, "publish_sync", lambda *a, **k: None)
    worker_mod._tables_ensured = True
    return worker_mod, ctx


async def _seed_intake_done_task(db, dag_plan) -> int:
    """种下只完成 requirement_intake 就取消的任务现场（大纲确认门之前停止）。"""
    task = await ReportCRUD.create_task(
        db, user_id=1, title="HITL断点测试", requirement="写一份新能源报告", dag_plan=dag_plan
    )
    task_id = task.id
    await ArtifactCRUD.create_artifact(
        db=db,
        report_id=task_id,
        step_id="requirement_intake",
        skill_id="requirement.intake",
        logical_name="需求解析",
        filename="需求解析.json",
        artifact_type="json",
        content='{"title": "新能源报告", "normalized_text": "需求"}',
        source_type="initial_generation",
        change_reason="seed",
        created_by="test",
    )
    db.add(AgentNode(
        task_id=task_id, node_id="requirement_intake", agent_type="requirement.intake",
        model_used="deepseek", status="completed",
    ))
    # outline_plan 节点为 cancelled（被取消中断），无产物 → 必须重跑且跑完应暂停审纲
    db.add(AgentNode(
        task_id=task_id, node_id="outline_plan", agent_type="planning.outline",
        model_used="deepseek", status="cancelled",
    ))
    await db.commit()
    return task_id


class TestRerunFromCancelled:
    @pytest.mark.asyncio
    async def test_rerun_step_route_clears_cancelled_and_guard_passes(self, db_engine, monkeypatch):
        """P0-1 回归：cancelled 状态提交重跑后状态置 running、error_msg 清空、run_seq 递增，
        且后续 update_task_status_guarded('running') 不再被拦截。"""
        Session = async_sessionmaker(db_engine, expire_on_commit=False)
        async with Session() as db:
            task = await ReportCRUD.create_task(
                db, user_id=1, title="重跑测试", requirement="req",
                dag_plan={"run_seq": 1, "auto_approve": True},
            )
            task_id = task.id
            task.status = "cancelled"
            task.error_msg = "旧错误"
            await db.commit()

        _install_fake_db_module(monkeypatch, Session)

        # 阻止真实后台执行：inline 分支的 _run_rerun_async 换成立即完成的桩
        import workers.report_worker as worker_mod

        async def _fake_rerun(**kwargs):
            return True

        monkeypatch.setattr(worker_mod, "_run_rerun_async", _fake_rerun)

        async def _noop_publish(*args, **kwargs):
            return None

        import services.event_bus as eb_mod
        monkeypatch.setattr(eb_mod.event_bus, "publish", _noop_publish)
        monkeypatch.setattr("routers.artifact.is_celery_available", lambda: False)

        from routers.artifact import rerun_step

        class _User:
            id = 1

        async with Session() as db:
            resp = await rerun_step(task_id, "draft_report", db=db, current_user=_User())
            assert resp.status_code == 202

        async with Session() as db:
            t = await ReportCRUD.get_task(db, task_id)
            assert t.status == "running"
            assert t.error_msg is None
            assert int((t.dag_plan or {}).get("run_seq") or 0) == 2
            # 关键回归断言：守卫不再拦截（修复前 status 残留 cancelled → 返回 False 重跑必败）
            assert await ReportCRUD.update_task_status_guarded(db, task_id, "running") is True

        await asyncio.sleep(0)  # 让 inline create_task 的桩协程被调度，避免告警


class TestResumeHitlGate:
    @pytest.mark.asyncio
    async def test_resume_pauses_at_outline_when_cancelled_before_gate(self, db_engine, monkeypatch):
        """P0-2 回归：auto_approve=False 在大纲确认门之前取消，恢复后跑完 outline_plan
        必须停在 awaiting_approval，而非直接跑完全部步骤。"""
        Session = async_sessionmaker(db_engine, expire_on_commit=False)
        async with Session() as db:
            task_id = await _seed_intake_done_task(
                db, dag_plan={"run_seq": 1, "auto_approve": False, "paused_after_step": None}
            )
            async with Session() as db2:
                t = await ReportCRUD.get_task(db2, task_id)
                dag = dict(t.dag_plan or {})
                dag["run_seq"] = 2
                t.dag_plan = dag
                t.status = "running"
                await db2.commit()

        tracked = _make_tracked_skills()
        worker_mod, ctx = _patch_worker_env(monkeypatch, tracked, Session)
        try:
            result = await worker_mod._resume_report_async(task_id)
        finally:
            ctx.__exit__(None, None, None)

        assert result is True
        # 大纲步骤重跑了一次
        assert tracked["planning.outline"].calls == 1
        # 但后续步骤一个都没有跑——停在人工审纲门
        assert tracked["research.collect"].calls == 0
        assert tracked["writing.draft_report"].calls == 0
        async with Session() as db:
            assert await ReportCRUD.get_task_status(db, task_id) == "awaiting_approval"


class TestErrorMsgCleared:
    @pytest.mark.asyncio
    async def test_update_task_result_clears_error_msg(self, db_engine):
        """P0-3 回归（CRUD 层）：任务完成后 error_msg 置空。"""
        Session = async_sessionmaker(db_engine, expire_on_commit=False)
        async with Session() as db:
            task = await ReportCRUD.create_task(db, user_id=1, title="t", requirement="r")
            task.status = "failed"
            task.error_msg = "LLM 调用超时"
            await db.commit()
            task_id = task.id

        async with Session() as db:
            await ReportCRUD.update_task_result(db, task_id, "# 终稿", "reports/a.pdf", "reports/a.docx")

        async with Session() as db:
            t = await ReportCRUD.get_task(db, task_id)
            assert t.status == "completed"
            assert t.error_msg is None

    @pytest.mark.asyncio
    async def test_resume_route_clears_error_msg(self, db_engine, monkeypatch):
        """P0-3 回归（路由层）：failed 任务提交恢复时 error_msg 立即清空。"""
        Session = async_sessionmaker(db_engine, expire_on_commit=False)
        async with Session() as db:
            task = await ReportCRUD.create_task(
                db, user_id=1, title="t", requirement="r",
                dag_plan={"run_seq": 1, "auto_approve": True},
            )
            task.status = "failed"
            task.error_msg = "步骤执行失败: boom"
            await db.commit()
            task_id = task.id

        _install_fake_db_module(monkeypatch, Session)

        async def _noop_publish(*args, **kwargs):
            return None

        import services.event_bus as eb_mod
        monkeypatch.setattr(eb_mod.event_bus, "publish", _noop_publish)
        monkeypatch.setattr("routers.report.is_celery_available", lambda: False)
        monkeypatch.setattr("routers.report._resume_report_inline", lambda tid: None)

        from routers.report import resume_report

        class _User:
            id = 1

        async with Session() as db:
            resp = await resume_report(task_id, db=db, current_user=_User())

        assert resp.status_code == 200
        async with Session() as db:
            t = await ReportCRUD.get_task(db, task_id)
            assert t.error_msg is None
            assert t.status == "running"

    @pytest.mark.asyncio
    async def test_failed_resume_finish_clears_error_msg_end_to_end(self, db_engine, monkeypatch):
        """P0-3 回归（端到端）：failed 恢复跑完后 error_msg 为 None。"""
        Session = async_sessionmaker(db_engine, expire_on_commit=False)
        async with Session() as db:
            task_id = await _seed_intake_done_task(
                db, dag_plan={"run_seq": 1, "auto_approve": True, "paused_after_step": None}
            )
            async with Session() as db2:
                t = await ReportCRUD.get_task(db2, task_id)
                t.status = "running"
                t.error_msg = "上一轮执行失败"
                dag = dict(t.dag_plan or {})
                dag["run_seq"] = 2
                t.dag_plan = dag
                await db2.commit()

        tracked = _make_tracked_skills()
        worker_mod, ctx = _patch_worker_env(monkeypatch, tracked, Session)
        try:
            result = await worker_mod._resume_report_async(task_id)
        finally:
            ctx.__exit__(None, None, None)

        assert result is True
        async with Session() as db:
            t = await ReportCRUD.get_task(db, task_id)
            assert t.status == "completed"
            assert t.error_msg is None


class TestConcurrentLayerCancellation:
    @pytest.mark.asyncio
    async def test_gather_cancel_waits_for_siblings_and_writes_completed_at(self, db_engine, monkeypatch):
        """P2-4 回归：并发层一路取消时等兄弟步骤安全收束后再退出；
        被中断节点 status=cancelled 且写入 completed_at。"""
        import pipeline.executor as exec_mod
        from pipeline.executor import PipelineExecutor
        from pipeline.skill_pool import SkillPool
        from pipeline.types import PipelineContext, PipelinePlan, PipelineStep

        Session = async_sessionmaker(db_engine, expire_on_commit=False)
        async with Session() as db:
            task = await ReportCRUD.create_task(db, user_id=1, title="t", requirement="r")
            task_id = task.id

        sibling_finished_before_return = {"done": False}

        class FastCancelSkill:
            skill_id = "test.fast_cancel"
            name = "快速取消"
            description = "fake"

            def execute(self, context, step):
                raise TaskCancelledError()

        class SlowSiblingSkill:
            skill_id = "test.slow_sibling"
            name = "慢兄弟"
            description = "fake"

            def execute(self, context, step):
                import time

                time.sleep(0.5)  # 慢步骤：取消兄弟已抛错时它仍在运行
                sibling_finished_before_return["done"] = True
                return SkillResult(output="sibling done")

        class QuickPreSkill:
            skill_id = "test.quick_pre"
            name = "前置"
            description = "fake"

            def execute(self, context, step):
                return SkillResult(output="pre done")

        pool = SkillPool()
        pool.register(QuickPreSkill())
        pool.register(FastCancelSkill())
        pool.register(SlowSiblingSkill())

        # pre 先完成，step_a/step_b 依赖 pre 同层并发
        steps = [
            PipelineStep(id="pre", name="Pre", skill_id="test.quick_pre", input_keys=[], output_key="out_pre"),
            PipelineStep(id="step_a", name="A", skill_id="test.fast_cancel", input_keys=[], output_key="out_a", depends_on=["pre"]),
            PipelineStep(id="step_b", name="B", skill_id="test.slow_sibling", input_keys=[], output_key="out_b", depends_on=["pre"]),
        ]
        plan = PipelinePlan(id="p1", task_id=task_id, steps=steps)

        async def _noop_publish(*args, **kwargs):
            return None

        monkeypatch.setattr(exec_mod.event_bus, "publish", _noop_publish)
        monkeypatch.setattr(exec_mod.event_bus, "publish_sync", lambda *a, **k: None)
        # is_task_cancelled 在运行时从 config.database 取 WorkerSession，桩模块指向测试库
        _install_fake_db_module(monkeypatch, Session)

        async with Session() as db:
            executor = PipelineExecutor(plan, pool, db, publish_events=False)
            context = PipelineContext(task_id=task_id, requirement="r", artifacts={})
            context.cancel_check = lambda: False  # 探针本身不命中，取消来自步骤内抛出
            await executor.execute(context)

        assert executor._cancelled is True
        # 关键断言 1：execute 返回时慢兄弟已经收束（gather 等齐了整层）
        assert sibling_finished_before_return["done"] is True

        # 关键断言 2：被中断节点为 cancelled 且写入了 completed_at
        async with Session() as db:
            rows = (await db.execute(
                select(AgentNode).where(AgentNode.task_id == task_id, AgentNode.node_id == "step_a")
            )).scalars().all()
            assert rows, "step_a 节点不存在"
            cancel_rows = [n for n in rows if n.status == "cancelled"]
            assert cancel_rows, f"step_a 无 cancelled 节点，实际状态: {[n.status for n in rows]}"
            assert cancel_rows[0].completed_at is not None
class TestPrePersistCancelCheckMainLoop:
    """第三轮回归：_run_step 落库前检查在主事件循环中必须真实查库（check_async）。

    修复前：同步 context.check_cancelled() → CancelProbe.__call__ → 主循环死锁保护
    直接返回 False → 落库前二次防脏写形同虚设（除非工作线程已锁存探针）。
    """

    @pytest.mark.asyncio
    async def test_runseq_drift_intercepted_before_persist(self, db_engine, monkeypatch):
        """非流式 Skill 返回前 run_seq 漂移（用户点了继续/重跑），探针大节流未锁存，
        落库前检查仍必须在主事件循环拦截：节点 cancelled、不写产物。"""
        import pipeline.executor as exec_mod
        from pipeline.cancel_probe import CancelProbe
        from pipeline.executor import PipelineExecutor
        from pipeline.skill_pool import SkillPool
        from pipeline.types import PipelineContext, PipelinePlan, PipelineStep

        Session = async_sessionmaker(db_engine, expire_on_commit=False)
        async with Session() as db:
            task = await ReportCRUD.create_task(
                db, user_id=1, title="t", requirement="r",
                dag_plan={"run_seq": 2},  # DB 已是新一轮 run_seq=2
            )
            task_id = task.id
            await ReportCRUD.update_task_status(db, task_id, "running")

        class NonStreamingSkill:
            skill_id = "test.nonstream"
            name = "非流式"
            description = "fake"

            def execute(self, context, step):
                # 阻塞式返回，全程不触发探针（大节流窗口内）
                return SkillResult(output="过期执行流的产物")

        pool = SkillPool()
        pool.register(NonStreamingSkill())
        steps = [PipelineStep(id="step_x", name="X", skill_id="test.nonstream", input_keys=[], output_key="out_x")]
        plan = PipelinePlan(id="p1", task_id=task_id, steps=steps)

        async def _noop_publish(*args, **kwargs):
            return None

        monkeypatch.setattr(exec_mod.event_bus, "publish", _noop_publish)
        monkeypatch.setattr(exec_mod.event_bus, "publish_sync", lambda *a, **k: None)
        _install_fake_db_module(monkeypatch, Session)

        async with Session() as db:
            executor = PipelineExecutor(plan, pool, db, publish_events=False, run_seq=1)
            context = PipelineContext(task_id=task_id, requirement="r", artifacts={})
            loop = asyncio.get_running_loop()
            # 真实探针：快照 run_seq=1（旧执行流），大节流间隔保证工作线程内绝不查库
            context.cancel_check = CancelProbe(task_id, loop, run_seq=1, interval=10.0)
            await executor.execute(context)

        assert executor._cancelled is True
        async with Session() as db:
            rows = (await db.execute(
                select(AgentNode).where(AgentNode.task_id == task_id, AgentNode.node_id == "step_x")
            )).scalars().all()
            cancel_rows = [n for n in rows if n.status == "cancelled"]
            assert cancel_rows, f"step_x 无 cancelled 节点: {[n.status for n in rows]}"
            assert cancel_rows[0].completed_at is not None
            assert all(n.status != "completed" for n in rows), "过期执行流不应落库完成节点"

            # 产物不得写入
            art = await ArtifactCRUD.get_artifact_by_step(db, task_id, "step_x")
            assert art is None, "run_seq 漂移后产物不应落库"

    @pytest.mark.asyncio
    async def test_mid_step_cancel_intercepted_before_persist(self, db_engine, monkeypatch):
        """非流式 Skill 执行期间用户点停止（状态置 cancelled），探针大节流未锁存，
        落库前检查在主事件循环立即拦截。"""
        import pipeline.executor as exec_mod
        from pipeline.cancel_probe import CancelProbe
        from pipeline.executor import PipelineExecutor
        from pipeline.skill_pool import SkillPool
        from pipeline.types import PipelineContext, PipelinePlan, PipelineStep

        Session = async_sessionmaker(db_engine, expire_on_commit=False)
        db_path = str(db_engine.url.database)
        async with Session() as db:
            task = await ReportCRUD.create_task(
                db, user_id=1, title="t", requirement="r", dag_plan={"run_seq": 1},
            )
            task_id = task.id
            await ReportCRUD.update_task_status(db, task_id, "running")

        class MidStepCancellingSkill:
            skill_id = "test.midcancel"
            name = "执行中被停止"
            description = "fake"

            def execute(self, context, step):
                # 模拟用户在步骤执行中点击停止：工作线程内直写 sqlite（同步驱动）
                import sqlite3
                conn = sqlite3.connect(db_path, timeout=10)
                conn.execute("UPDATE report_tasks SET status='cancelled' WHERE id=?", (task_id,))
                conn.commit()
                conn.close()
                return SkillResult(output="被停止步骤的产物")

        pool = SkillPool()
        pool.register(MidStepCancellingSkill())
        steps = [PipelineStep(id="step_y", name="Y", skill_id="test.midcancel", input_keys=[], output_key="out_y")]
        plan = PipelinePlan(id="p1", task_id=task_id, steps=steps)

        async def _noop_publish(*args, **kwargs):
            return None

        monkeypatch.setattr(exec_mod.event_bus, "publish", _noop_publish)
        monkeypatch.setattr(exec_mod.event_bus, "publish_sync", lambda *a, **k: None)
        _install_fake_db_module(monkeypatch, Session)

        async with Session() as db:
            executor = PipelineExecutor(plan, pool, db, publish_events=False, run_seq=1)
            context = PipelineContext(task_id=task_id, requirement="r", artifacts={})
            loop = asyncio.get_running_loop()
            context.cancel_check = CancelProbe(task_id, loop, run_seq=1, interval=10.0)
            await executor.execute(context)

        assert executor._cancelled is True
        async with Session() as db:
            rows = (await db.execute(
                select(AgentNode).where(AgentNode.task_id == task_id, AgentNode.node_id == "step_y")
            )).scalars().all()
            cancel_rows = [n for n in rows if n.status == "cancelled"]
            assert cancel_rows, f"step_y 无 cancelled 节点: {[n.status for n in rows]}"
            assert cancel_rows[0].completed_at is not None
            art = await ArtifactCRUD.get_artifact_by_step(db, task_id, "step_y")
            assert art is None, "步骤内取消后产物不应落库"

    @pytest.mark.asyncio
    async def test_non_probe_cancel_callback_still_compatible(self, db_engine, monkeypatch):
        """兼容性：非 CancelProbe 自定义回调（如测试 lambda）仍走同步检查。"""
        import pipeline.executor as exec_mod
        from pipeline.executor import PipelineExecutor
        from pipeline.skill_pool import SkillPool
        from pipeline.types import PipelineContext, PipelinePlan, PipelineStep

        Session = async_sessionmaker(db_engine, expire_on_commit=False)
        async with Session() as db:
            task = await ReportCRUD.create_task(
                db, user_id=1, title="t", requirement="r", dag_plan={"run_seq": 1},
            )
            task_id = task.id
            await ReportCRUD.update_task_status(db, task_id, "running")

        class PlainSkill:
            skill_id = "test.plain"
            name = "普通"
            description = "fake"

            def execute(self, context, step):
                return SkillResult(output="x")

        pool = SkillPool()
        pool.register(PlainSkill())
        steps = [PipelineStep(id="step_z", name="Z", skill_id="test.plain", input_keys=[], output_key="out_z")]
        plan = PipelinePlan(id="p1", task_id=task_id, steps=steps)

        async def _noop_publish(*args, **kwargs):
            return None

        monkeypatch.setattr(exec_mod.event_bus, "publish", _noop_publish)
        monkeypatch.setattr(exec_mod.event_bus, "publish_sync", lambda *a, **k: None)
        _install_fake_db_module(monkeypatch, Session)

        async with Session() as db:
            executor = PipelineExecutor(plan, pool, db, publish_events=False, run_seq=1)
            context = PipelineContext(task_id=task_id, requirement="r", artifacts={})
            context.cancel_check = lambda: True  # 自定义回调始终命中
            await executor.execute(context)

        assert executor._cancelled is True
        async with Session() as db:
            art = await ArtifactCRUD.get_artifact_by_step(db, task_id, "step_z")
            assert art is None

