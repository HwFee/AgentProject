import json
import re
from typing import Optional

_PLACEHOLDER_PREFIXES = (
    "撰写",
    "请撰写",
    "写一份",
    "请写",
    "帮我",
    "请帮我",
    "生成",
    "请生成",
    "围绕",
    "关于",
    "基于",
    "严格按照",
    "对上传",
)

_META_HEADINGS = {
    "报告大纲",
    "目录",
    "草稿改写",
    "最终改写",
    "改动摘要",
    "摘要",
    "执行摘要",
}


def clean_heading_title(raw: str) -> Optional[str]:
    text = (raw or "").strip()
    if not text:
        return None
    text = re.sub(r"^[#*`\s]+|[#*`\s]+$", "", text)
    text = re.sub(r"^Humanizer\s*处理结果[：:]\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(?:报告标题|标题|题目)[：:]\s*", "", text)
    if text.startswith("《") and text.endswith("》") and text.count("《") == 1:
        text = text[1:-1].strip()
    if not text or text in _META_HEADINGS or len(text) < 2:
        return None
    return text[:200]


def extract_markdown_h1_title(markdown: str) -> Optional[str]:
    if not markdown:
        return None
    in_fence = False
    for line in markdown.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r"^#\s+(.+)$", stripped)
        if m:
            cleaned = clean_heading_title(m.group(1))
            if cleaned:
                return cleaned
    return None


def extract_intake_title(raw_output: str) -> Optional[str]:
    if not raw_output:
        return None
    text = raw_output.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
    try:
        data = json.loads(text)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    for key in ("title", "topic"):
        val = data.get(key)
        if isinstance(val, str):
            cleaned = clean_heading_title(val)
            if cleaned and not cleaned.startswith(_PLACEHOLDER_PREFIXES):
                return cleaned
    return None


def extract_formal_title_from_step(step_id: str, output: object) -> Optional[str]:
    if not isinstance(output, str) or not output.strip():
        return None
    if step_id == "requirement_intake":
        return extract_intake_title(output)
    if step_id in ("outline_plan", "draft_report", "de_ai_polish"):
        return extract_markdown_h1_title(output)
    return None


def should_auto_replace_title(task: object) -> bool:
    dag = getattr(task, "dag_plan", None)
    if isinstance(dag, dict):
        if dag.get("auto_title") is False:
            return False
        if dag.get("auto_title") is True:
            return True

    title = getattr(task, "title", None)
    if not isinstance(title, str) or not title.strip():
        return True
    t = title.strip()
    if t.endswith("...") or t.startswith(_PLACEHOLDER_PREFIXES):
        return True
    req = getattr(task, "requirement", None)
    if isinstance(req, str) and req.strip():
        first_line = req.strip().splitlines()[0].strip()
        if first_line and (t == first_line or first_line.startswith(t.rstrip("."))):
            return True
    return False
