from typing import Dict, List, Optional

import requests

from config.settings import settings


class WebSearchTool:
    """网络搜索工具 — 统一使用 DeepSeek Search API (/tools/search)"""

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None):
        self.api_key: str = (
            api_key
            if api_key is not None
            else (getattr(settings, "deepseek_api_key", "") or "")
        )
        self.base_url: str = (
            base_url
            if base_url is not None
            else (getattr(settings, "deepseek_base_url", "https://api.deepseek.com/v1") or "https://api.deepseek.com/v1")
        ).rstrip("/")
        self.has_paid_api: bool = bool(self.api_key)

    def search(
        self,
        query: str,
        num_results: int = 5,
        ori_question: Optional[str] = None,
        need_content: bool = False,
    ) -> List[Dict]:
        """调用 DeepSeek Search API 执行网络搜索并返回标准化结果列表。"""
        clean_query = (query or "").strip()[:128]
        if not clean_query:
            return []
        if not self.api_key:
            return [{"error": "DeepSeek API key 未配置，无法执行网络搜索"}]

        endpoint = f"{self.base_url}/tools/search"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload: Dict = {
            "query": clean_query,
            "count": max(1, min(int(num_results), 50)),
            "need_content": bool(need_content),
        }
        if ori_question and ori_question.strip():
            payload["ori_question"] = ori_question.strip()[:128]

        try:
            resp = requests.post(endpoint, headers=headers, json=payload, timeout=30)
            resp.raise_for_status()
            data = resp.json() or {}
            raw_results = data.get("results", []) or []
            results: List[Dict] = []
            for r in raw_results[:num_results]:
                url = r.get("url") or r.get("link") or ""
                results.append({
                    "title": r.get("title", ""),
                    "link": url,
                    "url": url,
                    "snippet": r.get("snippet", ""),
                    "summary": r.get("summary", ""),
                    "content": r.get("content", ""),
                    "rerank_score": r.get("rerank_score"),
                })
            return results
        except Exception as e:
            return [{"error": f"DeepSeek search failed: {e}"}]
