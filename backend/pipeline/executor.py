import asyncio
import json
import logging
import traceback
from datetime import datetime
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from crud.artifact import ArtifactCRUD
from crud.report import ReportCRUD
from crud.source import SourceCRUD
from models.report import ReportToolEvent
from pipeline.cancel_probe import CancelProbe
from pipeline.errors import StepExecutionError, TaskCancelledError
from pipeline.skill_pool import SkillPool
from pipeline.title_sync import extract_formal_title_from_step, should_auto_replace_title
from pipeline.types import PipelineContext, PipelinePlan, PipelineStep
from services.event_bus import event_bus
from services.model_router import ModelRouter

logger = logging.getLogger(__name__)

ARTIFACT_CONFIG = {
    "requirement_intake": {
        "logical_name": "需求解析",
        "filename": "需求解析.json",
        "artifact_type": "json",
    },
    "outline_plan": {
        "logical_name": "报告大纲",
        "filename": "报告大纲.md",
        "artifact_type": "markdown",
    },
    "research_collect": {
        "logical_name": "资料摘要",
        "filename": "资料摘要.md",
        "artifact_type": "markdown",
    },
    "data_analyze": {
        "logical_name": "数据分析",
        "filename": "数据分析.md",
        "artifact_type": "markdown",
    },
    "draft_report": {
        "logical_name": "初稿",
        "filename": "初稿.md",
        "artifact_type": "markdown",
    },
    "de_ai_polish": {
        "logical_name": "润色稿",
        "filename": "润色稿.md",
        "artifact_type": "markdown",
    },
    "quality_check": {
        "logical_name": "评审意见",
        "filename": "评审意见.md",
        "artifact_type": "markdown",
    },
    "export_files": {
        "logical_name": "最终报告",
        "filename": "最终报告.md",
        "artifact_type": "markdown",
    },
}


class PipelineExecutor:
    def __init__(
        self,
        plan: PipelinePlan,
        skill_pool: SkillPool,
        db: AsyncSession,
        *,
        pause_after_step: Optional[str] = None,
        publish_events: bool = True,
        max_revisions: int = 1,
        run_seq: Optional[int] = None,
    ):
        self.plan = plan
        self.skill_pool = skill_pool
        self.db = db
        self.pause_after_step = pause_after_step
        self.publish_events = publish_events
        self.max_revisions = max_revisions
        self.run_seq = run_seq
        self.paused_at_step: Optional[str] = None

        self._db_lock = asyncio.Lock()
        self._node_db_ids: dict[str, int] = {}
        self._step_results: dict[str, dict] = {}
        self._step_artifact_ids: dict[str, int] = {}
        self._persisted_event_ids: set[int] = set()
        self._sort_counter: int = 0
        self._revision_count: int = 0
        self._cancelled: bool = False

    async def _emit(self, event_type: str, data: dict) -> None:
        if not self.publish_events:
            return
        try:
            await event_bus.publish(self.plan.task_id, event_type, data)
        except Exception:
            pass

    def _build_layers(self) -> list[list[PipelineStep]]:
        """按 depends_on 构建拓扑分层；已预置在 _step_results 中的依赖视为已满足。"""
        step_map = {s.id: s for s in self.plan.steps}
        pre_satisfied = set(self._step_results.keys())
        remaining = {s.id: s for s in self.plan.steps}
        satisfied = set(pre_satisfied)
        layers: list[list[PipelineStep]] = []

        while remaining:
            ready = [
                s
                for s in self.plan.steps
                if s.id in remaining
                and all(
                    (dep in satisfied) or (dep not in step_map)
                    for dep in s.depends_on
                )
            ]
            if not ready:
                # 兜底：若存在意外环或未解析依赖，按原序逐个执行剩余节点
                layers.extend([[remaining[sid]] for sid in list(remaining.keys())])
                break
            layers.append(ready)
            for s in ready:
                satisfied.add(s.id)
                remaining.pop(s.id, None)
        return layers

    async def execute(self, context: PipelineContext) -> PipelineContext:
        loop = asyncio.get_running_loop()
        pending_event_tasks: list[asyncio.Task] = []

        # 注册实时工具事件与流式 Delta 回调
        def _on_tool_event(step_id: str, evt: dict) -> None:
            async def _push():
                await self._persist_single_tool_event(step_id, evt)

            try:
                fut = asyncio.run_coroutine_threadsafe(_push(), loop)
                # 仅触发，不阻塞工作线程；结束时由 _persist_tool_events 兜底等待
                _ = fut
            except Exception:
                pass

        def _on_delta(payload: dict) -> None:
            if self.publish_events:
                event_bus.publish_sync(self.plan.task_id, "artifact.delta", payload)

        if context.event_callback is None:
            context.event_callback = _on_tool_event
        if context.delta_callback is None:
            context.delta_callback = _on_delta
        if context.cancel_check is None:
            # 惰性构造节流取消探针（纯内存操作，无 IO）：
            # Skill 工作线程在 LLM 流/搜索/章节循环中以 ~0.4s 粒度感知停止信号
            context.cancel_check = CancelProbe(
                self.plan.task_id, loop, run_seq=self.run_seq
            )

        has_explicit_deps = any(s.depends_on for s in self.plan.steps)

        if not has_explicit_deps:
            # 无显式依赖：严格顺序执行（100% 兼容既有单测的逐步取消断言）
            for step in self.plan.steps:
                if await ReportCRUD.is_task_cancelled(self.plan.task_id):
                    self._cancelled = True
                    logger.warning(
                        f"[PipelineExecutor] 任务 {self.plan.task_id} 已取消，停止执行后续步骤"
                    )
                    break
                try:
                    stopped = await self._execute_single_or_skip(step, context)
                except TaskCancelledError:
                    self._cancelled = True
                    logger.warning(
                        f"[PipelineExecutor] 任务 {self.plan.task_id} 在步骤 {step.id} 内被协作式中断"
                    )
                    break
                if stopped:
                    break
        else:
            layers = self._build_layers()
            for layer in layers:
                if await ReportCRUD.is_task_cancelled(self.plan.task_id):
                    self._cancelled = True
                    logger.warning(
                        f"[PipelineExecutor] 任务 {self.plan.task_id} 已取消，停止执行后续层"
                    )
                    break

                if len(layer) == 1:
                    try:
                        stopped = await self._execute_single_or_skip(layer[0], context)
                    except TaskCancelledError:
                        self._cancelled = True
                        logger.warning(
                            f"[PipelineExecutor] 任务 {self.plan.task_id} 在步骤 {layer[0].id} 内被协作式中断"
                        )
                        break
                    if stopped:
                        break
                else:
                    # return_exceptions=True：等本层所有协程全部退出后再统一检查，
                    # 避免一路抛 TaskCancelledError 后外层立刻关闭 WorkerSession，
                    # 导致仍在运行中的兄弟步骤写库崩溃
                    results = await asyncio.gather(
                        *(self._execute_single_or_skip(step, context) for step in layer),
                        return_exceptions=True,
                    )
                    cancel_err = next(
                        (r for r in results if isinstance(r, TaskCancelledError)), None
                    )
                    if cancel_err is not None:
                        self._cancelled = True
                        logger.warning(
                            f"[PipelineExecutor] 任务 {self.plan.task_id} 在并发层内被协作式中断"
                        )
                        break
                    other_err = next(
                        (r for r in results if isinstance(r, BaseException)), None
                    )
                    if other_err is not None:
                        raise other_err
                    if any(r is True for r in results):
                        break

        for t in pending_event_tasks:
            if not t.done():
                await t

        # 若质检未通过且存在 de_ai_polish，自动回炉定向修订 1 轮后复检
        if not self.paused_at_step and not self._cancelled:
            try:
                await self._maybe_run_quality_revision(context)
            except TaskCancelledError:
                self._cancelled = True
                logger.warning(f"[PipelineExecutor] 任务 {self.plan.task_id} 在质检修订中被中断")

        return context

    async def _execute_single_or_skip(
        self, step: PipelineStep, context: PipelineContext
    ) -> bool:
        """执行单步或跳过；返回 True 表示任务在此步后暂停（HITL）。"""
        failed_deps = self._check_dependencies(step)
        if failed_deps:
            await self._skip_step(step, failed_deps)
            return False

        await self._run_step(step, context)

        if self.pause_after_step and step.id == self.pause_after_step:
            await self._pause_for_approval(step, context)
            return True
        return False

    async def _run_step(
        self,
        step: PipelineStep,
        context: PipelineContext,
        source_type_override: Optional[str] = None,
    ) -> object:
        await self._mark_running(step)
        events_before = len(context.tool_events)
        context._current_step_id = step.id

        try:
            skill = self.skill_pool.get(step.skill_id)
            result = await asyncio.to_thread(skill.execute, context, step)
            # 落库前二次取消检查：非流式步骤（阻塞 chat_sync）执行期间命中停止时，
            # 防止旧执行流把产物覆盖写入新 run_seq。
            # 注意此处运行在主事件循环线程：CancelProbe 的同步 __call__ 被防死锁
            # 逻辑短路为 no-op，必须走 check_async 真实查库；非 CancelProbe 的
            # 自定义回调（如测试 lambda）保持原同步检查兼容。
            if isinstance(context.cancel_check, CancelProbe):
                if await context.cancel_check.check_async():
                    raise TaskCancelledError()
            else:
                context.check_cancelled()
            context.artifacts[step.output_key] = result.output
            for k, v in result.artifacts.items():
                context.artifacts[k] = v
            self._step_results[step.id] = {
                "output": result.output,
                "token_usage": result.token_usage,
            }
            await self._mark_completed(step, result, source_type_override=source_type_override)
            await self._sync_generated_title_if_needed(step, result, context)
            await self._persist_sources_if_any(step, result)
            await self._persist_tool_events(context, step, events_before)
            if step.id == "quality_check":
                await self._emit(
                    "quality.scored",
                    {
                        "task_id": self.plan.task_id,
                        "passed": bool(result.artifacts.get("quality_passed", True)),
                        "scores": result.artifacts.get("quality_scores"),
                        "revision_count": self._revision_count,
                    },
                )
            return result
        except TaskCancelledError as e:
            # 协作式取消：节点标记 cancelled（非 failed），不写残缺产物，不触发 Celery 重试
            self._cancelled = True
            await self._mark_cancelled(step)
            raise e
        except Exception as e:
            await self._mark_failed(step, e)
            raise StepExecutionError(step.id, e) from e

    async def _sync_generated_title_if_needed(
        self, step: PipelineStep, result, context: PipelineContext
    ) -> None:
        candidate = extract_formal_title_from_step(step.id, getattr(result, "output", None))
        if not candidate:
            return
        updated_status: Optional[str] = None
        async with self._db_lock:
            try:
                task = await ReportCRUD.get_task(self.db, self.plan.task_id)
                if task and should_auto_replace_title(task):
                    context.artifacts["title"] = candidate
                    if task.title != candidate:
                        task.title = candidate
                        await self.db.commit()
                        updated_status = task.status
            except Exception as e:
                logger.debug(f"[PipelineExecutor] 标题自动同步跳过: {e}")

        if updated_status:
            await self._emit(
                "task.status",
                {"task_id": self.plan.task_id, "status": updated_status, "title": candidate},
            )

    async def _maybe_run_quality_revision(self, context: PipelineContext) -> None:
        step_map = {s.id: s for s in self.plan.steps}
        if "quality_check" not in step_map or "de_ai_polish" not in step_map:
            return
        if context.artifacts.get("quality_passed") is not False:
            return
        if self._revision_count >= self.max_revisions:
            return
        if await ReportCRUD.is_task_cancelled(self.plan.task_id):
            return

        self._revision_count += 1
        logger.info(
            f"[PipelineExecutor] 任务 {self.plan.task_id} 质检未通过，触发自动定向修订 (round={self._revision_count})"
        )
        revision_notes = (
            context.artifacts.get("revision_instructions")
            or context.artifacts.get("quality_report")
            or ""
        )
        context.artifacts["quality_revision_instructions"] = revision_notes
        # 让润色步骤读取最新润色稿作为输入继续精修
        polished_prev = context.artifacts.get("polished_report")
        if polished_prev:
            context.artifacts["draft_report"] = polished_prev

        await self._run_step(
            step_map["de_ai_polish"],
            context,
            source_type_override="quality_revision",
        )
        await self._run_step(step_map["quality_check"], context)

        # 若计划里包含 export_files，修订后需用新润色稿重导一次最终文件
        if "export_files" in step_map:
            await self._run_step(step_map["export_files"], context)

    async def _pause_for_approval(self, step: PipelineStep, context: PipelineContext) -> None:
        self.paused_at_step = step.id
        async with self._db_lock:
            try:
                task = await ReportCRUD.get_task(self.db, self.plan.task_id)
                if task:
                    dag = dict(task.dag_plan or {})
                    dag["paused_after_step"] = step.id
                    task.dag_plan = dag
                    task.status = "awaiting_approval"
                    await self.db.commit()
            except Exception as e:
                logger.warning(f"[PipelineExecutor] 更新 awaiting_approval 状态失败: {e}")

        await self._emit(
            "hitl.outline_ready",
            {
                "task_id": self.plan.task_id,
                "step_id": step.id,
                "artifact_id": self._step_artifact_ids.get(step.id),
                "outline_markdown": context.artifacts.get(step.output_key, ""),
            },
        )
        await self._emit(
            "task.status",
            {
                "task_id": self.plan.task_id,
                "status": "awaiting_approval",
                "paused_after_step": step.id,
            },
        )

    def _check_dependencies(self, step: PipelineStep) -> list[str]:
        failed = []
        for dep_id in step.depends_on:
            if dep_id not in self._step_results:
                failed.append(dep_id)
        return failed

    async def _skip_step(self, step: PipelineStep, failed_deps: list[str]):
        skip_msg = f"跳过执行：前置节点 {', '.join(failed_deps)} 失败"
        logger.warning(f"[PipelineExecutor] {skip_msg} (step={step.id})")
        model = ModelRouter.select(step.skill_id)
        async with self._db_lock:
            db_node = await ReportCRUD.create_agent_node(
                self.db, self.plan.task_id, step.id, step.skill_id, model
            )
            self._node_db_ids[step.id] = db_node.id
            await ReportCRUD.update_node_status(
                self.db, db_node.id, "failed",
                output_data={"error": skip_msg},
            )
            await self.db.commit()
        await self._emit(
            "step.failed",
            {"task_id": self.plan.task_id, "step_id": step.id, "error": skip_msg},
        )

    async def _mark_running(self, step: PipelineStep):
        model = ModelRouter.select(step.skill_id)
        async with self._db_lock:
            db_node = await ReportCRUD.create_agent_node(
                self.db, self.plan.task_id, step.id, step.skill_id, model
            )
            self._node_db_ids[step.id] = db_node.id
            await ReportCRUD.update_node_status(self.db, db_node.id, "running")
            await self.db.commit()
        await self._emit(
            "step.started",
            {
                "task_id": self.plan.task_id,
                "step_id": step.id,
                "name": step.name,
                "skill_id": step.skill_id,
                "model_used": model,
                "started_at": datetime.utcnow().isoformat(),
            },
        )

    async def _mark_completed(
        self,
        step: PipelineStep,
        result,
        source_type_override: Optional[str] = None,
    ):
        output_for_db = {}
        raw_output = str(result.output) if result.output else ""
        output_for_db["content"] = raw_output[:2000] if len(raw_output) > 2000 else raw_output
        for k, v in result.artifacts.items():
            val_str = str(v) if v else ""
            output_for_db[k] = val_str[:2000] if len(val_str) > 2000 else val_str
        artifact_version = None
        async with self._db_lock:
            db_id = self._node_db_ids[step.id]
            await ReportCRUD.update_node_status(
                self.db, db_id, "completed",
                output_data=output_for_db,
                token_usage=result.token_usage,
            )
            try:
                artifact_version = await self._write_artifact(
                    step, result, source_type_override=source_type_override
                )
            except Exception as e:
                logger.warning(f"[PipelineExecutor] Artifact write failed for step {step.id}: {e}")
            await self.db.commit()

        await self._emit(
            "step.completed",
            {
                "task_id": self.plan.task_id,
                "step_id": step.id,
                "artifact_id": self._step_artifact_ids.get(step.id),
                "version": artifact_version,
                "token_usage": result.token_usage,
                "completed_at": datetime.utcnow().isoformat(),
            },
        )

    async def _write_artifact(
        self,
        step: PipelineStep,
        result,
        source_type_override: Optional[str] = None,
    ) -> Optional[int]:
        config = ARTIFACT_CONFIG.get(step.id)
        if not config:
            logger.warning(f"[PipelineExecutor] No artifact config for step {step.id}")
            return None

        content = result.output
        if config["artifact_type"] == "json" and not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False, indent=2)
        elif not isinstance(content, str):
            content = str(content) if content else ""

        if step.id == "export_files":
            polished = self._step_results.get("de_ai_polish", {}).get("output", "")
            if polished:
                content = polished

        existing = await ArtifactCRUD.get_artifact_by_step(
            self.db, self.plan.task_id, step.id
        )
        if existing:
            src_type = source_type_override or "skill_rerun"
            ver = await ArtifactCRUD.create_version(
                db=self.db,
                artifact_id=existing.id,
                content=content,
                source_type=src_type,
                change_reason=f"Pipeline step {step.id} completed",
                created_by="system",
                source_step_id=step.id,
                metadata={"token_usage": result.token_usage},
            )
            self._step_artifact_ids[step.id] = existing.id
            version_num = getattr(ver, "version", None)
        else:
            src_type = source_type_override or "initial_generation"
            artifact = await ArtifactCRUD.create_artifact(
                db=self.db,
                report_id=self.plan.task_id,
                step_id=step.id,
                skill_id=step.skill_id,
                logical_name=config["logical_name"],
                filename=config["filename"],
                artifact_type=config["artifact_type"],
                content=content,
                source_type=src_type,
                change_reason=f"Pipeline step {step.id} completed",
                created_by="system",
                metadata={"token_usage": result.token_usage},
            )
            self._step_artifact_ids[step.id] = artifact.id
            version_num = 1

        await self._emit(
            "artifact.updated",
            {
                "task_id": self.plan.task_id,
                "artifact_id": self._step_artifact_ids.get(step.id),
                "step_id": step.id,
                "logical_name": config["logical_name"],
                "version": version_num,
                "source_type": src_type,
            },
        )
        logger.info(f"[PipelineExecutor] Artifact written for step {step.id}: {config['filename']}")
        return version_num

    async def _persist_sources_if_any(self, step: PipelineStep, result) -> None:
        sources = result.artifacts.get("sources") if result and isinstance(result.artifacts, dict) else None
        if not sources or not isinstance(sources, list):
            return
        valid_sources = [s for s in sources if isinstance(s, dict) and (s.get("url") or s.get("link"))]
        if not valid_sources:
            return
        async with self._db_lock:
            try:
                await SourceCRUD.replace_report_sources(
                    self.db, self.plan.task_id, valid_sources, step_id=step.id
                )
            except Exception as e:
                logger.warning(f"[PipelineExecutor] 持久化引用来源失败: {e}")

    async def _mark_cancelled(self, step: PipelineStep):
        logger.warning(f"[PipelineExecutor] Step {step.id} cancelled mid-execution")
        async with self._db_lock:
            db_id = self._node_db_ids.get(step.id)
            if db_id:
                await ReportCRUD.update_node_status(
                    self.db, db_id, "cancelled",
                    output_data={"error": "任务被用户停止，步骤协作式中断"},
                )
                await self.db.commit()
        await self._emit(
            "step.cancelled",
            {
                "task_id": self.plan.task_id,
                "step_id": step.id,
                "completed_at": datetime.utcnow().isoformat(),
            },
        )

    async def _mark_failed(self, step: PipelineStep, error: Exception):
        error_msg = str(error)
        tb = traceback.format_exc()
        logger.error(f"[PipelineExecutor] Step {step.id} failed: {error_msg}\n{tb}")
        async with self._db_lock:
            db_id = self._node_db_ids.get(step.id)
            if db_id:
                await ReportCRUD.update_node_status(
                    self.db, db_id, "failed",
                    output_data={"error": error_msg, "traceback": tb},
                )
                await self.db.commit()
        await self._emit(
            "step.failed",
            {
                "task_id": self.plan.task_id,
                "step_id": step.id,
                "error": error_msg,
                "completed_at": datetime.utcnow().isoformat(),
            },
        )

    async def _persist_single_tool_event(self, step_id: str, evt: dict) -> None:
        evt_obj_id = id(evt)
        async with self._db_lock:
            if evt_obj_id in self._persisted_event_ids:
                return
            self._persisted_event_ids.add(evt_obj_id)
            sort_idx = self._sort_counter
            self._sort_counter += 1
            step = next((s for s in self.plan.steps if s.id == step_id), None)
            skill_id = step.skill_id if step else evt.get("skill_id", "")
            db_event = ReportToolEvent(
                report_id=self.plan.task_id,
                step_id=step_id,
                skill_id=skill_id,
                event_type=evt.get("event_type", "unknown"),
                title=evt.get("title", ""),
                description=evt.get("description"),
                status=evt.get("status", "completed"),
                input_data=evt.get("input_data"),
                output_data=evt.get("output_data"),
                artifact_id=evt.get("artifact_id"),
                artifact_version_id=evt.get("artifact_version_id"),
                started_at=evt.get("started_at"),
                completed_at=evt.get("completed_at"),
                sort_order=sort_idx,
            )
            try:
                self.db.add(db_event)
                await self.db.commit()
                await self.db.refresh(db_event)
            except Exception as e:
                logger.debug(f"[PipelineExecutor] 单条事件写库跳过: {e}")

        await self._emit(
            "tool.event",
            {
                "id": getattr(db_event, "id", None) or sort_idx,
                "report_id": self.plan.task_id,
                "step_id": step_id,
                "skill_id": skill_id,
                "event_type": evt.get("event_type", "unknown"),
                "title": evt.get("title", ""),
                "description": evt.get("description"),
                "status": evt.get("status", "completed"),
                "input_data": evt.get("input_data"),
                "output_data": evt.get("output_data"),
                "artifact_id": evt.get("artifact_id"),
                "artifact_version_id": evt.get("artifact_version_id"),
                "started_at": evt.get("started_at").isoformat() if evt.get("started_at") else None,
                "completed_at": evt.get("completed_at").isoformat() if evt.get("completed_at") else None,
                "sort_order": sort_idx,
            },
        )

    async def _persist_tool_events(
        self, context: PipelineContext, step: PipelineStep, events_before: int
    ):
        new_events = context.tool_events[events_before:]
        if not new_events:
            return
        unpersisted = []
        async with self._db_lock:
            for evt in new_events:
                if id(evt) in self._persisted_event_ids:
                    continue
                self._persisted_event_ids.add(id(evt))
                sort_idx = self._sort_counter
                self._sort_counter += 1
                db_event = ReportToolEvent(
                    report_id=self.plan.task_id,
                    step_id=step.id,
                    skill_id=step.skill_id,
                    event_type=evt.get("event_type", "unknown"),
                    title=evt.get("title", ""),
                    description=evt.get("description"),
                    status=evt.get("status", "completed"),
                    input_data=evt.get("input_data"),
                    output_data=evt.get("output_data"),
                    artifact_id=evt.get("artifact_id"),
                    artifact_version_id=evt.get("artifact_version_id"),
                    started_at=evt.get("started_at"),
                    completed_at=evt.get("completed_at"),
                    sort_order=sort_idx,
                )
                self.db.add(db_event)
                unpersisted.append((db_event, evt, sort_idx))
            if unpersisted:
                await self.db.commit()
        for db_event, evt, sort_idx in unpersisted:
            await self._emit(
                "tool.event",
                {
                    "id": getattr(db_event, "id", None) or sort_idx,
                    "report_id": self.plan.task_id,
                    "step_id": step.id,
                    "skill_id": step.skill_id,
                    "event_type": evt.get("event_type", "unknown"),
                    "title": evt.get("title", ""),
                    "description": evt.get("description"),
                    "status": evt.get("status", "completed"),
                    "input_data": evt.get("input_data"),
                    "output_data": evt.get("output_data"),
                    "started_at": evt.get("started_at").isoformat() if evt.get("started_at") else None,
                    "completed_at": evt.get("completed_at").isoformat() if evt.get("completed_at") else None,
                    "sort_order": sort_idx,
                },
            )
        if unpersisted:
            logger.info(f"[PipelineExecutor] Persisted {len(unpersisted)} tool events for step {step.id}")
