import json
import re
from datetime import datetime
from typing import Any, Dict

from pipeline.types import PipelineContext, PipelineStep, SkillResult
from services.llm_client import DeepSeekClient
from services.model_router import ModelRouter


class QualityReviewSkill:
    skill_id = "review.quality_check"
    name = "质量检查"
    description = "检查报告是否满足需求，给出结构化5维质量评分与自动修订建议"

    SYSTEM_PROMPT = """你是一个严格的质量评审专家，请对报告进行 5 维质量检查。

# 检查维度（每项满分 10 分）
1. **需求匹配度**（requirement_match）：报告是否完整覆盖核心需求
2. **内容深度**（content_depth）：分析是否深入，是否有独到见解
3. **结构质量**（structure_quality）：逻辑是否清晰，章节安排是否合理
4. **数据准确性**（data_accuracy）：数据引用、来源编号 [N] 是否规范可信
5. **表达质量**（expression_quality）：语言是否专业自然，是否消除 AI 套话

# 输出格式
先输出可读的 Markdown 评审意见，并在**最后**附加一段严格的 JSON 代码块（便于系统解析触发自动修订）：

```markdown
## 质量检查报告

### 评分
- 需求匹配度：X/10
- 内容深度：X/10
- 结构质量：X/10
- 数据准确性：X/10
- 表达质量：X/10
- 总分：XX/50

### 优点
- ...

### 需要改进
- ...

### 结论
PASS / NEEDS_REVISION
```

```json
{
  "scores": {
    "requirement_match": 8,
    "content_depth": 8,
    "structure_quality": 8,
    "data_accuracy": 8,
    "expression_quality": 8
  },
  "total_score": 40,
  "verdict": "PASS",
  "strengths": ["..."],
  "improvements": ["..."],
  "revision_instructions": ["若为 NEEDS_REVISION，给出具体可执行的修改指令"]
}
```

# 要求
- 客观公正；总分 >= 35 为 PASS，总分 < 35 为 NEEDS_REVISION
- 用中文撰写"""

    def __init__(self):
        self.client = DeepSeekClient()

    def execute(self, context: PipelineContext, step: PipelineStep) -> SkillResult:
        context.check_cancelled()
        report = context.artifacts.get("polished_report") or context.artifacts.get("draft_report", "")
        requirement = context.artifacts.get("normalized_requirement", context.requirement)

        started = datetime.utcnow()
        messages = [
            {"role": "system", "content": self.SYSTEM_PROMPT},
            {"role": "user", "content": f"用户需求：\n{requirement}\n\n报告内容：\n{report}\n\n请进行质量检查："},
        ]

        model = ModelRouter.select("review")
        if context.cancel_check is not None:
            response = self.client.chat_stream_sync(
                messages=messages, model=model,
                on_delta=None, cancel_check=context.cancel_check,
            )
        else:
            response = self.client.chat_sync(messages=messages, model=model)

        content = response.get("content", "")
        structured = self._parse_structured_review(content)
        quality_passed = self._parse_quality_result(content)
        if structured.get("verdict") in ("PASS", "NEEDS_REVISION"):
            quality_passed = structured["verdict"] == "PASS"

        context.record_tool_event({
            "event_type": "review",
            "title": "质量检查完成",
            "description": f"总分 {structured.get('total_score', '-')}/50，检查{'通过' if quality_passed else '需修订'}",
            "status": "completed",
            "input_data": {"report_length": len(report)},
            "output_data": {
                "passed": quality_passed,
                "scores": structured.get("scores"),
                "total_score": structured.get("total_score"),
                "strengths": structured.get("strengths", []),
                "improvements": structured.get("improvements", []),
                "summary": content[:300],
            },
            "started_at": started,
            "completed_at": datetime.utcnow(),
        }, step_id=step.id)

        return SkillResult(
            output=content,
            artifacts={
                "quality_passed": quality_passed,
                "quality_report": content,
                "quality_scores": structured,
                "revision_instructions": "\n".join(structured.get("revision_instructions") or structured.get("improvements") or []),
            },
            token_usage=response.get("usage", {}),
        )

    def _parse_quality_result(self, content: str) -> bool:
        content_upper = content.upper()
        if "NEEDS_REVISION" in content_upper:
            return False
        if "PASS" in content_upper:
            return True
        return True

    def _parse_structured_review(self, content: str) -> Dict[str, Any]:
        """从评审输出提取结构化 5 维评分 JSON（带正则兜底）。"""
        json_matches = re.findall(r"```json\s*(\{.*?\})\s*```", content, re.DOTALL)
        for raw in reversed(json_matches):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict) and "scores" in parsed:
                    scores = parsed.get("scores") or {}
                    total = parsed.get("total_score")
                    if total is None and isinstance(scores, dict):
                        total = sum(int(v) for v in scores.values() if isinstance(v, (int, float)))
                    parsed["total_score"] = total
                    return parsed
            except Exception:
                continue

        # 正则兜底从 Markdown 提取
        dim_map = {
            "requirement_match": r"需求匹配度[：:]\s*(\d+)\s*/\s*10",
            "content_depth": r"内容深度[：:]\s*(\d+)\s*/\s*10",
            "structure_quality": r"结构质量[：:]\s*(\d+)\s*/\s*10",
            "data_accuracy": r"数据准确性[：:]\s*(\d+)\s*/\s*10",
            "expression_quality": r"表达质量[：:]\s*(\d+)\s*/\s*10",
        }
        scores: Dict[str, int] = {}
        for key, pattern in dim_map.items():
            m = re.search(pattern, content)
            if m:
                scores[key] = max(0, min(10, int(m.group(1))))

        total_score = sum(scores.values()) if scores else None
        passed = self._parse_quality_result(content)
        return {
            "scores": scores,
            "total_score": total_score,
            "verdict": "PASS" if passed else "NEEDS_REVISION",
            "strengths": [],
            "improvements": [],
            "revision_instructions": [],
        }
