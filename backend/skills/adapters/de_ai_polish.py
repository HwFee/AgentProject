from datetime import datetime

from pipeline.types import PipelineContext, PipelineStep, SkillResult
from services.llm_client import DeepSeekClient
from services.model_router import ModelRouter
from skills.adapters.requirement_intake import _pick_primary_attachment


class DeAiPolishSkill:
    skill_id = "writing.de_ai_polish"
    name = "去 AI 化润色"
    description = "将报告润色为自然专业风格，并支持质检定向修订与原稿精修"

    SYSTEM_PROMPT = """你是一个资深的文字编辑，擅长将 AI 生成的文本改写为自然、专业的人类写作风格。

# 改写原则
1. 消除 AI 痕迹：去掉"首先...其次...最后"等机械连接词
2. 增加变化：句式长短交替，避免每段都是相同结构
3. 增强观点性：适当加入判断性语言，不要每句都是中性描述
4. 保留事实与证据：严格保留文中的引用编号 [1]、[2]、数据分析图表图片链接 `![...](/static/...)`、Mermaid 与 JSON 图表块，不得删改事实数据
5. 去掉冗余：删除不必要的过渡句和总结句

# 需要消除的 AI 特征
- "值得注意的是"、"需要指出的是"、"综上所述"、"总而言之"、"在当今...的背景下"、"随着...的发展"

# 要求
- 保持信息量不减少、Markdown 结构与图表完整
- 直接输出改写后的完整报告正文，严禁输出任何改写说明、AI 痕迹识别表、改动摘要、草稿对比或类似"Humanizer 处理结果"的过程信息；第一行必须是报告本身的标题"""

    def __init__(self):
        self.client = DeepSeekClient()

    def execute(self, context: PipelineContext, step: PipelineStep) -> SkillResult:
        mode = (step.config or {}).get("mode") or context.artifacts.get("mode", "generate")
        revision_instructions = context.artifacts.get("quality_revision_instructions")
        draft = context.artifacts.get("draft_report", "")

        # edit 模式下优先取待精修原稿附件
        if mode == "edit" and not draft:
            primary = _pick_primary_attachment(context)
            if primary and primary.get("content"):
                draft = primary["content"]

        if not draft or (len(draft) < 100 and mode != "edit"):
            context.record_tool_event({
                "event_type": "edit_file",
                "title": "更新 润色稿.md",
                "description": "初稿过短，跳过润色",
                "status": "completed",
                "input_data": {},
                "output_data": {"skipped": True},
                "started_at": None,
                "completed_at": datetime.utcnow(),
            }, step_id=step.id)
            return SkillResult(output=draft, token_usage={})

        started = datetime.utcnow()
        if revision_instructions:
            user_content = (
                "请严格按照以下质量检查改进意见，对报告进行定向修订与润色（保留全部有效引用编号 [N] 与图表）：\n\n"
                f"## 改进要求\n{revision_instructions}\n\n"
                f"## 原报告内容\n{draft}"
            )
            action_label = "质检定向修订"
        elif mode == "edit":
            req_text = context.artifacts.get("requirement", context.requirement)
            user_content = (
                f"请根据用户修改诉求对原稿进行精修与重构：\n\n"
                f"## 修改诉求\n{req_text}\n\n"
                f"## 原稿内容\n{draft}"
            )
            action_label = "原稿定向精修"
        else:
            user_content = f"请改写以下报告，使其更像人类专业写手的作品（完整保留 [N] 引用与图表）：\n\n{draft}"
            action_label = "去 AI 化润色"

        messages = [
            {"role": "system", "content": self.SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]

        model = ModelRouter.select("write")

        def _on_delta(delta: str):
            context.emit_delta({
                "step_id": step.id,
                "logical_name": "润色稿",
                "delta": delta,
            })

        response = self.client.chat_stream_sync(
            messages=messages,
            model=model,
            on_delta=_on_delta if context.delta_callback else None,
            cancel_check=context.cancel_check,
        )

        content = response.get("content", draft)
        content = self._strip_markdown_fences(content)

        context.record_tool_event({
            "event_type": "edit_file",
            "title": "更新 润色稿.md",
            "description": f"{action_label}完成，{len(draft)} → {len(content)} 字",
            "status": "completed",
            "input_data": {"original_length": len(draft), "action": action_label},
            "output_data": {"filename": "润色稿.md", "length": len(content)},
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
