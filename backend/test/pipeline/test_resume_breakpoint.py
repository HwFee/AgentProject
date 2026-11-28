# -*- coding: utf-8 -*-
"""断点恢复（/resume 背后的 _resume_report_async）集成测试：

- 已完成前 N 步后取消 → 恢复时跳过前 N 步，从 ReportArtifact/ReportSource 重建上下文，只执行剩余步骤
- awaiting_approval 停止后恢复 → 回到大纲确认态，不自动跑后续步骤
"""
import asyncio
import os
import sys
import tempfile
import types
import unittest.mock as mock_mod

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import models  # noqa: F401
from crud.artifact import ArtifactCRUD
from crud.report import ReportCRUD
from models.base import Base
from models.report import AgentNode, ReportSource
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


ARTIFACT_CONF = {
    "requirement_intake": ("normalized_requirement", "需求解析", "需求解析.json", "json"),
    "outline_plan": ("report_outline", "报告大纲", "报告大纲.md", "markdown"),
    "research_collect": ("research_notes", "资料摘要", "资料摘要.md", "markdown"),
}


class RecordingSkill:
    """记录调用次数的假 Skill，按 skill_id 分发输出。"""

    def __init__(self, skill_id, name, output, extra_artifacts=None):
        self.skill_id = skill_id
        self.name = name
        self.description = "fake"
        self.output = output
        self.extra_artifacts = extra_artifacts or {}
        self.calls = 0
        self.seen_context_keys = []

    def execute(self, context, step):
        self.calls += 1
        self.seen_context_keys.append(sorted(context.artifacts.keys()))
        return SkillResult(output=self.output, artifacts=dict(self.extra_artifacts))


def _build_fake_pool(tracked: dict):
    from pipeline.skill_pool import SkillPool

    pool = SkillPool()
    for skill in tracked.values():
        pool.register(skill)
    return pool


async def _seed_partial_task(db, dag_plan) -> int:
    """种下完成 需求理解/大纲/资料收集 三步后取消的任务现场。"""
    task = await ReportCRUD.create_task(
        db, user_id=1, title="断点测试", requirement="写一份 AI 报告", dag_plan=dag_plan
    )
    task_id = task.id

    contents = {
        "requirement_intake": '{"title": "AI 报告", "normalized_text": "需求"}',
        "outline_plan": "# AI 报告\n\n## 第一章\n\n## 第二章",
        "research_collect": "研究摘要：AI 发展迅速 [1]",
    }
    for step_id, (_, logical, filename, atype) in ARTIFACT_CONF.items():
        art = await ArtifactCRUD.create_artifact(
            db=db,
            report_id=task_id,
            step_id=step_id,
            skill_id=step_id,
            logical_name=logical,
            filename=filename,
            artifact_type=atype,
            content=contents[step_id],
            source_type="initial_generation",
            change_reason="seed",
            created_by="test",
        )
        node = AgentNode(
            task_id=task_id, node_id=step_id, agent_type=step_id,
            model_used="deepseek", status="completed",
        )
        db.add(node)

    # draft_report 节点为 cancelled（被中断），且无产物 → 必须重跑
    db.add(AgentNode(
        task_id=task_id, node_id="draft_report", agent_type="writing.draft_report",
        model_used="deepseek", status="cancelled",
    ))

    # 引用来源两行
    db.add(ReportSource(
        report_id=task_id, citation_index=1, title="来源一", url="http://a.example.com",
        domain="a.example.com", snippet="s1", fetched_excerpt="e1", step_id="research_collect",
    ))
    db.add(ReportSource(
        report_id=task_id, citation_index=2, title="来源二", url="http://b.example.com",
        domain="b.example.com", snippet="s2", fetched_excerpt="e2", step_id="research_collect",
    ))
    await db.commit()
    return task_id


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


class TestResumeBreakpoint:
    @pytest.mark.asyncio
    async def test_resume_skips_completed_steps_and_finishes(self, db_engine, monkeypatch):
        Session = async_sessionmaker(db_engine, expire_on_commit=False)
        async with Session() as db:
            task_id = await _seed_partial_task(db, dag_plan={"run_seq": 2, "auto_approve": True})
            await ReportCRUD.update_task_status(db, task_id, "cancelled")
            # 模拟 /resume 端点：递增 run_seq + 状态置 running
            async with Session() as db2:
                t = await ReportCRUD.get_task(db2, task_id)
                dag = dict(t.dag_plan or {})
                dag["run_seq"] = 3
                t.dag_plan = dag
                t.status = "running"
                await db2.commit()

        tracked = _make_tracked_skills()

        import workers.report_worker as worker_mod

        monkeypatch.setattr(worker_mod, "_build_skill_pool", lambda: _build_fake_pool(tracked))

        fake_module = types.ModuleType("config.database")
        fake_module.WorkerSession = Session

        async def _noop_publish(*args, **kwargs):
            return None

        with mock_mod.patch.dict(sys.modules, {"config.database": fake_module}):
            monkeypatch.setattr(worker_mod.event_bus, "publish", _noop_publish)
            monkeypatch.setattr(worker_mod.event_bus, "publish_sync", lambda *a, **k: None)
            import pipeline.executor as exec_mod
            monkeypatch.setattr(exec_mod.event_bus, "publish", _noop_publish)
            monkeypatch.setattr(exec_mod.event_bus, "publish_sync", lambda *a, **k: None)

            worker_mod._tables_ensured = True  # 跳过 create_all（桩模块无 async_engine）
            result = await worker_mod._resume_report_async(task_id)

        assert result is True
        # 前三步未重跑
        assert tracked["requirement.intake"].calls == 0
        assert tracked["planning.outline"].calls == 0
        assert tracked["research.collect"].calls == 0
        # 剩余步骤各执行一次
        assert tracked["writing.draft_report"].calls == 1
        assert tracked["writing.de_ai_polish"].calls == 1
        assert tracked["export.report_files"].calls == 1

        # 上下文重建验证：draft 步骤看到了恢复的研究笔记/大纲/引用来源
        draft_seen = tracked["writing.draft_report"].seen_context_keys[0]
        assert "research_notes" in draft_seen
        assert "report_outline" in draft_seen
        assert "sources" in draft_seen

        # 任务最终 completed 且写入了润色稿
        async with Session() as db:
            status = await ReportCRUD.get_task_status(db, task_id)
            assert status == "completed"
            t = await ReportCRUD.get_task(db, task_id)
            assert t.final_report_md and "润色稿正文" in t.final_report_md

    @pytest.mark.asyncio
    async def test_resume_returns_to_awaiting_approval_when_paused_at_outline(self, db_engine, monkeypatch):
        Session = async_sessionmaker(db_engine, expire_on_commit=False)
        async with Session() as db:
            task_id = await _seed_partial_task(
                db, dag_plan={"run_seq": 1, "auto_approve": False, "paused_after_step": "outline_plan"}
            )
            async with Session() as db2:
                t = await ReportCRUD.get_task(db2, task_id)
                dag = dict(t.dag_plan or {})
                dag["run_seq"] = 2
                t.dag_plan = dag
                t.status = "awaiting_approval"
                await db2.commit()

        tracked = _make_tracked_skills()

        import workers.report_worker as worker_mod

        monkeypatch.setattr(worker_mod, "_build_skill_pool", lambda: _build_fake_pool(tracked))

        fake_module = types.ModuleType("config.database")
        fake_module.WorkerSession = Session

        async def _noop_publish(*args, **kwargs):
            return None

        with mock_mod.patch.dict(sys.modules, {"config.database": fake_module}):
            monkeypatch.setattr(worker_mod.event_bus, "publish", _noop_publish)
            monkeypatch.setattr(worker_mod.event_bus, "publish_sync", lambda *a, **k: None)
            worker_mod._tables_ensured = True

            result = await worker_mod._resume_report_async(task_id)

        assert result is True
        # 不自动跑任何后续步骤
        assert tracked["writing.draft_report"].calls == 0
        # 回到大纲确认态
        async with Session() as db:
            assert await ReportCRUD.get_task_status(db, task_id) == "awaiting_approval"
