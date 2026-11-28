import asyncio
import logging
import os
from datetime import datetime
from typing import Optional

from config.celery import celery_app
from crud.artifact import ArtifactCRUD
from crud.report import ReportCRUD
from pipeline.errors import TaskCancelledError
from pipeline.executor import PipelineExecutor
from pipeline.planner import PipelinePlanner
from pipeline.skill_pool import SkillPool
from pipeline.types import PipelineContext, PipelinePlan
from services.event_bus import event_bus
from services.file_parser import parse_file
from skills.adapters.data_analyze import DataAnalyzeSkill
from skills.adapters.de_ai_polish import DeAiPolishSkill
from skills.adapters.export_report import ExportReportSkill
from skills.adapters.outline_plan import OutlinePlanSkill
from skills.adapters.quality_review import QualityReviewSkill
from skills.adapters.report_draft import ReportDraftSkill
from skills.adapters.requirement_intake import RequirementIntakeSkill
from skills.adapters.research_collect import ResearchCollectSkill

logger = logging.getLogger(__name__)


def _build_skill_pool() -> SkillPool:
    from skills.loader import SkillPackageLoader
    from skills.prompt_adapter import PromptSkillAdapter

    pool = SkillPool()
    builtin_adapters = [
        RequirementIntakeSkill(),
        OutlinePlanSkill(),
        ResearchCollectSkill(),
        DataAnalyzeSkill(),
        ReportDraftSkill(),
        DeAiPolishSkill(),
        QualityReviewSkill(),
        ExportReportSkill(),
    ]
    builtin_ids = {s.skill_id for s in builtin_adapters}
    for adapter in builtin_adapters:
        pool.register(adapter)

    loader = SkillPackageLoader()
    for pkg in loader.discover():
        adapter = PromptSkillAdapter(pkg)
        if adapter.skill_id in builtin_ids:
            logger.debug(
                f"[Worker] Skip overriding builtin skill {adapter.skill_id} with external package {pkg.name}"
            )
            continue
        pool.register(adapter)
        logger.info(f"[Worker] Registered prompt skill: {adapter.skill_id}")

    return pool


_tables_ensured = False


async def _ensure_tables():
    """确保所有表存在（Celery worker 不经过 FastAPI lifespan）"""
    global _tables_ensured
    if _tables_ensured:
        return
    try:
        from config.database import async_engine
        from models.base import Base
        import models  # noqa: ensure all models registered

        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("[Worker] 数据库表检查完成")
    except Exception as e:
        logger.warning(f"[Worker] create_all failed: {e}")
    _tables_ensured = True


def _run_async(coro):
    try:
        loop = asyncio.get_running_loop()
        return loop.run_until_complete(coro)
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(coro)


try:
    from celery.signals import worker_ready

    @worker_ready.connect
    def _on_worker_ready(**_kwargs):
        async def _cleanup():
            from config.database import WorkerSession

            await _ensure_tables()
            async with WorkerSession() as db:
                cleaned = await ReportCRUD.mark_orphan_running_tasks_failed(db)
                if cleaned:
                    logger.warning(f"[Worker] 启动清理了 {cleaned} 个孤儿超时任务")

        try:
            _run_async(_cleanup())
        except Exception as e:
            logger.debug(f"[Worker] 孤儿任务清理跳过: {e}")
except Exception:
    pass


@celery_app.task(bind=True, max_retries=3)
def generate_report(self, task_id: int):
    logger.info(f"[Worker] 收到任务: task_id={task_id}")
    try:
        return _run_async(_generate_report_async(task_id))
    except TaskCancelledError:
        # 协作式取消是用户主动行为，显式不重试
        logger.info(f"[Worker] 任务 {task_id} 已被协作式取消，不重试")
        return False
    except Exception as e:
        logger.exception(f"[Worker] 任务 {task_id} 执行失败，准备重试: {e}")
        raise self.retry(exc=e, countdown=60)


@celery_app.task(bind=True, max_retries=2)
def resume_report(self, task_id: int):
    logger.info(f"[Worker] 收到大纲恢复任务: task_id={task_id}")
    try:
        return _run_async(_resume_report_async(task_id))
    except TaskCancelledError:
        # 协作式取消是用户主动行为，显式不重试
        logger.info(f"[Worker] 恢复任务 {task_id} 已被协作式取消，不重试")
        return False
    except Exception as e:
        logger.exception(f"[Worker] 恢复任务 {task_id} 失败: {e}")
        raise self.retry(exc=e, countdown=30)


@celery_app.task(bind=True)
def run_chat_task(
    self,
    task_id: int,
    message_id: int,
    message: str,
    target_step_id: Optional[str] = None,
    target_artifact_id: Optional[int] = None,
    user_id: int = 0,
):
    return _run_async(
        _run_chat_async(
            task_id=task_id,
            message_id=message_id,
            message=message,
            target_step_id=target_step_id,
            target_artifact_id=target_artifact_id,
            user_id=user_id,
        )
    )


@celery_app.task(bind=True)
def run_inline_edit_task(
    self,
    task_id: int,
    message_id: int,
    artifact_id: int,
    selected_text: str,
    instruction: str,
    before_context: str = "",
    after_context: str = "",
    user_id: int = 0,
):
    return _run_async(
        _run_inline_edit_async(
            task_id=task_id,
            message_id=message_id,
            artifact_id=artifact_id,
            selected_text=selected_text,
            instruction=instruction,
            before_context=before_context,
            after_context=after_context,
            user_id=user_id,
        )
    )


@celery_app.task(bind=True)
def run_rerun_task(
    self,
    task_id: int,
    step_id: str,
    message_id: Optional[int] = None,
    user_id: int = 0,
):
    return _run_async(
        _run_rerun_async(
            task_id=task_id,
            step_id=step_id,
            message_id=message_id,
            user_id=user_id,
        )
    )


async def _finalize_and_export(
    db, task_id: int, context: PipelineContext, run_seq: Optional[int] = None
) -> bool:
    if await ReportCRUD.is_task_cancelled(task_id):
        logger.info(f"[Worker] 任务 {task_id} 已取消，跳过导出与结果写入")
        await event_bus.publish(task_id, "task.status", {"task_id": task_id, "status": "cancelled"})
        return False

    if run_seq is not None:
        # run_seq 防脏写：用户已在另一执行流中点击"继续"/重跑，本旧执行流不得写结果
        probe_state = await ReportCRUD.get_task_probe_state(db, task_id)
        if probe_state is None or probe_state[1] != run_seq:
            logger.warning(
                f"[Worker] 任务 {task_id} run_seq 已变化（快照 {run_seq}），旧执行流放弃导出写入"
            )
            return False

    final_report = (
        context.artifacts.get("polished_report")
        or context.artifacts.get("draft_report")
        or ""
    )
    exported = context.artifacts.get("exported_files", {})
    pdf_path = exported.get("pdf_path") if isinstance(exported, dict) else None
    docx_path = exported.get("docx_path") if isinstance(exported, dict) else None

    if not pdf_path or not docx_path:
        from services.export import ExportService

        if not pdf_path:
            pdf_filename = f"report_{task_id}_{int(datetime.now().timestamp())}.pdf"
            pdf_full_path = "/".join(["images", "reports", pdf_filename])
            os.makedirs(os.path.dirname(pdf_full_path), exist_ok=True)
            if ExportService.export_pdf(final_report, pdf_full_path):
                pdf_path = "/".join(["reports", pdf_filename])

        if not docx_path:
            docx_filename = f"report_{task_id}_{int(datetime.now().timestamp())}.docx"
            docx_full_path = "/".join(["images", "reports", docx_filename])
            os.makedirs(os.path.dirname(docx_full_path), exist_ok=True)
            if ExportService.export_docx(final_report, docx_full_path):
                docx_path = "/".join(["reports", docx_filename])

    await ReportCRUD.update_task_result(
        db, task_id, final_report, pdf_path, docx_path
    )
    try:
        from pipeline.title_sync import extract_markdown_h1_title, should_auto_replace_title

        task_row = await ReportCRUD.get_task(db, task_id)
        if task_row and should_auto_replace_title(task_row):
            h1_title = extract_markdown_h1_title(final_report) or extract_markdown_h1_title(
                str(context.artifacts.get("report_outline") or "")
            )
            if h1_title and task_row.title != h1_title:
                task_row.title = h1_title
                await db.commit()
    except Exception:
        pass
    await event_bus.publish(
        task_id,
        "task.status",
        {"task_id": task_id, "status": "completed", "pdf_path": pdf_path, "docx_path": docx_path},
    )
    logger.info(f"[Worker] 任务 {task_id} 完成, 状态更新为 completed")
    return True


def _build_attachments_payload(task) -> list[dict]:
    attachments_data = []
    for att in task.attachments or []:
        attachments_data.append({
            "id": att.id,
            "filename": att.filename,
            "content": att.parsed_content or "",
            "file_path": att.file_path,
            "file_type": att.file_type,
        })
    return attachments_data


async def _generate_report_async(task_id: int):
    from config.database import WorkerSession

    await _ensure_tables()
    if await ReportCRUD.is_task_cancelled(task_id):
        logger.info(f"[Worker] 任务 {task_id} 已取消，跳过执行")
        return False

    async with WorkerSession() as db:
        try:
            task = await ReportCRUD.get_task_with_attachments(db, task_id)
            if not task:
                logger.error(f"[Worker] 任务 {task_id} 不存在")
                return False
            logger.info(
                f"[Worker] 任务 {task_id} 获取成功, mode={task.mode}, attachments={len(task.attachments)}"
            )

            for attachment in task.attachments:
                try:
                    content = parse_file(attachment.file_path, attachment.file_type)
                    attachment.parsed_content = content
                    logger.info(f"[Worker] 附件解析成功: {attachment.filename}")
                except Exception as e:
                    logger.warning(f"[Worker] 附件解析失败: {attachment.filename}, error={e}")
                    attachment.parsed_content = f"[Parse failed: {e}]"
            await db.commit()

            if await ReportCRUD.is_task_cancelled(task_id):
                logger.info(f"[Worker] 任务 {task_id} 在附件解析期间被取消，中止执行")
                return False

            if not await ReportCRUD.update_task_status_guarded(db, task_id, "planning"):
                logger.info(f"[Worker] 任务 {task_id} 在规划窗口被取消，中止执行")
                return False
            await event_bus.publish(task_id, "task.status", {"task_id": task_id, "status": "planning"})

            # guarded 更新走批量 SQL 并 expire 会话缓存，需重新加载任务实体
            task = await ReportCRUD.get_task_with_attachments(db, task_id)
            existing_dag = dict(task.dag_plan or {})
            auto_approve = bool(existing_dag.get("auto_approve", False))
            run_seq = int(existing_dag.get("run_seq") or 1)

            planner = PipelinePlanner()
            plan = planner.plan(task)
            task.dag_plan = {
                **existing_dag,
                "pipeline": True,
                "auto_approve": auto_approve,
                "mode_strategy": task.mode,
                "paused_after_step": None,
                "run_seq": run_seq,
                "steps": [
                    {
                        "id": s.id,
                        "skill_id": s.skill_id,
                        "name": s.name,
                        "depends_on": s.depends_on,
                    }
                    for s in plan.steps
                ],
            }
            await db.commit()

            if not await ReportCRUD.update_task_status_guarded(db, task_id, "running"):
                logger.info(f"[Worker] 任务 {task_id} 在启动窗口被取消，中止执行")
                return False
            await event_bus.publish(task_id, "task.status", {"task_id": task_id, "status": "running"})

            task = await ReportCRUD.get_task_with_attachments(db, task_id)
            context = PipelineContext(
                task_id=task.id,
                requirement=task.requirement,
                artifacts={
                    "requirement": task.requirement,
                    "title": task.title,
                    "mode": task.mode,
                    "template_file_id": task.template_file_id,
                    "attachments": _build_attachments_payload(task),
                },
            )

            pause_step = None if (auto_approve or task.mode == "edit" or not any(s.id == "outline_plan" for s in plan.steps)) else "outline_plan"

            skill_pool = _build_skill_pool()
            executor = PipelineExecutor(plan, skill_pool, db, pause_after_step=pause_step, run_seq=run_seq)
            context = await executor.execute(context)

            if executor.paused_at_step:
                logger.info(f"[Worker] 任务 {task_id} 在 {executor.paused_at_step} 后暂停等待人工确认")
                return True

            return await _finalize_and_export(db, task_id, context, run_seq=run_seq)

        except Exception as e:
            logger.exception(f"[Worker] 任务 {task_id} 执行失败: {e}")
            if not await ReportCRUD.is_task_cancelled(task_id):
                await ReportCRUD.update_task_status_guarded(
                    db, task_id, "failed", error_msg=str(e)
                )
                await event_bus.publish(
                    task_id, "task.status", {"task_id": task_id, "status": "failed", "error_msg": str(e)}
                )
            raise


async def _rebuild_resume_context(db, task, full_plan) -> tuple:
    """从 DB 产物/节点/引用表重建断点上下文。

    返回 (artifacts_dict, completed_steps)：
    - completed 判定：该步骤存在有效产物（含 current_version），且（无节点记录 或
      最新节点状态为 completed）；停止时被中断的步骤节点为 cancelled/failed，不满足条件
      因而会重新执行，覆盖写新版本。
    - 扩展产物重建：引用来源从 ReportSource 表恢复为 sources 列表；
      图表 Markdown 从 data_analyze 产物正文或图表目录重建。
    """
    artifacts_dict = {
        "requirement": task.requirement,
        "title": task.title,
        "mode": task.mode,
        "template_file_id": task.template_file_id,
        "attachments": _build_attachments_payload(task),
    }

    # 每个步骤最新节点状态
    latest_node_status: dict = {}
    for n in task.nodes or []:
        if n.node_id not in latest_node_status or n.id > latest_node_status[n.node_id][0]:
            latest_node_status[n.node_id] = (n.id, n.status)

    step_by_id = {st.id: st for st in full_plan.steps}
    completed_steps: set = set()
    db_artifacts = await ArtifactCRUD.get_report_artifacts(db, task.id)
    artifact_by_step = {}
    for art in db_artifacts:
        if art.step_id not in artifact_by_step or art.id > artifact_by_step[art.step_id].id:
            artifact_by_step[art.step_id] = art

    for step_id, art in artifact_by_step.items():
        step_obj = step_by_id.get(step_id)
        if not step_obj or not art.current_version or art.current_version.content is None:
            continue
        node_entry = latest_node_status.get(step_id)
        node_completed = (node_entry is None) or (node_entry[1] == "completed")
        if not node_completed:
            continue
        artifacts_dict[step_obj.output_key] = art.current_version.content
        completed_steps.add(step_id)

    # 引用来源重建（draft_report 的 [N] 标注与参考来源附录依赖）
    if "research_collect" in completed_steps:
        try:
            from crud.source import SourceCRUD

            rows = await SourceCRUD.get_sources_by_report(db, task.id)
            if rows:
                artifacts_dict["sources"] = [
                    {
                        "citation_index": r.citation_index,
                        "title": r.title,
                        "url": r.url,
                        "link": r.url,
                        "domain": r.domain or "",
                        "snippet": r.snippet or "",
                        "fetched_excerpt": r.fetched_excerpt or "",
                    }
                    for r in rows
                ]
        except Exception as e:
            logger.warning(f"[Worker] 恢复引用来源失败 task={task.id}: {e}")

    # 图表 Markdown 重建（优先从 data_analyze 产物正文提取 /static 图片链接，目录扫描兜底）
    if "data_analyze" in completed_steps:
        import re as _re

        chart_md = ""
        analyze_content = artifacts_dict.get("data_insights", "") or ""
        links = _re.findall(r"!\[[^\]]*\]\(/static/[^)]+\)", analyze_content)
        if links:
            chart_md = "\n\n".join(links)
        else:
            import glob as _glob

            pngs = sorted(_glob.glob("/".join(["images", "reports", str(task.id), "*.png"])))
            if pngs:
                chart_md = "\n\n".join(
                    f"![数据分析图表 {p.split(chr(92))[-1].split('/')[-1]}]"
                    f"(/static/reports/{task.id}/{p.split(chr(92))[-1].split('/')[-1]})"
                    for p in pngs
                )
        if chart_md:
            artifacts_dict["chart_markdown"] = chart_md

    return artifacts_dict, completed_steps


async def _resume_report_async(task_id: int):
    from config.database import WorkerSession

    await _ensure_tables()
    if await ReportCRUD.is_task_cancelled(task_id):
        return False

    async with WorkerSession() as db:
        try:
            task = await ReportCRUD.get_task_with_attachments(db, task_id)
            if not task:
                return False

            # 停止点早于附件解析时补齐解析（断点续跑前置重建）
            attachments_dirty = False
            for attachment in task.attachments:
                if attachment.parsed_content:
                    continue
                try:
                    attachment.parsed_content = parse_file(attachment.file_path, attachment.file_type)
                    attachments_dirty = True
                    logger.info(f"[Worker] 恢复流程补解析附件成功: {attachment.filename}")
                except Exception as e:
                    attachment.parsed_content = f"[Parse failed: {e}]"
                    attachments_dirty = True
            if attachments_dirty:
                await db.commit()

            planner = PipelinePlanner()
            full_plan = planner.plan(task)

            artifacts_dict, completed_steps = await _rebuild_resume_context(db, task, full_plan)
            step_by_id = {st.id: st for st in full_plan.steps}
            dag = dict(task.dag_plan or {})
            run_seq = int(dag.get("run_seq") or 1)

            # HITL 兼容：在 outline_plan 后暂停（awaiting_approval 时被停止）的任务，
            # 恢复时直接回到 awaiting_approval 展示大纲确认界面，不自动继续后续步骤
            if (
                dag.get("paused_after_step") == "outline_plan"
                and "outline_plan" in completed_steps
                and not dag.get("auto_approve")
                and task.mode != "edit"
            ):
                task.status = "awaiting_approval"
                await db.commit()
                outline_content = artifacts_dict.get("report_outline", "")
                await event_bus.publish(
                    task_id,
                    "hitl.outline_ready",
                    {
                        "task_id": task_id,
                        "step_id": "outline_plan",
                        "outline_markdown": outline_content,
                    },
                )
                await event_bus.publish(
                    task_id,
                    "task.status",
                    {"task_id": task_id, "status": "awaiting_approval", "paused_after_step": "outline_plan"},
                )
                logger.info(f"[Worker] 任务 {task_id} 恢复至大纲确认态，等待用户审批")
                return True

            remaining_steps = [st for st in full_plan.steps if st.id not in completed_steps]
            if not remaining_steps:
                # 所有步骤均已完成（例如停在最后导出阶段），直接导出收尾
                return await _finalize_and_export(
                    db,
                    task_id,
                    PipelineContext(task_id=task.id, requirement=task.requirement, artifacts=artifacts_dict),
                    run_seq=run_seq,
                )

            dag["paused_after_step"] = None
            task.dag_plan = dag
            if not await ReportCRUD.update_task_status_guarded(db, task_id, "running"):
                logger.info(f"[Worker] 恢复任务 {task_id} 启动窗口被取消，中止执行")
                return False
            # expire_all 后重新写 dag_plan（guarded 更新会失效会话缓存）
            task = await ReportCRUD.get_task_with_attachments(db, task_id)
            task.dag_plan = dag
            await db.commit()
            await event_bus.publish(task_id, "task.status", {"task_id": task_id, "status": "running"})

            partial_plan = PipelinePlan(
                id=f"resume_{full_plan.id}_seq{run_seq}",
                task_id=task_id,
                steps=remaining_steps,
            )
            context = PipelineContext(
                task_id=task.id,
                requirement=task.requirement,
                artifacts=artifacts_dict,
            )
            skill_pool = _build_skill_pool()
            # HITL 兼容：停止发生在大纲确认门之前时，恢复后跑到 outline_plan 仍需
            # 暂停等待人工审纲，不能一路跑完后续步骤
            pause_step = (
                None
                if (
                    dag.get("auto_approve")
                    or task.mode == "edit"
                    or not any(s.id == "outline_plan" for s in remaining_steps)
                )
                else "outline_plan"
            )
            executor = PipelineExecutor(
                partial_plan, skill_pool, db, pause_after_step=pause_step, run_seq=run_seq
            )
            executor._step_results = {
                sid: {"output": artifacts_dict.get(step_by_id[sid].output_key, "")}
                for sid in completed_steps
                if sid in step_by_id
            }

            logger.info(
                f"[Worker] 任务 {task_id} 断点续跑：跳过已完成步骤 {sorted(completed_steps)}，"
                f"执行剩余 {[st.id for st in remaining_steps]}（run_seq={run_seq}）"
            )
            context = await executor.execute(context)
            if executor.paused_at_step:
                logger.info(f"[Worker] 恢复任务 {task_id} 在 {executor.paused_at_step} 后暂停等待人工确认")
                return True
            if executor._cancelled or await ReportCRUD.is_task_cancelled(task_id):
                logger.info(f"[Worker] 恢复任务 {task_id} 执行中被取消，跳过收尾")
                return False
            return await _finalize_and_export(db, task_id, context, run_seq=run_seq)

        except Exception as e:
            logger.exception(f"[Worker] 恢复任务 {task_id} 失败: {e}")
            if not await ReportCRUD.is_task_cancelled(task_id):
                await ReportCRUD.update_task_status_guarded(db, task_id, "failed", error_msg=str(e))
                await event_bus.publish(
                    task_id, "task.status", {"task_id": task_id, "status": "failed", "error_msg": str(e)}
                )
            raise


async def _run_chat_async(
    task_id: int,
    message_id: int,
    message: str,
    target_step_id: Optional[str] = None,
    target_artifact_id: Optional[int] = None,
    user_id: int = 0,
):
    from config.database import WorkerSession
    from services.chat_orchestrator import ChatOrchestrator

    await _ensure_tables()
    async with WorkerSession() as db:
        orchestrator = ChatOrchestrator(db)
        await orchestrator.process_message_async(
            task_id=task_id,
            message_id=message_id,
            message=message,
            target_step_id=target_step_id,
            target_artifact_id=target_artifact_id,
            user_id=user_id,
        )


async def _run_rerun_async(
    task_id: int,
    step_id: str,
    message_id: Optional[int] = None,
    user_id: int = 0,
):
    from config.database import WorkerSession
    from services.chat_orchestrator import ChatOrchestrator

    await _ensure_tables()
    async with WorkerSession() as db:
        orchestrator = ChatOrchestrator(db)
        await orchestrator.rerun_from_step_async(
            task_id=task_id,
            step_id=step_id,
            message_id=message_id,
            user_id=user_id,
            change_reason="User requested rerun",
        )


async def _run_inline_edit_async(
    task_id: int,
    message_id: int,
    artifact_id: int,
    selected_text: str,
    instruction: str,
    before_context: str = "",
    after_context: str = "",
    user_id: int = 0,
):
    from config.database import WorkerSession
    from services.chat_orchestrator import ChatOrchestrator

    await _ensure_tables()
    async with WorkerSession() as db:
        orchestrator = ChatOrchestrator(db)
        await orchestrator.inline_edit_async(
            task_id=task_id,
            message_id=message_id,
            artifact_id=artifact_id,
            selected_text=selected_text,
            instruction=instruction,
            before_context=before_context,
            after_context=after_context,
            user_id=user_id,
        )
