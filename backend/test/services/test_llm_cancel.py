# -*- coding: utf-8 -*-
"""LLM 流式调用的协作式取消中断测试。"""
import pytest

from pipeline.errors import TaskCancelledError
from services.llm_client import DeepSeekClient


class _FakeUsage:
    def model_dump(self):
        return {"total_tokens": 3}


class _FakeDelta:
    def __init__(self, content):
        self.content = content


class _FakeChoice:
    def __init__(self, content):
        self.delta = _FakeDelta(content)


class _FakeChunk:
    def __init__(self, content):
        self.choices = [_FakeChoice(content)] if content else []
        self.usage = None


class _FakeStream:
    def __init__(self, chunks):
        self._chunks = list(chunks)
        self.closed = False

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._chunks:
            raise StopAsyncIteration
        return _FakeChunk(self._chunks.pop(0))

    async def close(self):
        self.closed = True


class _FakeCompletions:
    def __init__(self, stream):
        self._stream = stream

    async def create(self, **kwargs):
        return self._stream


class _FakeChat:
    def __init__(self, stream):
        self.completions = _FakeCompletions(stream)


class _FakeOpenAI:
    def __init__(self, stream):
        self.chat = _FakeChat(stream)


def _make_client(chunks):
    client = DeepSeekClient.__new__(DeepSeekClient)
    client.client = _FakeOpenAI(_FakeStream(chunks))
    return client


class TestChatStreamCancel:
    @pytest.mark.asyncio
    async def test_stream_aborts_on_cancel_check(self):
        """第 N 个 chunk 后 cancel_check 命中：立即中断、关闭流并抛出 TaskCancelledError。"""
        client = _make_client(["a", "b", "c", "d", "e"])
        received = []
        calls = {"n": 0}

        def cancel_check():
            calls["n"] += 1
            return calls["n"] >= 2  # 第 2 次检查（即收到 1 个 chunk 后）命中

        with pytest.raises(TaskCancelledError):
            await client.chat_stream(
                messages=[{"role": "user", "content": "x"}],
                model="m",
                on_delta=lambda d: received.append(d),
                cancel_check=cancel_check,
            )
        # 只消费了第 1 个 chunk，后续未继续拉取
        assert len(received) <= 1

    @pytest.mark.asyncio
    async def test_stream_completes_without_cancel(self):
        client = _make_client(["a", "b", "c"])
        received = []
        resp = await client.chat_stream(
            messages=[{"role": "user", "content": "x"}],
            model="m",
            on_delta=lambda d: received.append(d),
            cancel_check=lambda: False,
        )
        assert resp["content"] == "abc"
        assert received == ["a", "b", "c"]

    @pytest.mark.asyncio
    async def test_stream_without_cancel_check_unchanged(self):
        """向后兼容：不传 cancel_check 行为与之前完全一致。"""
        client = _make_client(["x", "y"])
        resp = await client.chat_stream(
            messages=[{"role": "user", "content": "x"}],
            model="m",
        )
        assert resp["content"] == "xy"
