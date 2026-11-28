from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from urllib.parse import urlparse

from pipeline.types import PipelineContext, PipelineStep, SkillResult
from services.llm_client import DeepSeekClient
from services.model_router import ModelRouter
from tools.web_fetcher import fetch_page_excerpt
from tools.web_search import WebSearchTool


class ResearchCollectSkill:
    skill_id = "research.collect"
    name = "资料收集"
    description = "DeepSeek 网络搜索、网页正文抓取与附件精读，收集带编号引用来源"

    SYSTEM_PROMPT = """你是一个专业的研究分析师。根据用户需求、报告大纲、网页抓取正文和附件内容，撰写结构化研究摘要。

# 输出格式
按主题/大纲章节分节撰写，每个关键数据、事实或观点必须严格标注来源编号 [1]、[2] 等。
包含关键数据、事实和趋势判断。
如果搜索结果或附件不足，明确说明数据局限性。

# 注意事项
- 严禁编造数据或虚构来源编号，所有结论必须基于搜索正文、抓取摘录或附件内容
- 摘要控制在 1000-2200 字
- 用中文撰写"""

    def __init__(self):
        self.client = DeepSeekClient()
        self.search_tool = WebSearchTool()

    def execute(self, context: PipelineContext, step: PipelineStep) -> SkillResult:
        normalized_req = context.artifacts.get("normalized_requirement", context.requirement)
        report_outline = context.artifacts.get("report_outline", "")
        attachments = context.artifacts.get("attachments", [])
        mode = (step.config or {}).get("mode") or context.artifacts.get("mode", "generate")

        # reference 模式若有丰富附件，仅做少量补充检索；无附件则走常规检索
        has_rich_attachments = any(
            isinstance(a, dict) and len(a.get("content") or "") > 100 for a in attachments
        )
        run_web_search = not (mode == "reference" and has_rich_attachments)

        all_results = []
        search_queries = []
        if run_web_search:
            search_queries = self._generate_search_queries(normalized_req, report_outline, cancel_check=context.cancel_check)
            for query in search_queries:
                context.check_cancelled()
                search_started = datetime.utcnow()
                results = self.search_tool.search(
                    query,
                    num_results=5,
                    ori_question=context.requirement[:128],
                )
                all_results.extend(results)
                valid = [r for r in results if (r.get("link") or r.get("url")) and "error" not in r]
                context.record_tool_event({
                    "event_type": "search",
                    "title": f'搜索 "{query}"',
                    "description": f"找到 {len(valid)} 条结果（DeepSeek Search）",
                    "status": "completed",
                    "input_data": {"query": query},
                    "output_data": {
                        "result_count": len(valid),
                        "results": [
                            {
                                "title": r.get("title", ""),
                                "link": r.get("link") or r.get("url", ""),
                                "snippet": (r.get("snippet") or r.get("summary") or "")[:150],
                            }
                            for r in valid[:5]
                        ],
                    },
                    "started_at": search_started,
                    "completed_at": datetime.utcnow(),
                }, step_id=step.id)

        seen_links = set()
        unique_results = []
        for r in all_results:
            link = r.get("link") or r.get("url") or ""
            if link and link not in seen_links and "error" not in r:
                seen_links.add(link)
                unique_results.append(r)

        # 按 rerank_score 优先排序（若返回）
        unique_results.sort(key=lambda x: float(x.get("rerank_score") or 0.0), reverse=True)
        top_to_fetch = unique_results[:6]

        context.check_cancelled()
        fetched_map = {}
        if top_to_fetch:
            def _fetch_one(item):
                url = item.get("link") or item.get("url") or ""
                started_at = datetime.utcnow()
                res = fetch_page_excerpt(url)
                return url, item, res, started_at, datetime.utcnow()

            pool = ThreadPoolExecutor(max_workers=4)
            futures = [pool.submit(_fetch_one, item) for item in top_to_fetch]
            try:
                for fut in as_completed(futures):
                    # 每次回收 future 前检查取消；命中时取消未开始的抓取并中止后续处理
                    context.check_cancelled()
                    url, item, res, st, et = fut.result()
                    fetched_map[url] = res
                    title = res.get("title") or item.get("title") or "无标题"
                    excerpt = res.get("excerpt") or ""
                    context.record_tool_event({
                        "event_type": "read_url",
                        "title": f'抓取 "{title[:60]}"',
                        "description": (
                            f"提取正文 {len(excerpt)} 字符（DeepSeek Fetch）"
                            if res.get("ok")
                            else f"降级使用搜索摘要（{res.get('error', 'fetch failed')[:60]}）"
                        ),
                        "status": "completed" if res.get("ok") else "failed",
                        "input_data": {"url": url},
                        "output_data": {
                            "title": title,
                            "snippet": (excerpt or item.get("snippet") or "")[:240],
                            "fetched_length": len(excerpt),
                        },
                        "started_at": st,
                        "completed_at": et,
                    }, step_id=step.id)
            except BaseException:
                for f in futures:
                    f.cancel()
                pool.shutdown(wait=False, cancel_futures=True)
                raise
            else:
                pool.shutdown(wait=True)

        sources = []
        for idx, r in enumerate(unique_results[:12], 1):
            url = r.get("link") or r.get("url") or ""
            fetched = fetched_map.get(url, {})
            domain = fetched.get("domain") or ""
            if not domain and url:
                try:
                    domain = urlparse(url).netloc
                except Exception:
                    domain = ""
            excerpt = fetched.get("excerpt") or r.get("summary") or r.get("snippet") or ""
            sources.append({
                "citation_index": idx,
                "title": fetched.get("title") or r.get("title") or url,
                "url": url,
                "link": url,
                "domain": domain,
                "snippet": r.get("snippet") or r.get("summary") or "",
                "fetched_excerpt": excerpt,
            })

        search_context = self._format_sources_context(sources)
        if not sources:
            search_context = "（未获取到网络搜索结果，请基于附件内容或已有知识进行分析）"

        attachment_context = self._format_attachments(attachments)

        for att in attachments:
            if isinstance(att, dict) and att.get("content"):
                context.record_tool_event({
                    "event_type": "read_file",
                    "title": f'读取附件 "{att.get("filename", "")}"',
                    "description": f"读取 {len(att.get('content', ''))} 字符",
                    "status": "completed",
                    "input_data": {"filename": att.get("filename", "")},
                    "output_data": {"length": len(att.get("content", ""))},
                    "started_at": None,
                    "completed_at": datetime.utcnow(),
                }, step_id=step.id)

        context.check_cancelled()
        write_started = datetime.utcnow()
        user_content = f"模式：{mode}\n需求：\n{normalized_req}"
        if report_outline:
            user_content += f"\n\n报告大纲：\n{report_outline}"
        user_content += f"\n\n网页检索与正文摘录：\n{search_context}"
        if attachment_context:
            user_content += f"\n\n附件内容：\n{attachment_context}"
        user_content += "\n\n请撰写结构化研究摘要："

        messages = [
            {"role": "system", "content": self.SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]

        model = ModelRouter.select("research")
        if context.cancel_check is not None:
            response = self.client.chat_stream_sync(
                messages=messages, model=model,
                on_delta=None, cancel_check=context.cancel_check,
            )
        else:
            response = self.client.chat_sync(messages=messages, model=model)
        content = response.get("content", "")

        context.record_tool_event({
            "event_type": "create_file",
            "title": "创建 资料摘要.md",
            "description": f"生成研究摘要，引用 {len(sources)} 个网络来源",
            "status": "completed",
            "input_data": {"source_count": len(sources), "mode": mode},
            "output_data": {"filename": "资料摘要.md", "length": len(content)},
            "started_at": write_started,
            "completed_at": datetime.utcnow(),
        }, step_id=step.id)

        return SkillResult(
            output=content,
            artifacts={"sources": sources, "search_queries": search_queries},
            token_usage=response.get("usage", {}),
        )

    def _generate_search_queries(self, requirement: str, outline: str = "", cancel_check=None) -> list:
        prompt_user = f"需求：\n{requirement}"
        if outline:
            prompt_user += f"\n\n大纲结构：\n{outline[:1500]}"
        messages = [
            {
                "role": "system",
                "content": "根据报告需求与大纲章节，生成3-5个精准的中文搜索查询词（不超过60字）。每个查询词一行，不要编号。",
            },
            {"role": "user", "content": prompt_user},
        ]
        model = ModelRouter.select("research")
        if cancel_check is not None:
            response = self.client.chat_stream_sync(
                messages=messages, model=model, temperature=0.5,
                on_delta=None, cancel_check=cancel_check,
            )
        else:
            response = self.client.chat_sync(messages=messages, model=model, temperature=0.5)
        queries = [q.strip("- ").strip() for q in response.get("content", "").split("\n") if q.strip()]
        if not queries:
            queries = [requirement[:80]]
        return queries[:5]

    def _format_sources_context(self, sources: list) -> str:
        if not sources:
            return ""
        parts = []
        for s in sources:
            excerpt = (s.get("fetched_excerpt") or s.get("snippet") or "无摘要")[:1200]
            parts.append(
                f"[{s['citation_index']}] {s.get('title', '无标题')} ({s.get('domain', '')})\n"
                f"链接：{s.get('url', '')}\n"
                f"正文摘录：{excerpt}"
            )
        return "\n\n".join(parts)

    def _format_attachments(self, attachments) -> str:
        if not attachments:
            return ""
        parts = []
        for att in attachments:
            if isinstance(att, dict):
                fname = att.get("filename", "")
                content = att.get("content", "")
                if content:
                    parts.append(f"### {fname}\n{content[:4000]}")
        return "\n\n".join(parts)
