import asyncio
import hashlib
import io
import json
import logging
import os
import re
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
IMAGES_BASE_DIR = BACKEND_DIR / "images"

IMAGE_MD_RE = re.compile(r"^(?:[-*+]\s+)?!\[(.*?)\]\(([^)]+)\)\s*$")
INLINE_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")

# 缓存最近渲染的 Mermaid / Recharts PNG 字节，使连续导出 PDF + DOCX 时复用同一渲染结果
_DIAGRAM_PNG_CACHE: "OrderedDict[str, bytes]" = OrderedDict()
_DIAGRAM_CACHE_MAX = 64

_CHART_COLORS = ["#0066CC", "#299764", "#D97706", "#DC2626", "#6A6A6A"]

# 常见彩色 Emoji 到可读矢量符号的归一化映射（避免 PDF 字体缺字显示方框或整行丢失）
_PDF_EMOJI_FALLBACK = {
    "\u2705": "✓ ",   # ✅
    "\u274c": "× ",   # ❌
    "\u26a0": "▲ ",   # ⚠
    "\U0001f7e2": "● ",  # 🟢
    "\U0001f534": "● ",  # 🔴
    "\U0001f7e1": "● ",  # 🟡
}


def _cache_get(key: str) -> Optional[bytes]:
    val = _DIAGRAM_PNG_CACHE.get(key)
    if val is not None:
        _DIAGRAM_PNG_CACHE.move_to_end(key)
    return val


def _cache_put(key: str, data: bytes) -> None:
    _DIAGRAM_PNG_CACHE[key] = data
    _DIAGRAM_PNG_CACHE.move_to_end(key)
    while len(_DIAGRAM_PNG_CACHE) > _DIAGRAM_CACHE_MAX:
        _DIAGRAM_PNG_CACHE.popitem(last=False)


class ExportService:
    """报告导出服务：Markdown → PDF / DOCX（完整支持 Mermaid 流程图、Recharts 图表、静态图片、代码块与图标符号）"""

    @classmethod
    def _resolve_local_image(cls, url_or_path: str) -> Optional[str]:
        """将 Markdown 中的 /static/... 或相对路径解析为本地可读图片路径（与工作目录无关）"""
        raw = (url_or_path or "").strip().split(" ")[0].strip("\"'")
        if not raw or raw.startswith(("http://", "https://", "data:")):
            return None
        candidates = []
        if raw.startswith("/static/"):
            rel = raw[len("/static/"):].lstrip("/")
            candidates.append(IMAGES_BASE_DIR / rel)
            candidates.append(Path("images") / rel)
        else:
            clean = raw.lstrip("/")
            candidates.append(Path(clean))
            candidates.append(BACKEND_DIR / clean)
            candidates.append(IMAGES_BASE_DIR / clean)
            candidates.append(Path("images") / clean)

        for cand in candidates:
            if cand.is_file() and cand.suffix.lower() in (".png", ".jpg", ".jpeg"):
                return str(cand)
        return None

    @classmethod
    def _get_cjk_font(cls) -> tuple[Optional[str], Optional[str]]:
        win_fonts = os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts")
        font_candidates = [
            (os.path.join(win_fonts, "msyh.ttc"), "MicrosoftYaHei"),
            (os.path.join(win_fonts, "simsun.ttc"), "SimSun"),
            (os.path.join(win_fonts, "simhei.ttf"), "SimHei"),
            (os.path.join(win_fonts, "msyh.ttf"), "MicrosoftYaHei"),
            ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "WQY"),
            ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "NotoSansCJK"),
            ("/System/Library/Fonts/PingFang.ttc", "PingFang"),
        ]
        for path, name in font_candidates:
            if os.path.isfile(path):
                return path, name
        return None, None

    @classmethod
    def _get_symbol_font(cls) -> Optional[str]:
        win_fonts = os.path.join(os.environ.get("WINDIR", "C:/Windows"), "Fonts")
        candidates = [
            os.path.join(win_fonts, "seguisym.ttf"),
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/System/Library/Fonts/Apple Symbols.ttf",
        ]
        for path in candidates:
            if os.path.isfile(path):
                return path
        return None

    @classmethod
    def _normalize_pdf_text(cls, text: str, has_symbol_font: bool) -> str:
        if not text:
            return ""
        # 移除零宽连接符与变体选择符，防止 fpdf2 出现缺字异常
        cleaned = text.replace("\ufe0f", "").replace("\ufe0e", "").replace("\u200d", "")
        for src, dst in _PDF_EMOJI_FALLBACK.items():
            cleaned = cleaned.replace(src, dst)
        if not has_symbol_font:
            cleaned = "".join(ch for ch in cleaned if ord(ch) <= 0xFFFF)
        # 引用标记 [n] 粘连前文（去掉前置空格），降低换行散落概率
        cleaned = re.sub(r"\s+(\[\d{1,2}\])", lambda m: m.group(1), cleaned)
        return cleaned

    @classmethod
    def _strip_link_syntax(cls, text: str) -> str:
        return INLINE_LINK_RE.sub(r"\1", text)

    @classmethod
    def _is_table_separator(cls, line: str) -> bool:
        stripped = line.replace(" ", "").replace("|", "").replace("-", "").replace(":", "")
        return stripped == "" and "---" in line.replace(" ", "")

    @classmethod
    def _parse_table_row(cls, line: str) -> list[str]:
        cells = line.strip().strip("|").split("|")
        return [cls._strip_link_syntax(c.strip()) for c in cells]

    @classmethod
    def _group_lines(cls, lines: list[str]) -> list:
        """将 Markdown 按围栏代码块（mermaid / recharts / code）、表格与普通行分组"""
        blocks = []
        i = 0
        n = len(lines)
        while i < n:
            raw_line = lines[i]
            stripped = raw_line.strip()

            if stripped.startswith("```"):
                lang = stripped[3:].strip().split()[0].lower() if len(stripped) > 3 else ""
                code_lines = []
                i += 1
                while i < n and not lines[i].strip().startswith("```"):
                    code_lines.append(lines[i])
                    i += 1
                if i < n:
                    i += 1  # skip closing ```
                blocks.append(("fence", (lang, "\n".join(code_lines).strip())))
                continue

            if (
                stripped.startswith("|")
                and stripped.count("|") >= 2
                and i + 1 < n
                and cls._is_table_separator(lines[i + 1])
            ):
                table_lines = []
                while i < n and lines[i].strip().startswith("|"):
                    table_lines.append(lines[i])
                    i += 1
                blocks.append(("table", table_lines))
                continue

            blocks.append(("line", stripped))
            i += 1
        return blocks

    @classmethod
    def _render_recharts_png(cls, raw_json: str) -> Optional[bytes]:
        """使用 Matplotlib 将 ```recharts JSON 图表块离线渲染为高清 PNG"""
        cache_key = "recharts:" + hashlib.sha256(raw_json.encode("utf-8")).hexdigest()
        cached = _cache_get(cache_key)
        if cached is not None:
            return cached

        try:
            spec = json.loads(raw_json)
            if (
                not isinstance(spec, dict)
                or spec.get("type") not in ("bar", "line", "area", "pie")
                or not spec.get("xKey")
                or not isinstance(spec.get("data"), list)
                or not spec["data"]
                or not isinstance(spec.get("series"), list)
                or not spec["series"]
            ):
                return None

            import matplotlib

            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            from matplotlib import font_manager

            font_path, _ = cls._get_cjk_font()
            font_prop = font_manager.FontProperties(fname=font_path) if font_path else None

            fig, ax = plt.subplots(figsize=(7.2, 4.0), dpi=180)
            fig.patch.set_facecolor("#FFFFFF")
            ax.set_facecolor("#FFFFFF")

            chart_type = spec["type"]
            x_key = spec["xKey"]
            data = spec["data"]
            series = spec["series"]
            x_labels = [str(row.get(x_key, "")) for row in data]
            x_pos = list(range(len(x_labels)))

            if chart_type == "pie":
                s0 = series[0]
                values = [max(0.0, float(row.get(s0["key"], 0) or 0)) for row in data]
                colors = [_CHART_COLORS[idx % len(_CHART_COLORS)] for idx in range(len(values))]
                wedges, texts, autotexts = ax.pie(
                    values,
                    labels=x_labels,
                    autopct="%1.1f%%",
                    colors=colors,
                    startangle=90,
                )
                if font_prop:
                    for t in texts + autotexts:
                        t.set_fontproperties(font_prop)
            elif chart_type == "bar":
                n_series = len(series)
                bar_w = 0.72 / max(n_series, 1)
                for idx, s in enumerate(series):
                    key = s["key"]
                    label = s.get("label") or key
                    vals = [float(row.get(key, 0) or 0) for row in data]
                    offsets = [x - 0.36 + bar_w * (idx + 0.5) for x in x_pos]
                    ax.bar(offsets, vals, width=bar_w, label=label, color=_CHART_COLORS[idx % len(_CHART_COLORS)])
                ax.set_xticks(x_pos)
                ax.set_xticklabels(x_labels, fontproperties=font_prop)
                ax.grid(axis="y", linestyle="--", alpha=0.35)
            else:
                for idx, s in enumerate(series):
                    key = s["key"]
                    label = s.get("label") or key
                    vals = [float(row.get(key, 0) or 0) for row in data]
                    color = _CHART_COLORS[idx % len(_CHART_COLORS)]
                    ax.plot(x_pos, vals, marker="o", linewidth=2, label=label, color=color)
                    if chart_type == "area":
                        ax.fill_between(x_pos, vals, alpha=0.18, color=color)
                ax.set_xticks(x_pos)
                ax.set_xticklabels(x_labels, fontproperties=font_prop)
                ax.grid(True, linestyle="--", alpha=0.35)

            if chart_type != "pie":
                ax.spines["top"].set_visible(False)
                ax.spines["right"].set_visible(False)
                if len(series) > 1 or any(s.get("label") for s in series):
                    ax.legend(prop=font_prop, frameon=False)

            title = spec.get("title")
            if title:
                ax.set_title(str(title), fontproperties=font_prop, fontsize=12, pad=10, fontweight="bold")

            fig.tight_layout()
            buf = io.BytesIO()
            fig.savefig(buf, format="png", dpi=180, bbox_inches="tight", facecolor="#FFFFFF")
            plt.close(fig)
            png_bytes = buf.getvalue()
            _cache_put(cache_key, png_bytes)
            return png_bytes
        except Exception as e:
            logger.debug(f"Recharts PNG render skipped: {e}")
            return None

    @classmethod
    def _find_mermaid_bundle(cls) -> Optional[Path]:
        candidates = [
            PROJECT_ROOT / "frontend" / "node_modules" / "mermaid" / "dist" / "mermaid.min.js",
            PROJECT_ROOT / "frontend" / "node_modules" / "mermaid" / "dist" / "mermaid.js",
        ]
        for c in candidates:
            if c.is_file():
                return c
        return None

    @classmethod
    def _render_mermaid_batch_sync(cls, codes: list[str]) -> dict[str, bytes]:
        """单次启动无头浏览器批量渲染所有未缓存的 Mermaid 流程图"""
        mermaid_js = cls._find_mermaid_bundle()
        if not mermaid_js:
            return {}

        results: dict[str, bytes] = {}
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = None
                for kwargs in ({}, {"channel": "chrome"}, {"channel": "msedge"}):
                    try:
                        browser = p.chromium.launch(**kwargs)
                        break
                    except Exception:
                        continue
                if browser is None:
                    return {}

                try:
                    ctx = browser.new_context(
                        viewport={"width": 1200, "height": 900},
                        device_scale_factor=2,
                    )
                    page = ctx.new_page()
                    page.set_content(
                        '<!doctype html><html><head><meta charset="utf-8">'
                        "<style>body{margin:0;padding:24px;background:#ffffff;display:inline-block;}"
                        "#box svg{max-width:1080px;height:auto;}</style></head>"
                        '<body><div id="box"></div></body></html>'
                    )
                    page.add_script_tag(path=str(mermaid_js))
                    page.evaluate(
                        """() => {
                            window.mermaid.initialize({
                                startOnLoad: false,
                                theme: 'neutral',
                                securityLevel: 'strict',
                                fontFamily: '"Microsoft YaHei", "PingFang SC", sans-serif'
                            });
                        }"""
                    )

                    for idx, code in enumerate(codes):
                        try:
                            ok = page.evaluate(
                                """async ([id, graphCode]) => {
                                    const box = document.getElementById('box');
                                    box.innerHTML = '';
                                    const { svg } = await window.mermaid.render(id, graphCode);
                                    box.innerHTML = svg;
                                    return Boolean(box.querySelector('svg'));
                                }""",
                                [f"mmd_exp_{idx}", code],
                            )
                            if ok:
                                png_bytes = page.locator("#box").screenshot(type="png")
                                if png_bytes:
                                    results[code] = png_bytes
                        except Exception as item_err:
                            logger.debug(f"Mermaid block render skipped: {item_err}")
                finally:
                    browser.close()
        except Exception as e:
            logger.debug(f"Playwright mermaid batch render unavailable: {e}")
        return results

    @classmethod
    def _prepare_mermaid_pngs(cls, blocks: list) -> dict[str, bytes]:
        """预渲染文档内所有 Mermaid 代码块（自动兼容同步与运行中的 asyncio 事件循环）"""
        resolved: dict[str, bytes] = {}
        missing: list[str] = []
        for btype, bdata in blocks:
            if btype == "fence" and bdata[0] == "mermaid" and bdata[1]:
                code = bdata[1]
                key = "mermaid:" + hashlib.sha256(code.encode("utf-8")).hexdigest()
                cached = _cache_get(key)
                if cached is not None:
                    resolved[code] = cached
                elif code not in missing:
                    missing.append(code)

        if not missing:
            return resolved

        try:
            asyncio.get_running_loop()
            in_async_loop = True
        except RuntimeError:
            in_async_loop = False

        if in_async_loop:
            with ThreadPoolExecutor(max_workers=1) as pool:
                rendered = pool.submit(cls._render_mermaid_batch_sync, missing).result(timeout=30)
        else:
            rendered = cls._render_mermaid_batch_sync(missing)

        for code, png_bytes in rendered.items():
            key = "mermaid:" + hashlib.sha256(code.encode("utf-8")).hexdigest()
            _cache_put(key, png_bytes)
            resolved[code] = png_bytes
        return resolved

    @classmethod
    def export_pdf(cls, markdown_content: str, output_path: str) -> Optional[str]:
        """将 Markdown 转为 PDF（使用 fpdf2，支持表格、Mermaid、Recharts、静态图片与符号字体回退）"""
        try:
            from fpdf import FPDF

            font_path, font_name = cls._get_cjk_font()
            if font_path:
                use_cjk = True
            else:
                use_cjk = False
                font_name = "Helvetica"

            sym_path = cls._get_symbol_font()

            class PDF(FPDF):
                def header(self):
                    self.set_font(font_name if use_cjk else "Helvetica", "", 9)
                    self.set_text_color(128, 128, 128)
                    self.cell(0, 8, "Report Studio", align="R", new_x="LMARGIN", new_y="NEXT")
                    self.ln(2)

                def footer(self):
                    self.set_y(-15)
                    self.set_font(font_name if use_cjk else "Helvetica", "", 9)
                    self.set_text_color(128, 128, 128)
                    self.cell(0, 10, f"Page {self.page_no()}", align="C")

            pdf = PDF()
            if use_cjk:
                pdf.add_font(font_name, "", font_path)
                pdf.add_font(font_name, "B", font_path)
                pdf.add_font(font_name, "I", font_path)
            has_symbol_font = False
            if sym_path:
                try:
                    pdf.add_font("SymbolFallback", "", sym_path)
                    pdf.set_fallback_fonts(["SymbolFallback"])
                    has_symbol_font = True
                except Exception:
                    has_symbol_font = False

            pdf.set_auto_page_break(auto=True, margin=15)
            pdf.add_page()

            lines = markdown_content.split("\n")
            blocks = cls._group_lines(lines)
            mermaid_pngs = cls._prepare_mermaid_pngs(blocks)
            active_font = font_name if use_cjk else "Helvetica"
            content_w = pdf.w - pdf.l_margin - pdf.r_margin

            for block_type, block_data in blocks:
                if block_type == "fence":
                    lang, raw_code = block_data
                    if not raw_code:
                        continue
                    png_bytes: Optional[bytes] = None
                    if lang == "mermaid":
                        png_bytes = mermaid_pngs.get(raw_code)
                    elif lang == "recharts":
                        png_bytes = cls._render_recharts_png(raw_code)

                    if png_bytes:
                        try:
                            pdf.ln(2)
                            pdf.image(io.BytesIO(png_bytes), w=min(165, content_w))
                            pdf.ln(4)
                            continue
                        except Exception as img_err:
                            logger.debug(f"PDF diagram embed skipped: {img_err}")

                    # 普通代码块或未命中渲染的兜底代码框
                    pdf.set_fill_color(245, 245, 245)
                    pdf.set_text_color(40, 40, 40)
                    pdf.set_font(active_font, "", 9)
                    safe_code = cls._normalize_pdf_text(raw_code, has_symbol_font)
                    pdf.multi_cell(content_w, 5, safe_code, border=1, fill=True, new_x="LMARGIN", new_y="NEXT")
                    pdf.ln(3)
                    continue

                if block_type == "table":
                    rows_data = []
                    for tl in block_data:
                        if cls._is_table_separator(tl):
                            continue
                        rows_data.append(
                            [cls._normalize_pdf_text(c, has_symbol_font) for c in cls._parse_table_row(tl)]
                        )
                    if not rows_data:
                        continue
                    num_cols = max(len(r) for r in rows_data)
                    # 内容加权列宽：按各列最长单元格字符数比例分配，带最小宽度兜底
                    weights = []
                    for ci in range(num_cols):
                        max_len = max(
                            (len(r[ci]) if ci < len(r) else 0) for r in rows_data
                        )
                        weights.append(max(max_len, 4))
                    total_w = sum(weights)
                    col_ws = [
                        max(content_w * w / total_w, content_w * 0.12) for w in weights
                    ]
                    scale = content_w / sum(col_ws)
                    col_ws = [w * scale for w in col_ws]
                    for ri, row_cells in enumerate(rows_data):
                        if pdf.get_y() > pdf.h - 35:
                            pdf.add_page()
                        max_h = 7.0
                        x_start = pdf.l_margin
                        y_start = pdf.get_y()
                        is_header = ri == 0
                        # 第一遍：dry_run 测量各单元格所需高度（不产生输出）
                        for ci in range(num_cols):
                            cell_text = row_cells[ci] if ci < len(row_cells) else ""
                            pdf.set_font(active_font, "B" if is_header else "", 9)
                            est_lines = pdf.multi_cell(
                                col_ws[ci] - 3, 5, cell_text, border=0,
                                dry_run=True, output="LINES",
                            )
                            max_h = max(max_h, len(est_lines) * 5 + 3)
                        # 第二遍：统一行高绘制背景/边框/文字
                        pdf.set_text_color(24, 24, 24)
                        for ci in range(num_cols):
                            cell_text = row_cells[ci] if ci < len(row_cells) else ""
                            cx = x_start + sum(col_ws[:ci])
                            if is_header:
                                pdf.set_fill_color(240, 240, 240)
                            else:
                                pdf.set_fill_color(255, 255, 255)
                            pdf.rect(cx, y_start, col_ws[ci], max_h, style="DF")
                            pdf.set_font(active_font, "B" if is_header else "", 9)
                            pdf.set_xy(cx + 1.5, y_start + 1.5)
                            pdf.multi_cell(col_ws[ci] - 3, 5, cell_text, border=0)
                        pdf.set_xy(pdf.l_margin, y_start + max_h)
                    pdf.ln(4)
                    continue

                line = block_data
                if not line or line in ("---", "***", "___"):
                    pdf.ln(3)
                    continue

                img_match = IMAGE_MD_RE.match(line)
                if img_match:
                    alt_text, img_url = img_match.group(1), img_match.group(2)
                    local_img = cls._resolve_local_image(img_url)
                    if local_img:
                        try:
                            pdf.image(local_img, w=min(165, content_w))
                            pdf.ln(2)
                            if alt_text:
                                pdf.set_font(active_font, "", 9)
                                pdf.set_text_color(106, 106, 106)
                                pdf.cell(
                                    0,
                                    6,
                                    cls._normalize_pdf_text(alt_text, has_symbol_font),
                                    align="C",
                                    new_x="LMARGIN",
                                    new_y="NEXT",
                                )
                            continue
                        except Exception:
                            pass

                clean_line = cls._normalize_pdf_text(cls._strip_link_syntax(line), has_symbol_font)
                try:
                    if clean_line.startswith("# "):
                        pdf.set_font(active_font, "B", 16)
                        pdf.set_text_color(24, 24, 24)
                        pdf.multi_cell(content_w, 9, clean_line[2:], new_x="LMARGIN", new_y="NEXT")
                        pdf.ln(2)
                    elif clean_line.startswith("## "):
                        pdf.set_font(active_font, "B", 14)
                        pdf.set_text_color(24, 24, 24)
                        pdf.multi_cell(content_w, 8, clean_line[3:], new_x="LMARGIN", new_y="NEXT")
                        pdf.ln(1)
                    elif clean_line.startswith("### "):
                        pdf.set_font(active_font, "B", 12)
                        pdf.set_text_color(40, 40, 40)
                        pdf.multi_cell(content_w, 7, clean_line[4:], new_x="LMARGIN", new_y="NEXT")
                    elif clean_line.startswith("#### "):
                        pdf.set_font(active_font, "B", 11)
                        pdf.set_text_color(55, 55, 55)
                        pdf.multi_cell(content_w, 6, clean_line[5:], new_x="LMARGIN", new_y="NEXT")
                    elif clean_line.startswith(("- ", "* ")):
                        pdf.set_text_color(24, 24, 24)
                        bullet_text = "• " + clean_line[2:]
                        cls._write_inline_pdf(pdf, bullet_text, active_font, 11, 6)
                    elif clean_line.startswith("> "):
                        pdf.set_text_color(90, 90, 90)
                        cls._write_inline_pdf(pdf, "│ " + clean_line[2:], active_font, 10, 6)
                    else:
                        pdf.set_text_color(24, 24, 24)
                        cls._write_inline_pdf(pdf, clean_line, active_font, 11, 6)
                except Exception as line_err:
                    logger.debug(f"PDF line render fallback: {line_err}, line: {clean_line[:50]}")
                    pdf.set_x(pdf.l_margin)
                    continue

            pdf.output(output_path)
            return output_path
        except Exception as e:
            logger.warning(f"PDF export failed: {e}")
            return None

    @classmethod
    def _parse_inline(cls, text: str):
        text = text.replace("`", "")
        parts = []
        i = 0
        while i < len(text):
            if text.startswith("**", i):
                end = text.find("**", i + 2)
                if end == -1:
                    i += 2
                    continue
                if end > i + 2:
                    parts.append(("bold", text[i + 2 : end]))
                i = end + 2
            elif text[i] == "*":
                end = text.find("*", i + 1)
                if end == -1:
                    i += 1
                    continue
                if end > i + 1:
                    parts.append(("italic", text[i + 1 : end]))
                i = end + 1
            else:
                next_bold = text.find("**", i)
                next_italic = text.find("*", i)
                candidates = [pos for pos in (next_bold, next_italic) if pos != -1]
                next_marker = min(candidates) if candidates else len(text)
                parts.append(("normal", text[i:next_marker]))
                i = next_marker
        return parts

    @classmethod
    def _write_inline_pdf(cls, pdf, text: str, font_name: str, size: int, line_height: float):
        parts = cls._parse_inline(text)
        for style, part_text in parts:
            if style == "bold":
                pdf.set_font(font_name, "B", size)
            elif style == "italic":
                pdf.set_font(font_name, "I", size)
            else:
                pdf.set_font(font_name, "", size)
            available = pdf.w - pdf.r_margin - pdf.get_x()
            width = pdf.get_string_width(part_text)
            if width > available and pdf.get_x() > pdf.l_margin:
                pdf.ln(line_height)
            pdf.write(line_height, part_text)
        pdf.ln(line_height)

    @classmethod
    def _set_docx_style_font(cls, style, font_name: str, font_size=None):
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        style.font.name = font_name
        if font_size:
            style.font.size = font_size
        rPr = style.element.get_or_add_rPr()
        rFonts = rPr.find(qn("w:rFonts"))
        if rFonts is None:
            rFonts = OxmlElement("w:rFonts")
            rPr.insert(0, rFonts)
        rFonts.set(qn("w:eastAsia"), font_name)

    @classmethod
    def export_docx(cls, markdown_content: str, output_path: str) -> Optional[str]:
        """将 Markdown 转为 DOCX（支持表格、Mermaid 流程图、Recharts 图表、静态图片与代码块嵌入）"""
        try:
            from docx import Document
            from docx.enum.text import WD_ALIGN_PARAGRAPH
            from docx.oxml.ns import qn
            from docx.shared import Inches, Pt, RGBColor

            doc = Document()

            _, cjk_font = cls._get_cjk_font()
            font_name = cjk_font or "Calibri"
            size_map = {
                "Normal": Pt(11),
                "Heading 1": Pt(18),
                "Heading 2": Pt(14),
                "Heading 3": Pt(12),
                "Heading 4": Pt(11),
                "List Bullet": Pt(11),
                "List Number": Pt(11),
            }
            for name, size in size_map.items():
                try:
                    cls._set_docx_style_font(doc.styles[name], font_name, size)
                except KeyError:
                    pass

            def _add_paragraph(text, style_name="Normal"):
                p = doc.add_paragraph(style=style_name)
                parts = cls._parse_inline(cls._strip_link_syntax(text))
                for style, part_text in parts:
                    run = p.add_run(part_text)
                    run.font.name = font_name
                    run.font.size = size_map.get(style_name, Pt(11))
                    if style == "bold":
                        run.bold = True
                    elif style == "italic":
                        run.italic = True
                    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), font_name)
                return p

            lines = markdown_content.split("\n")
            blocks = cls._group_lines(lines)
            mermaid_pngs = cls._prepare_mermaid_pngs(blocks)

            for block_type, block_data in blocks:
                if block_type == "fence":
                    lang, raw_code = block_data
                    if not raw_code:
                        continue
                    png_bytes: Optional[bytes] = None
                    if lang == "mermaid":
                        png_bytes = mermaid_pngs.get(raw_code)
                    elif lang == "recharts":
                        png_bytes = cls._render_recharts_png(raw_code)

                    if png_bytes:
                        try:
                            pic_para = doc.add_paragraph()
                            pic_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
                            pic_para.add_run().add_picture(io.BytesIO(png_bytes), width=Inches(5.6))
                            continue
                        except Exception as img_err:
                            logger.debug(f"DOCX diagram embed skipped: {img_err}")

                    code_para = doc.add_paragraph()
                    run = code_para.add_run(raw_code)
                    run.font.name = "Consolas"
                    run.font.size = Pt(9.5)
                    run.font.color.rgb = RGBColor(50, 50, 50)
                    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), font_name)
                    continue

                if block_type == "table":
                    rows_data = []
                    for tl in block_data:
                        if cls._is_table_separator(tl):
                            continue
                        rows_data.append(cls._parse_table_row(tl))
                    if not rows_data:
                        continue
                    num_cols = max(len(r) for r in rows_data)
                    table = doc.add_table(rows=len(rows_data), cols=num_cols)
                    table.style = "Table Grid"
                    for ri, row_cells in enumerate(rows_data):
                        for ci in range(num_cols):
                            cell = table.cell(ri, ci)
                            cell_text = row_cells[ci] if ci < len(row_cells) else ""
                            cell.text = ""
                            p = cell.paragraphs[0]
                            parts = cls._parse_inline(cell_text)
                            for style, part_text in parts:
                                run = p.add_run(part_text)
                                run.font.name = font_name
                                run.font.size = Pt(10)
                                if style == "bold" or ri == 0:
                                    run.bold = True
                                elif style == "italic":
                                    run.italic = True
                                run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), font_name)
                    doc.add_paragraph("")
                    continue

                line = block_data
                if not line or line in ("---", "***", "___"):
                    continue

                img_match = IMAGE_MD_RE.match(line)
                if img_match:
                    alt_text, img_url = img_match.group(1), img_match.group(2)
                    local_img = cls._resolve_local_image(img_url)
                    if local_img:
                        try:
                            pic_para = doc.add_paragraph()
                            pic_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
                            pic_para.add_run().add_picture(local_img, width=Inches(5.6))
                            if alt_text:
                                cap = _add_paragraph(alt_text)
                                cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                            continue
                        except Exception:
                            pass

                if line.startswith("# "):
                    _add_paragraph(line[2:], "Heading 1")
                elif line.startswith("## "):
                    _add_paragraph(line[3:], "Heading 2")
                elif line.startswith("### "):
                    _add_paragraph(line[4:], "Heading 3")
                elif line.startswith("#### "):
                    _add_paragraph(line[5:], "Heading 4")
                elif line.startswith(("- ", "* ")):
                    _add_paragraph(line[2:], "List Bullet")
                elif line.startswith("> "):
                    _add_paragraph(line[2:])
                elif line[:3].replace(".", "").isdigit() and ". " in line[:5]:
                    _add_paragraph(line.split(". ", 1)[1], "List Number")
                else:
                    _add_paragraph(line)

            doc.save(output_path)
            return output_path
        except ImportError:
            return None
        except Exception as e:
            logger.warning(f"DOCX export failed: {e}")
            return None
