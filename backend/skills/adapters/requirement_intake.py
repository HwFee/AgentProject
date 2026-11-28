from datetime import datetime

from pipeline.types import PipelineContext, PipelineStep, SkillResult
from services.llm_client import DeepSeekClient
from services.model_router import ModelRouter


def _pick_primary_attachment(context: PipelineContext) -> dict | None:
    attachments = context.artifacts.get("attachments") or []
    template_id = context.artifacts.get("template_file_id")
    if template_id is not None:
        for att in attachments:
            if isinstance(att, dict) and att.get("id") == template_id:
                return att
    for att in attachments:
        if isinstance(att, dict) and att.get("content"):
            return att
    return None


class RequirementIntakeSkill:
    skill_id = "requirement.intake"
    name = "需求理解"
    description = "清洗用户需求，提取目标、主题、格式、约束"

    SYSTEM_PROMPT = """你是一个需求分析专家。请分析用户的报告需求，提取以下信息并以JSON格式输出：

{
    "title": "拟定的正式报告标题（简洁专业的书名/报告名，去除『撰写一份』『帮我写』等指令前缀与书名号）",
    "topic": "报告主题",
    "objectives": ["目标1", "目标2"],
    "scope": "范围描述",
    "format": "期望格式",
    "constraints": ["约束1", "约束2"],
    "keywords": ["关键词1", "关键词2"],
    "template_structure": ["模板章节1（如有模板）"],
    "normalized_text": "整理后的完整需求描述"
}

要求：
1. 从用户输入中提取核心意图与生成模式要求
2. 补充隐含的需求维度；若提供模板或参考资料，提取其结构约束
3. 用中文输出
4. 只输出JSON，不要其他文本"""

    def __init__(self):
        self.client = DeepSeekClient()

    def execute(self, context: PipelineContext, step: PipelineStep) -> SkillResult:
        context.check_cancelled()
        requirement = context.artifacts.get("requirement", context.requirement)
        mode = (step.config or {}).get("mode") or context.artifacts.get("mode", "generate")
        primary_att = _pick_primary_attachment(context)
        started = datetime.utcnow()

        user_prompt = f"生成模式：{mode}\n报告需求：\n\n{requirement}"
        if primary_att and mode in ("template", "edit"):
            label = "主模板内容" if mode == "template" else "待精修原稿内容"
            user_prompt += f"\n\n{label}（{primary_att.get('filename', '')}）：\n{(primary_att.get('content') or '')[:3000]}"

        messages = [
            {"role": "system", "content": self.SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]

        model = ModelRouter.select("planning")
        if context.cancel_check is not None:
            response = self.client.chat_stream_sync(
                messages=messages, model=model, temperature=0.3,
                on_delta=None, cancel_check=context.cancel_check,
            )
        else:
            response = self.client.chat_sync(messages=messages, model=model, temperature=0.3)
        content = response.get("content", requirement)

        context.record_tool_event({
            "event_type": "analyze_requirement",
            "title": "分析用户需求",
            "description": f"解析报告需求（模式: {mode}），提取主题、目标和约束",
            "status": "completed",
            "input_data": {"requirement": requirement[:500], "mode": mode},
            "output_data": {"parsed": content[:500]},
            "started_at": started,
            "completed_at": datetime.utcnow(),
        }, step_id=step.id)

        return SkillResult(
            output=content,
            token_usage=response.get("usage", {}),
        )
