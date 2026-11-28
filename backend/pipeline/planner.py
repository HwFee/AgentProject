from models.report import ReportTask
from pipeline.types import PipelinePlan, PipelineStep

VALID_MODES = ("generate", "template", "reference", "edit")


class PipelinePlanner:
    @staticmethod
    def resolve_mode(task: ReportTask) -> str:
        raw_mode = getattr(task, "mode", "generate")
        if isinstance(raw_mode, str) and raw_mode in VALID_MODES:
            return raw_mode
        return "generate"

    def plan(self, task: ReportTask) -> PipelinePlan:
        mode = self.resolve_mode(task)
        has_attachments = bool(getattr(task, "attachments", None))

        if mode == "edit":
            steps = [
                PipelineStep(
                    id="requirement_intake",
                    name="原稿与修改诊断",
                    skill_id="requirement.intake",
                    input_keys=["requirement", "attachments"],
                    output_key="normalized_requirement",
                    config={"mode": "edit"},
                ),
                PipelineStep(
                    id="de_ai_polish",
                    name="定向精修与润色",
                    skill_id="writing.de_ai_polish",
                    input_keys=["normalized_requirement", "attachments"],
                    output_key="polished_report",
                    depends_on=["requirement_intake"],
                    config={"mode": "edit"},
                ),
                PipelineStep(
                    id="quality_check",
                    name="质量检查",
                    skill_id="review.quality_check",
                    input_keys=["polished_report", "normalized_requirement"],
                    output_key="quality_report",
                    depends_on=["de_ai_polish", "requirement_intake"],
                    config={"mode": "edit"},
                ),
                PipelineStep(
                    id="export_files",
                    name="导出文件",
                    skill_id="export.report_files",
                    input_keys=["polished_report"],
                    output_key="exported_files",
                    depends_on=["quality_check"],
                    config={"mode": "edit"},
                ),
            ]
            return PipelinePlan(id=f"pipeline_{task.id}", task_id=task.id, steps=steps)

        mode_cfg = {"mode": mode}
        steps = [
            PipelineStep(
                id="requirement_intake",
                name="需求理解",
                skill_id="requirement.intake",
                input_keys=["requirement"],
                output_key="normalized_requirement",
                config=dict(mode_cfg),
            ),
            PipelineStep(
                id="outline_plan",
                name="生成大纲",
                skill_id="planning.outline",
                input_keys=["normalized_requirement"],
                output_key="report_outline",
                depends_on=["requirement_intake"],
                config=dict(mode_cfg),
            ),
            PipelineStep(
                id="research_collect",
                name="资料收集" if mode != "reference" else "附件精读与查证",
                skill_id="research.collect",
                input_keys=["normalized_requirement", "report_outline", "attachments"],
                output_key="research_notes",
                depends_on=["outline_plan"],
                config=dict(mode_cfg),
            ),
        ]

        if has_attachments:
            steps.append(
                PipelineStep(
                    id="data_analyze",
                    name="数据分析",
                    skill_id="data.analyze",
                    input_keys=["attachments", "normalized_requirement"],
                    output_key="data_insights",
                    depends_on=["outline_plan"],
                    config=dict(mode_cfg),
                )
            )

        data_deps = ["outline_plan", "research_collect"]
        data_input_keys = ["report_outline", "research_notes"]
        if has_attachments:
            data_deps.append("data_analyze")
            data_input_keys.append("data_insights")

        steps.extend([
            PipelineStep(
                id="draft_report",
                name="撰写初稿",
                skill_id="writing.draft_report",
                input_keys=data_input_keys,
                output_key="draft_report",
                depends_on=data_deps,
                config=dict(mode_cfg),
            ),
            PipelineStep(
                id="de_ai_polish",
                name="去 AI 化润色",
                skill_id="writing.de_ai_polish",
                input_keys=["draft_report"],
                output_key="polished_report",
                depends_on=["draft_report"],
                config=dict(mode_cfg),
            ),
            PipelineStep(
                id="quality_check",
                name="质量检查",
                skill_id="review.quality_check",
                input_keys=["polished_report", "normalized_requirement"],
                output_key="quality_report",
                depends_on=["de_ai_polish", "requirement_intake"],
                config=dict(mode_cfg),
            ),
            PipelineStep(
                id="export_files",
                name="导出文件",
                skill_id="export.report_files",
                input_keys=["polished_report"],
                output_key="exported_files",
                depends_on=["quality_check"],
                config=dict(mode_cfg),
            ),
        ])

        return PipelinePlan(
            id=f"pipeline_{task.id}",
            task_id=task.id,
            steps=steps,
        )
