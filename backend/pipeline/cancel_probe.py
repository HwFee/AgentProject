"""协作式取消探针：供 Skill 工作线程以毫秒~秒级延迟感知停止信号。

设计要点：
- Skill 在 ``asyncio.to_thread`` 的工作线程中执行，无法直接 await 异步 DB 查询；
  探针通过 ``asyncio.run_coroutine_threadsafe`` 把轻量状态查询提交回主事件循环。
- 探针结果按 ``interval`` 节流缓存，避免每个 token 都查一次数据库。
- 一旦命中取消即锁存（latch），后续调用零开销直接返回 True。
- 除 ``status == cancelled``（任务行被删除时 ``status is None``）外，若启动时快照的
  ``run_seq`` 与数据库不一致（用户已点击"继续"/重跑，启动了新一轮执行），
  旧执行流同样视为已取消，防止新旧 worker 并发脏写同一任务。
"""

import asyncio
import logging
import threading
import time
from typing import Optional

logger = logging.getLogger(__name__)


class CancelProbe:
    """线程安全的节流取消探针（可调用对象，返回 True 表示应当立即停止）。"""

    def __init__(
        self,
        task_id: int,
        loop: asyncio.AbstractEventLoop,
        run_seq: Optional[int] = None,
        interval: float = 0.4,
    ):
        self._task_id = task_id
        self._loop = loop
        self._run_seq = run_seq
        self._interval = interval
        self._last_check_mono = 0.0
        self._latched = False
        self._lock = threading.Lock()

    def __call__(self) -> bool:
        with self._lock:
            if self._latched:
                return True
            now = time.monotonic()
            if now - self._last_check_mono < self._interval:
                return False
            self._last_check_mono = now

        result = self._query_state()
        if result:
            with self._lock:
                self._latched = True
        return result

    async def check_async(self) -> bool:
        """异步取消检测（供主事件循环在落库等关键边界直接 await）。

        与 ``__call__`` 的差异：绕过节流窗口与主循环死锁保护，必定真实查库；
        命中时同样锁存，使后续工作线程内的同步探测零开销返回 True。
        """
        with self._lock:
            if self._latched:
                return True
        try:
            result = await self._check_async()
        except Exception as e:
            # 查询失败（数据库抖动等）时保守处理：不误判取消
            logger.debug(f"[CancelProbe] 异步状态查询失败 task={self._task_id}: {e}")
            return False
        if result:
            with self._lock:
                self._latched = True
        return result

    def _query_state(self) -> bool:
        try:
            running = asyncio.get_running_loop()
            if running is self._loop:
                # 在主事件循环线程内同步等待会死锁：放弃本次探测（探针设计给工作线程用）
                return False
        except RuntimeError:
            pass
        try:
            fut = asyncio.run_coroutine_threadsafe(self._check_async(), self._loop)
            return bool(fut.result(timeout=5))
        except Exception as e:
            # 查询失败（事件循环关闭/数据库抖动）时保守处理：不误判取消
            logger.debug(f"[CancelProbe] 状态查询跳过 task={self._task_id}: {e}")
            return False

    async def _check_async(self) -> bool:
        from config.database import WorkerSession
        from crud.report import ReportCRUD

        async with WorkerSession() as db:
            state = await ReportCRUD.get_task_probe_state(db, self._task_id)
        if state is None:
            # 任务行不存在（已删除）：立即停笔
            return True
        status, run_seq = state
        if status == "cancelled":
            return True
        if self._run_seq is not None and run_seq is not None and run_seq != self._run_seq:
            logger.warning(
                f"[CancelProbe] 任务 {self._task_id} run_seq 已变化 "
                f"({self._run_seq} -> {run_seq})，旧执行流按取消处理"
            )
            return True
        return False
