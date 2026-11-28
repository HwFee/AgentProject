import re
from datetime import datetime
from typing import List, Tuple

from pipeline.types import PipelineContext, PipelineStep, SkillResult
from services.llm_client import DeepSeekClient
from services.model_router import ModelRouter


def _sum_usage(acc: dict, usage: dict) -> dict:
    if not usage:
        return acc
    for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
        acc[k] = int(acc.get(k, 0)) + int(usage.get(k, 0) or 0)
    return acc


class ReportDraftSkill:
    skill_id = "writing.draft_report"
    name = "撰写初稿"
    description = "基于大纲、研究资料和数据分析分章节深度撰写报告初稿"

    SYSTEM_PROMPT = """你是一个专业的报告撰写专家，擅长将研究素材转化为结构清晰、内容详实、有数据支撑的分析报告。

# 撰写规范
1. 使用 Markdown 格式输出
2. 语言专业、客观、流畅，避免空洞套话
3. 严格基于提供的素材撰写，关键数据与观点必须在句末标注来源编号 [1]、[2] 等
4. 适当使用 Markdown 表格、列表、Mermaid 流程图或图表引用增强可读性
5. 若素材中提供了分析图表 Markdown 图片链接（如 ![...](/static/...)），请将其合理嵌入对应段落
6. 用中文撰写

# 注意事项
- 不要输出 "```markdown" 外层包裹标记
- 不要在报告中解释你的写作过程"""

    def __init__(self):
        self.client = DeepSeekClient()

    def _extract_outline_sections(self, outline: str) -> List[Tuple[str, str]]:
        """从大纲提取 H2（## ）章节标题及其子要点"""
        if not outline:
            return []
        lines = outline.splitlines()
        sections: List[Tuple[str, List[str]]] = []
        current_title: str | None = None
        current_body: List[str] = []

        for line in lines:
            m = re.match(r"^##\s+(.+)$", line.strip())
            if m:
                if current_title is not None:
                    sections.append((current_title, current_body))
                current_title = m.group(1).strip()
                current_body = []
            elif current_title is not None:
                current_body.append(line)

        if current_title is not None:
            sections.append((current_title, current_body))

        return [(title, "\n".join(body).strip()) for title, body in sections if title]

    def _format_sources_brief(self, sources: list) -> str:
        if not sources:
            return ""
        lines = ["## 可用引用来源清单（请在正文关键论据后使用 [N] 标注）"]
        for s in sources:
            idx = s.get("citation_index")
            title = s.get("title", "")
            url = s.get("url") or s.get("link") or ""
            excerpt = (s.get("fetched_excerpt") or s.get("snippet") or "")[:300]
            lines.append(f"[{idx}] {title} ({url})\n    摘录：{excerpt}")
        return "\n".join(lines)

    def _format_sources_appendix(self, sources: list) -> str:
        if not sources:
            return ""
        lines = ["## 参考来源", ""]
        for s in sources:
            idx = s.get("citation_index")
            title = s.get("title", "未知标题")
            url = s.get("url") or s.get("link") or ""
            domain = s.get("domain") or ""
            label = f"{title}（{domain}）" if domain else title
            lines.append(f"[{idx}] [{label}]({url})" if url else f"[{idx}] {label}")
        return "\n".join(lines)

    def execute(self, context: PipelineContext, step: PipelineStep) -> SkillResult:
        title = context.artifacts.get("title") or "技术分析报告"
        outline = context.artifacts.get("report_outline", "")
        research_notes = context.artifacts.get("research_notes", "")
        data_insights = context.artifacts.get("data_insights", "")
        chart_markdown = context.artifacts.get("chart_markdown", "")
        sources = context.artifacts.get("sources") or []
        mode = (step.config or {}).get("mode") or context.artifacts.get("mode", "generate")

        sections = self._extract_outline_sections(outline)
        sources_brief = self._format_sources_brief(sources)
        model = ModelRouter.select("write")
        total_usage: dict = {}
        started = datetime.utcnow()

        def _stream_callback(delta: str):
            context.emit_delta({
                "step_id": step.id,
                "logical_name": "初稿",
                "delta": delta,
            })

        # 当大纲包含 >=2 个 H2 章节时，启用分章节长文撰写引擎
        if len(sections) >= 2:
            parts: List[str] = [f"# {title}\n"]
            if context.delta_callback:
                context.emit_delta({"step_id": step.id, "logical_name": "初稿", "delta": f"# {title}\n\n"})

            # 1. 撰写执行摘要
            summary_prompt = (
                f"报告标题：{title}\n生成模式：{mode}\n\n"
                f"完整大纲：\n{outline[:2000]}\n\n"
                f"研究资料摘要：\n{research_notes[:2500]}\n\n"
                "请撰写报告开篇的「## 摘要」章节（250-400字，概括核心发现、数据洞察与结论方向），"
                "只输出 `## 摘要` 及其正文，不要输出其他章节。"
            )
            context.check_cancelled()
            summary_resp = self.client.chat_stream_sync(
                messages=[
                    {"role": "system", "content": self.SYSTEM_PROMPT},
                    {"role": "user", "content": summary_prompt},
                ],
                model=model,
                on_delta=_stream_callback if context.delta_callback else None,
                cancel_check=context.cancel_check,
            )
            _sum_usage(total_usage, summary_resp.get("usage", {}))
            summary_text = self._strip_markdown_fences(summary_resp.get("content", ""))
            if summary_text:
                parts.append(summary_text)

            # 2. 逐章节深度撰写
            rolling_recap: List[str] = []
            for idx, (sec_title, sec_points) in enumerate(sections, 1):
                context.check_cancelled()
                if "参考" in sec_title or "文献" in sec_title:
                    continue
                recap_text = "\n".join(rolling_recap[-4:]) if rolling_recap else "（首节）"
                sec_prompt = (
                    f"报告标题：{title}（模式：{mode}）\n"
                    f"当前撰写第 {idx}/{len(sections)} 节：`## {sec_title}`\n"
                    f"本节大纲要点：\n{sec_points or '围绕该主题展开深度分析'}\n\n"
                    f"已撰写前文要点回顾（请保持连贯，避免重复）：\n{recap_text}\n\n"
                    f"研究素材：\n{research_notes[:3500]}\n\n"
                )
                if data_insights:
                    sec_prompt += f"数据分析洞察：\n{data_insights[:2000]}\n\n"
                if chart_markdown:
                    sec_prompt += f"可用数据分析图表（如与本节相关请嵌入正文）：\n{chart_markdown}\n\n"
                if sources_brief:
                    sec_prompt += f"{sources_brief[:2500]}\n\n"
                sec_prompt += (
                    f"请深度撰写 `## {sec_title}` 完整内容（600-1200字，包含具体数据、案例或表格，"
                    "使用 `###` 子标题组织内容，关键论据标注 [N]）。请以 `## {sec_title}` 开头直接输出本节正文。"
                ).replace("{sec_title}", sec_title)

                sec_resp = self.client.chat_stream_sync(
                    messages=[
                        {"role": "system", "content": self.SYSTEM_PROMPT},
                        {"role": "user", "content": sec_prompt},
                    ],
                    model=model,
                    on_delta=_stream_callback if context.delta_callback else None,
                    cancel_check=context.cancel_check,
                )
                _sum_usage(total_usage, sec_resp.get("usage", {}))
                sec_content = self._strip_markdown_fences(sec_resp.get("content", ""))
                if sec_content:
                    parts.append(sec_content)
                    rolling_recap.append(f"- {sec_title}：{sec_content[:220].replace(chr(10), ' ')}")
                    if context.delta_callback:
                        context.emit_delta({"step_id": step.id, "logical_name": "初稿", "delta": "\n\n"})

                context.record_tool_event({
                    "event_type": "create_file",
                    "title": f"撰写章节 {sec_title}",
                    "description": f"完成第 {idx}/{len(sections)} 节（{len(sec_content)} 字）",
                    "status": "completed",
                    "input_data": {"section": sec_title, "index": idx},
                    "output_data": {"length": len(sec_content)},
                    "started_at": None,
                    "completed_at": datetime.utcnow(),
                }, step_id=step.id)

            appendix = self._format_sources_appendix(sources)
            if appendix:
                parts.append(appendix)

            content = "\n\n".join(parts)
        else:
            # 兜底单轮撰写
            material_parts = []
            if outline:
                material_parts.append(f"## 报告大纲\n{outline}")
            if research_notes:
                material_parts.append(f"## 研究资料\n{research_notes}")
            if data_insights:
                material_parts.append(f"## 数据分析\n{data_insights}")
            if chart_markdown:
                material_parts.append(f"## 可用图表\n{chart_markdown}")
            if sources_brief:
                material_parts.append(sources_brief)

            material = "\n\n".join(material_parts) or "（未获取到有效研究素材，请基于需求撰写框架性报告）"
            context.check_cancelled()
            response = self.client.chat_stream_sync(
                messages=[
                    {"role": "system", "content": self.SYSTEM_PROMPT},
                    {"role": "user", "content": f"请基于以下素材撰写报告《{title}》：\n\n{material}"},
                ],
                model=model,
                on_delta=_stream_callback if context.delta_callback else None,
                cancel_check=context.cancel_check,
            )
            total_usage = response.get("usage", {})
            content = self._strip_markdown_fences(response.get("content", ""))

        context.record_tool_event({
            "event_type": "create_file",
            "title": "创建 初稿.md",
            "description": f"生成报告初稿，共 {len(content)} 字（分节数: {len(sections)}）",
            "status": "completed",
            "input_data": {
                "has_outline": bool(outline),
                "has_research": bool(research_notes),
                "has_data": bool(data_insights),
                "section_count": len(sections),
            },
            "output_data": {"filename": "初稿.md", "length": len(content)},
            "started_at": started,
            "completed_at": datetime.utcnow(),
        }, step_id=step.id)

        return SkillResult(
            output=content,
            token_usage=total_usage,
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
