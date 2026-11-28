import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from pipeline.executor import PipelineExecutor
from pipeline.planner import PipelinePlanner
from pipeline.skill_pool import SkillPool
from pipeline.types import PipelineContext, PipelinePlan, PipelineStep, SkillResult


class SlowParallelSkill:
    def __init__(self, skill_id: str, delay: float = 0.08):
        self.skill_id = skill_id
        self.name = skill_id
        self.description = skill_id
        self.delay = delay

    def execute(self, context: PipelineContext, step: PipelineStep) -> SkillResult:
        time.sleep(self.delay)
        return SkillResult(output=f"done_{step.id}")


class FakeOutlineSkill:
    skill_id = "planning.outline"
    name = "生成大纲"
    description = "outline"

    def execute(self, context: PipelineContext, step: PipelineStep) -> SkillResult:
        return SkillResult(output="# 标题\n\n## 第一章\n要点\n\n## 第二章\n要点")


class FakeDraftSkill:
    skill_id = "writing.draft_report"
    name = "撰写初稿"
    description = "draft"

    def execute(self, context: PipelineContext, step: PipelineStep) -> SkillResult:
        return SkillResult(output="初稿正文" * 40)


class FakePolishSkill:
    skill_id = "writing.de_ai_polish"
    name = "润色"
    description = "polish"

    def __init__(self):
        self.calls = 0

    def execute(self, context: PipelineContext, step: PipelineStep) -> SkillResult:
        self.calls += 1
        instr = context.artifacts.get("quality_revision_instructions", "")
        return SkillResult(output=f"润色正文(round={self.calls}, instr={bool(instr)})" * 10)


class FakeQualitySkill:
    skill_id = "review.quality_check"
    name = "质量检查"
    description = "review"

    def __init__(self):
        self.calls = 0

    def execute(self, context: PipelineContext, step: PipelineStep) -> SkillResult:
        self.calls += 1
        if self.calls == 1:
            return SkillResult(
                output="NEEDS_REVISION",
                artifacts={
                    "quality_passed": False,
                    "quality_scores": {"total_score": 28, "verdict": "NEEDS_REVISION"},
                    "revision_instructions": "补充更多数据支撑",
                },
            )
        return SkillResult(
            output="PASS",
            artifacts={
                "quality_passed": True,
                "quality_scores": {"total_score": 44, "verdict": "PASS"},
                "revision_instructions": "",
            },
        )


class FakeExportSkill:
    skill_id = "export.report_files"
    name = "导出"
    description = "export"

    def execute(self, context: PipelineContext, step: PipelineStep) -> SkillResult:
        return SkillResult(output={"pdf_path": "a.pdf"}, artifacts={"pdf_path": "a.pdf"})


class TestPlannerModes:
    def _task(self, mode="generate", has_att=False):
        t = MagicMock()
        t.id = 10
        t.mode = mode
        t.attachments = [MagicMock()] if has_att else []
        return t

    def test_edit_mode_skips_outline_and_research(self):
        plan = PipelinePlanner().plan(self._task(mode="edit", has_att=True))
        ids = [s.id for s in plan.steps]
        assert ids == ["requirement_intake", "de_ai_polish", "quality_check", "export_files"]
        assert "outline_plan" not in ids
        assert "research_collect" not in ids

    def test_template_and_reference_modes_carry_config(self):
        for mode in ("template", "reference"):
            plan = PipelinePlanner().plan(self._task(mode=mode, has_att=True))
            assert all(s.config.get("mode") == mode for s in plan.steps)
            assert "data_analyze" in [s.id for s in plan.steps]


class TestExecutorUpgrades:
    @pytest.mark.asyncio
    async def test_parallel_layer_execution(self):
        pool = SkillPool()
        pool.register(SlowParallelSkill("s.root", delay=0.02))
        pool.register(SlowParallelSkill("s.left", delay=0.12))
        pool.register(SlowParallelSkill("s.right", delay=0.12))
        pool.register(SlowParallelSkill("s.join", delay=0.02))
        db = AsyncMock()
        db.commit = AsyncMock()

        with patch("pipeline.executor.ReportCRUD") as mock_crud, patch(
            "pipeline.executor.event_bus"
        ) as mock_bus:
            mock_node = MagicMock()
            mock_node.id = 1
            mock_crud.create_agent_node = AsyncMock(return_value=mock_node)
            mock_crud.update_node_status = AsyncMock()
            mock_crud.is_task_cancelled = AsyncMock(return_value=False)
            mock_bus.publish = AsyncMock()

            plan = PipelinePlan(
                id="p",
                task_id=1,
                steps=[
                    PipelineStep("root", "Root", "s.root", [], "r"),
                    PipelineStep("left", "Left", "s.left", ["r"], "l", depends_on=["root"]),
                    PipelineStep("right", "Right", "s.right", ["r"], "ri", depends_on=["root"]),
                    PipelineStep("join", "Join", "s.join", ["l", "ri"], "j", depends_on=["left", "right"]),
                ],
            )
            executor = PipelineExecutor(plan, pool, db)
            t0 = time.perf_counter()
            ctx = await executor.execute(PipelineContext(task_id=1, requirement="test"))
            elapsed = time.perf_counter() - t0

            assert ctx.artifacts["j"] == "done_join"
            # 并行执行 left(0.12) + right(0.12) 应显著小于串行 0.28s
            assert elapsed < 0.24

    @pytest.mark.asyncio
    async def test_hitl_pause_after_outline(self):
        pool = SkillPool()
        pool.register(FakeOutlineSkill())
        pool.register(FakeDraftSkill())
        db = AsyncMock()
        db.commit = AsyncMock()
        fake_task = MagicMock()
        fake_task.dag_plan = {}
        fake_task.status = "running"

        with patch("pipeline.executor.ReportCRUD") as mock_crud, patch(
            "pipeline.executor.event_bus"
        ) as mock_bus:
            mock_node = MagicMock()
            mock_node.id = 2
            mock_crud.create_agent_node = AsyncMock(return_value=mock_node)
            mock_crud.update_node_status = AsyncMock()
            mock_crud.is_task_cancelled = AsyncMock(return_value=False)
            mock_crud.get_task = AsyncMock(return_value=fake_task)
            mock_bus.publish = AsyncMock()

            plan = PipelinePlan(
                id="p",
                task_id=9,
                steps=[
                    PipelineStep("outline_plan", "生成大纲", "planning.outline", [], "report_outline"),
                    PipelineStep("draft_report", "撰写初稿", "writing.draft_report", ["report_outline"], "draft_report", depends_on=["outline_plan"]),
                ],
            )
            executor = PipelineExecutor(plan, pool, db, pause_after_step="outline_plan")
            ctx = await executor.execute(PipelineContext(task_id=9, requirement="test"))

            assert executor.paused_at_step == "outline_plan"
            assert fake_task.status == "awaiting_approval"
            assert "report_outline" in ctx.artifacts
            assert "draft_report" not in ctx.artifacts

    @pytest.mark.asyncio
    async def test_quality_revision_loop_runs_once(self):
        pool = SkillPool()
        polish = FakePolishSkill()
        quality = FakeQualitySkill()
        pool.register(FakeDraftSkill())
        pool.register(polish)
        pool.register(quality)
        pool.register(FakeExportSkill())
        db = AsyncMock()
        db.commit = AsyncMock()

        with patch("pipeline.executor.ReportCRUD") as mock_crud, patch(
            "pipeline.executor.event_bus"
        ) as mock_bus:
            mock_node = MagicMock()
            mock_node.id = 3
            mock_crud.create_agent_node = AsyncMock(return_value=mock_node)
            mock_crud.update_node_status = AsyncMock()
            mock_crud.is_task_cancelled = AsyncMock(return_value=False)
            mock_bus.publish = AsyncMock()

            plan = PipelinePlan(
                id="p",
                task_id=7,
                steps=[
                    PipelineStep("draft_report", "初稿", "writing.draft_report", [], "draft_report"),
                    PipelineStep("de_ai_polish", "润色", "writing.de_ai_polish", ["draft_report"], "polished_report", depends_on=["draft_report"]),
                    PipelineStep("quality_check", "质检", "review.quality_check", ["polished_report"], "quality_report", depends_on=["de_ai_polish"]),
                    PipelineStep("export_files", "导出", "export.report_files", ["polished_report"], "exported_files", depends_on=["quality_check"]),
                ],
            )
            executor = PipelineExecutor(plan, pool, db, max_revisions=1)
            ctx = await executor.execute(PipelineContext(task_id=7, requirement="test"))

            assert polish.calls == 2
            assert quality.calls == 2
            assert ctx.artifacts["quality_passed"] is True
            assert "instr=True" in ctx.artifacts["polished_report"]
