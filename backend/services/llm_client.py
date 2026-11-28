import asyncio
import inspect
from typing import Any, Callable, Dict, List, Optional

from openai import AsyncOpenAI

from config.settings import settings


class DeepSeekClient:
    """DeepSeek API 客户端（兼容 OpenAI API 格式，支持流式吐字）"""

    def __init__(self, api_key: Optional[str] = None, base_url: Optional[str] = None):
        self.client = AsyncOpenAI(
            api_key=api_key or settings.active_llm_api_key,
            base_url=base_url or settings.active_llm_base_url,
        )

    async def chat(
        self,
        messages: List[Dict[str, str]],
        model: str,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        """异步调用 DeepSeek Chat API"""
        params: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens:
            params["max_tokens"] = max_tokens
        if tools:
            params["tools"] = tools

        response = await self.client.chat.completions.create(**params)

        return {
            "content": response.choices[0].message.content or "",
            "tool_calls": response.choices[0].message.tool_calls,
            "usage": response.usage.model_dump() if response.usage else {},
            "model": model,
        }

    async def chat_stream(
        self,
        messages: List[Dict[str, str]],
        model: str,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        on_delta: Optional[Callable[[str], Any]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        """异步流式调用 DeepSeek Chat API，逐 token 触发 on_delta 回调。

        cancel_check 返回 True 时立即关闭底层流并抛出 TaskCancelledError，
        实现步骤内的协作式快速中断。
        """
        params: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        if max_tokens:
            params["max_tokens"] = max_tokens

        chunks: List[str] = []
        usage: Dict[str, Any] = {}
        try:
            stream = await self.client.chat.completions.create(
                **params, stream_options={"include_usage": True}
            )
        except TypeError:
            stream = await self.client.chat.completions.create(**params)

        async for chunk in stream:
            if cancel_check is not None and cancel_check():
                from pipeline.errors import TaskCancelledError

                try:
                    await stream.close()
                except Exception:
                    pass
                raise TaskCancelledError()
            if getattr(chunk, "usage", None):
                usage = chunk.usage.model_dump()
            if chunk.choices:
                delta = getattr(chunk.choices[0].delta, "content", None)
                if delta:
                    chunks.append(delta)
                    if on_delta:
                        res = on_delta(delta)
                        if inspect.isawaitable(res):
                            await res

        return {
            "content": "".join(chunks),
            "tool_calls": None,
            "usage": usage,
            "model": model,
        }

    @staticmethod
    def _run_coro_sync(coro):
        try:
            asyncio.get_running_loop()
            import nest_asyncio
            nest_asyncio.apply()
            return asyncio.get_event_loop().run_until_complete(coro)
        except RuntimeError:
            return asyncio.run(coro)

    def chat_sync(
        self,
        messages: List[Dict[str, str]],
        model: str,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        """同步调用（供线程/同步 Skill 使用）"""
        return self._run_coro_sync(
            self.chat(messages, model, temperature, max_tokens)
        )

    def chat_stream_sync(
        self,
        messages: List[Dict[str, str]],
        model: str,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        on_delta: Optional[Callable[[str], Any]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        """同步流式调用（供在 asyncio.to_thread 中运行的 Skill 使用）"""
        if not on_delta and cancel_check is None:
            return self.chat_sync(messages, model, temperature, max_tokens)
        return self._run_coro_sync(
            self.chat_stream(
                messages=messages,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                on_delta=on_delta,
                cancel_check=cancel_check,
            )
        )


LLMClient = DeepSeekClient
