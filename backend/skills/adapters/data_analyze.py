import logging
import os
import re
from datetime import datetime
from typing import Optional

from pipeline.types import PipelineContext, PipelineStep, SkillResult
from services.llm_client import DeepSeekClient
from services.model_router import ModelRouter
from tools.code_executor import CodeExecutor, SandboxUnavailable

logger = logging.getLogger(__name__)


class DataAnalyzeSkill:
    skill_id = "data.analyze"
    name = "数据分析"
    description = "表格/CSV/数据分析，生成沙箱图表与洞察"

    SYSTEM_PROMPT = """你是一个专业的数据分析师，擅长用 Python 进行数据处理和可视化分析。

# 工作流程
1. 分析附件数据文件（CSV、Excel、JSON 等）
2. 编写完整、可运行的 Python 代码，图表请保存为当前目录（/workspace）下的 PNG 文件（如 `chart_trend.png`），并使用 matplotlib 英文或兼容字体标注坐标
3. 代码执行后，print() 输出关键统计结论与生成的图表文件名

# 编码规范
- 代码必须完整可运行，使用 print() 输出关键结果
- 必须处理异常和空数据情况
- 代码块用 ```python 包裹

# 可用库
pandas, numpy, matplotlib, seaborn, openpyxl, json, csv, os, sys"""

    def __init__(self):
        self.client = DeepSeekClient()
        self.executor = CodeExecutor(timeout=60)

    def _detect_input_dir(self, attachments: list) -> Optional[str]:
        for att in attachments or []:
            if isinstance(att, dict):
                path = att.get("local_path") or att.get("file_path") or att.get("path", "")
                if path:
                    parent = os.path.dirname(path)
                    if parent and os.path.isdir(parent):
                        return parent
        return None

    def execute(self, context: PipelineContext, step: PipelineStep) -> SkillResult:
        attachments = context.artifacts.get("attachments", [])
        research_notes = context.artifacts.get("research_notes", "")
        input_dir = self._detect_input_dir(attachments)
        use_container_inputs = bool(input_dir and getattr(self.executor, "backend", "docker") == "docker")

        attachments_info = self._build_attachments_info(attachments, use_container_inputs=use_container_inputs)
        user_content = f"研究资料：\n{research_notes}\n\n{attachments_info}\n\n请编写 Python 代码完成数据分析："

        code_started = datetime.utcnow()
        messages = [
            {"role": "system", "content": self.SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]

        model = ModelRouter.select("data")
        # 保持仅传 messages 和 model 两个关键字参数（兼容既有测试 mock 签名）
        response = self.client.chat_sync(messages=messages, model=model)

        code = response.get("content", "")
        extracted_code = self._extract_code(code)

        chart_output_dir = "/".join(["images", "reports", str(context.task_id)])

        context.check_cancelled()
        if extracted_code:
            exec_started = datetime.utcnow()
            try:
                if input_dir or context.task_id:
                    exec_result = self.executor.run(
                        extracted_code,
                        input_dir=input_dir,
                        chart_output_dir=chart_output_dir,
                    )
                else:
                    exec_result = self.executor.run(extracted_code)
            except SandboxUnavailable as e:
                logger.warning("数据分析跳过代码执行：%s", e)
                exec_result = {"success": False, "output": "", "error": str(e), "skipped": True}

            if exec_result.get("skipped"):
                if "禁用" in exec_result.get("error", ""):
                    description = "代码执行沙箱已禁用，数据分析已跳过代码执行"
                else:
                    description = "代码执行沙箱不可用，数据分析已跳过代码执行"
                event_status = "skipped"
            else:
                description = (
                    "代码执行成功"
                    if exec_result.get("success")
                    else f"代码执行失败: {exec_result.get('error', '')[:80]}"
                )
                event_status = "completed" if exec_result.get("success") else "failed"

            context.record_tool_event({
                "event_type": "analyze_data",
                "title": "执行数据分析代码",
                "description": description,
                "status": event_status,
                "input_data": {"code_preview": extracted_code[:300]},
                "output_data": {
                    "output": exec_result.get("output", "")[:500],
                    "success": exec_result.get("success", False),
                    "skipped": exec_result.get("skipped", False),
                },
                "started_at": exec_started,
                "completed_at": datetime.utcnow(),
            }, step_id=step.id)
        else:
            exec_result = {"success": False, "output": "", "error": "未能提取有效代码"}

        context.check_cancelled()
        chart_files: list[str] = []
        chart_urls: list[str] = []
        if exec_result.get("success"):
            # 1. 优先收集沙箱复制出的图表文件
            for fpath in exec_result.get("chart_files") or []:
                if fpath not in chart_files:
                    chart_files.append(fpath)
            # 2. 兼容 stdout 打印路径的检测
            for line in exec_result.get("output", "").split("\n"):
                line = line.strip()
                if line.endswith((".png", ".jpg", ".jpeg", ".svg")) and os.path.exists(line):
                    if line not in chart_files:
                        chart_files.append(line)

            for fpath in chart_files:
                fname = os.path.basename(fpath)
                static_url = f"/static/reports/{context.task_id}/{fname}"
                chart_urls.append(static_url)
                context.record_tool_event({
                    "event_type": "generate_chart",
                    "title": f"生成图表 {fname}",
                    "description": f"图表地址: {static_url}",
                    "status": "completed",
                    "input_data": {},
                    "output_data": {"file": fpath, "url": static_url},
                    "started_at": None,
                    "completed_at": datetime.utcnow(),
                }, step_id=step.id)

        chart_markdown = "\n\n".join(
            f"![数据分析图表 {os.path.basename(u)}]({u})" for u in chart_urls
        )
        explanation = self._explain_results(exec_result, chart_markdown=chart_markdown)

        context.record_tool_event({
            "event_type": "create_file",
            "title": "创建 数据分析.md",
            "description": f"生成数据分析报告，包含 {len(chart_files)} 个图表",
            "status": "completed",
            "input_data": {},
            "output_data": {"filename": "数据分析.md", "chart_count": len(chart_files)},
            "started_at": code_started,
            "completed_at": datetime.utcnow(),
        }, step_id=step.id)

        return SkillResult(
            output=explanation,
            artifacts={
                "analysis_code": extracted_code,
                "chart_files": chart_files,
                "chart_markdown": chart_markdown,
            },
            token_usage=response.get("usage", {}),
        )

    def _build_attachments_info(self, attachments, use_container_inputs: bool = False) -> str:
        if not attachments:
            return ""
        lines = ["# 附件文件"]
        for i, att in enumerate(attachments, 1):
            if isinstance(att, dict):
                path = att.get("local_path") or att.get("file_path") or att.get("path", "")
                fname = att.get("filename", "")
                preview = (att.get("content") or "")[:800]
                display_path = f"/inputs/{fname}" if (use_container_inputs and fname) else path
                if display_path:
                    lines.append(f"{i}. {fname}: `{display_path}`")
                if preview:
                    lines.append(f"   内容摘要：\n{preview}")
        return "\n".join(lines)

    def _extract_code(self, content: str) -> str:
        match = re.search(r"```python\n(.*?)```", content, re.DOTALL)
        if match:
            return match.group(1).strip()
        match = re.search(r"```\n(.*?)```", content, re.DOTALL)
        if match:
            return match.group(1).strip()
        return content.strip()

    def _explain_results(self, exec_result: dict, chart_markdown: str = "") -> str:
        if exec_result.get("skipped"):
            return f"数据分析已跳过代码执行：{exec_result.get('error', '沙箱不可用')}"
        if not exec_result.get("success"):
            return f"代码执行失败：{exec_result.get('error', '未知错误')}"
        output = exec_result.get("output", "")
        if not output.strip() and not chart_markdown:
            return "代码执行成功，但没有输出内容。"
        body = f"## 分析结果\n\n```\n{output}\n```"
        if chart_markdown:
            body += f"\n\n### 可视化图表\n\n{chart_markdown}"
        return body
