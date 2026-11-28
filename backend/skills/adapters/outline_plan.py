from datetime import datetime

from pipeline.types import PipelineContext, PipelineStep, SkillResult
from services.llm_client import DeepSeekClient
from services.model_router import ModelRouter
from skills.adapters.requirement_intake import _pick_primary_attachment


class OutlinePlanSkill:
    skill_id = "planning.outline"
    name = "生成大纲"
    description = "根据需求生成报告大纲结构"

    SYSTEM_PROMPT = """你是一个报告结构规划专家。请根据需求分析结果，生成一份详细的报告大纲。

输出 Markdown 格式的大纲，包含：
1. 报告标题（一级标题 `# ...`）
2. 摘要要点（3-5个）
3. 正文章节结构（严格使用二级标题 `## 章节名` 划分 4-8 个主章节，并附三级标题与核心写作要点）
4. 结论方向

要求：
- 结构清晰，逻辑递进
- 若为 template（模板套写）模式，必须严格沿用用户提供的模板章节结构
- 用中文输出
- 直接输出 Markdown 大纲，不要解释"""

    def __init__(self):
        self.client = DeepSeekClient()

    def execute(self, context: PipelineContext, step: PipelineStep) -> SkillResult:
        context.check_cancelled()
        normalized_req = context.artifacts.get("normalized_requirement", context.requirement)
        mode = (step.config or {}).get("mode") or context.artifacts.get("mode", "generate")
        primary_att = _pick_primary_attachment(context)
        started = datetime.utcnow()

        user_prompt = f"生成模式：{mode}\n需求分析：\n\n{normalized_req}"
        if mode == "template" and primary_att:
            user_prompt += f"\n\n请严格参考以下模板结构生成大纲（{primary_att.get('filename', '')}）：\n{(primary_att.get('content') or '')[:3500]}"
        user_prompt += "\n\n请生成报告大纲："

        messages = [
            {"role": "system", "content": self.SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]

        model = ModelRouter.select("planning")
        if context.cancel_check is not None:
            response = self.client.chat_stream_sync(
                messages=messages, model=model, temperature=0.5,
                on_delta=None, cancel_check=context.cancel_check,
            )
        else:
            response = self.client.chat_sync(messages=messages, model=model, temperature=0.5)

        content = response.get("content", "")
        content = self._strip_markdown_fences(content)

        context.record_tool_event({
            "event_type": "create_file",
            "title": "创建 报告大纲.md",
            "description": f"生成报告大纲（模式: {mode}）",
            "status": "completed",
            "input_data": {"requirement_summary": normalized_req[:200], "mode": mode},
            "output_data": {"filename": "报告大纲.md", "length": len(content)},
            "started_at": started,
            "completed_at": datetime.utcnow(),
        }, step_id=step.id)

        return SkillResult(
            output=content,
            token_usage=response.get("usage", {}),
        )

    def _strip_markdown_fences(self, content: str) -> str:
        content = content.strip()
        if content.startswith("```markdown"):
            content = content[len("```markdown"):].strip()
        if content.startswith("```"):
            content = content[len("```"):].strip()
        if content.endswith("```"):
            content = content[:-len("```")].strip()
        return content
