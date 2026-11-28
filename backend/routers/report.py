import asyncio
import logging
import os
import shutil
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.celery import celery_app, is_celery_available
from config.settings import settings
from crud.artifact import ArtifactCRUD
from crud.report import ReportCRUD
from models.report import ReportTask
from schemas.report import (
    AttachmentResponse,
    NodeResponse,
    ReportGenerateResponse,
    ReportResultResponse,
    ReportStatusResponse,
    ReportTaskResponse,
)
from schemas.responses import ApiResponse, PaginatedResponse
from services.event_bus import event_bus
from utils.dependencies import get_current_user, get_db

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/reports", tags=["reports"])
skills_router = APIRouter(prefix="/api", tags=["skills"])


class ApproveOutlineRequest(BaseModel):
    outline_content: str


def cleanup_task_disk_files(task: ReportTask) -> None:
    """删除任务关联的磁盘上传目录与导出文件（限制在 uploads/ 与 images/ 目录内）。"""
    task_id = task.id
    upload_base = Path("uploads").resolve()
    upload_dir = (upload_base / "reports" / str(task_id)).resolve()
    if str(upload_dir).startswith(str(upload_base)) and upload_dir.exists():
        shutil.rmtree(upload_dir, ignore_errors=True)

    images_base = Path("images").resolve()
    chart_dir = (images_base / "reports" / str(task_id)).resolve()
    if str(chart_dir).startswith(str(images_base)) and chart_dir.exists():
        shutil.rmtree(chart_dir, ignore_errors=True)

    for rel_path in (task.pdf_path, task.docx_path):
        if rel_path:
            target = (images_base / rel_path).resolve()
            if str(target).startswith(str(images_base)) and target.is_file():
                try:
                    target.unlink()
                except OSError:
                    pass


@skills_router.get("/skills", response_model=ApiResponse[list])
async def list_skills():
    from workers.report_worker import _build_skill_pool
    pool = _build_skill_pool()
    skills = [{"skill_id": m.skill_id, "name": m.name, "description": m.description} for m in pool.list()]
    return ApiResponse(status_code=200, message="获取成功", data=skills)


def _run_report_inline(task_id: int):
    """Celery 不可用时，使用 asyncio.create_task 在后台执行报告生成"""
    try:
        from workers.report_worker import _generate_report_async
        asyncio.create_task(_generate_report_async(task_id))
    except Exception as e:
        logger.error(f"[Report] 启动 inline 任务 {task_id} 失败: {e}")


def _resume_report_inline(task_id: int):
    try:
        from workers.report_worker import _resume_report_async
        asyncio.create_task(_resume_report_async(task_id))
    except Exception as e:
        logger.error(f"[Report] 启动 inline 恢复任务 {task_id} 失败: {e}")


@router.post("/generate", response_model=ApiResponse[ReportGenerateResponse], status_code=201)
async def generate_report(
    title: str = Form(...),
    requirement: str = Form(...),
    mode: str = Form(default="generate"),
    auto_approve: bool = Form(default=False),
    auto_title: bool = Form(default=False),
    template_file_index: Optional[int] = Form(default=None),
    files: Optional[List[UploadFile]] = File(default=None),
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """提交报告生成任务（支持附件上传、HITL 大纲确认开关与主模板绑定）"""
    if files and len(files) > 50:
        from utils.exceptions import AppException
        raise AppException(status_code=400, message="附件数量超过限制（最多50个）")

    if files:
        max_size = settings.max_upload_file_size_mb * 1024 * 1024
        for file in files:
            safe_name = Path(file.filename or "").name
            size = getattr(file, "size", None)
            if size is None:
                size = 0
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > max_size:
                        break
                await file.seek(0)
            if size > max_size:
                from utils.exceptions import AppException
                raise AppException(
                    status_code=400,
                    message=f"附件 {safe_name} 超过大小限制（最大 {settings.max_upload_file_size_mb}MB）",
                )

    def _fix_encoding(s: str) -> str:
        try:
            decoded = s.encode("latin-1").decode("utf-8")
            if decoded != s:
                return decoded
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
        try:
            decoded = s.encode("latin-1").decode("gbk")
            if decoded != s:
                return decoded
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
        return s

    title = _fix_encoding(title)
    requirement = _fix_encoding(requirement)
    mode = _fix_encoding(mode)

    logger.info(
        f"[Report] 用户 {current_user.id} 提交报告任务: title={title}, mode={mode}, auto_approve={auto_approve}"
    )

    task = await ReportCRUD.create_task(
        db,
        user_id=current_user.id,
        title=title,
        requirement=requirement,
        mode=mode,
        dag_plan={
            "auto_approve": bool(auto_approve),
            "auto_title": bool(auto_title),
            "mode_strategy": mode,
            "run_seq": 1,
        },
    )

    if files:
        upload_dir = Path(f"uploads/reports/{task.id}").resolve()
        os.makedirs(upload_dir, exist_ok=True)
        created_attachments = []
        for file in files:
            safe_name = Path(file.filename or "").name
            if not safe_name:
                from utils.exceptions import AppException
                raise AppException(status_code=400, message="附件文件名不能为空")

            file_path = upload_dir / safe_name
            if not str(file_path.resolve()).startswith(str(upload_dir)):
                from utils.exceptions import AppException
                raise AppException(status_code=400, message="非法文件名")

            with open(file_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)
            att = await ReportCRUD.create_attachment(
                db,
                task_id=task.id,
                filename=safe_name,
                file_path=str(file_path),
                file_type=file.content_type or "application/octet-stream",
            )
            created_attachments.append(att)

        if (
            template_file_index is not None
            and 0 <= template_file_index < len(created_attachments)
        ):
            task.template_file_id = created_attachments[template_file_index].id
            await db.commit()
        elif mode in ("template", "edit") and created_attachments:
            task.template_file_id = created_attachments[0].id
            await db.commit()

        logger.info(f"[Report] 任务 {task.id} 保存了 {len(files)} 个附件")

    celery_available = is_celery_available()
    dispatch_error = None

    if celery_available:
        try:
            result = celery_app.send_task(
                "workers.report_worker.generate_report",
                args=[task.id],
            )
            celery_task_id = getattr(result, "id", None)
            logger.info(
                f"[Report] 任务 {task.id} 已发送到 Celery, celery_task_id={celery_task_id}"
            )
        except Exception as e:
            logger.error(f"[Report] 任务 {task.id} 发送到 Celery 失败: {e}")
            dispatch_error = str(e)
            if not settings.run_reports_inline_when_celery_unavailable:
                await ReportCRUD.update_task_status(
                    db, task.id, "failed", error_msg=f"Celery 发送失败: {e}"
                )
                from utils.exceptions import AppException
                raise AppException(status_code=503, message="任务队列不可用，请稍后重试")
    else:
        dispatch_error = "Celery broker 不可达"
        if not settings.run_reports_inline_when_celery_unavailable:
            await ReportCRUD.update_task_status(
                db, task.id, "failed", error_msg="任务队列未启动"
            )
            from utils.exceptions import AppException
            raise AppException(status_code=503, message="任务队列未启动，请联系管理员")

    if dispatch_error:
        logger.warning(f"[Report] 任务 {task.id} 将使用 inline 模式执行，原因: {dispatch_error}")
        try:
            _run_report_inline(task.id)
        except Exception as e:
            logger.error(f"[Report] inline 任务 {task.id} 启动失败: {e}")
            await ReportCRUD.update_task_status(
                db, task.id, "failed", error_msg=f"任务启动失败: {e}"
            )
            from utils.exceptions import AppException
            raise AppException(status_code=500, message=f"任务启动失败: {e}")

    return ApiResponse(
        status_code=201,
        message="报告生成任务已提交",
        data=ReportGenerateResponse(task_id=task.id, status=task.status),
    )


@router.post("/{task_id}/approve-outline", response_model=ApiResponse[dict])
async def approve_outline(
    task_id: int,
    req: ApproveOutlineRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """确认或微调大纲后继续执行后半程流水线"""
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    if task.status != "awaiting_approval":
        from utils.exceptions import AppException
        raise AppException(status_code=400, message=f"任务当前状态为 {task.status}，无需审核大纲")

    outline_art = await ArtifactCRUD.get_artifact_by_step(db, task_id, "outline_plan")
    if outline_art:
        ver = await ArtifactCRUD.create_version(
            db=db,
            artifact_id=outline_art.id,
            content=req.outline_content,
            source_type="outline_approval",
            change_reason="用户审核并确认报告大纲",
            created_by=f"user_{current_user.id}",
            source_step_id="outline_plan",
        )
        await event_bus.publish(
            task_id,
            "artifact.updated",
            {
                "task_id": task_id,
                "artifact_id": outline_art.id,
                "step_id": "outline_plan",
                "logical_name": outline_art.logical_name,
                "version": ver.version,
                "source_type": "outline_approval",
            },
        )
    else:
        outline_art = await ArtifactCRUD.create_artifact(
            db=db,
            report_id=task_id,
            step_id="outline_plan",
            skill_id="planning.outline",
            logical_name="报告大纲",
            filename="报告大纲.md",
            artifact_type="markdown",
            content=req.outline_content,
            source_type="outline_approval",
            change_reason="用户审核并确认报告大纲",
            created_by=f"user_{current_user.id}",
        )

    from pipeline.title_sync import extract_markdown_h1_title, should_auto_replace_title

    if should_auto_replace_title(task):
        extracted_title = extract_markdown_h1_title(req.outline_content)
        if extracted_title and task.title != extracted_title:
            task.title = extracted_title

    dag = dict(task.dag_plan or {})
    dag["paused_after_step"] = None
    dag["run_seq"] = int(dag.get("run_seq") or 0) + 1
    task.dag_plan = dag
    task.status = "running"
    await db.commit()
    await event_bus.publish(task_id, "task.status", {"task_id": task_id, "status": "running"})

    dispatched = False
    if is_celery_available():
        try:
            celery_app.send_task("workers.report_worker.resume_report", args=[task_id])
            dispatched = True
        except Exception as e:
            logger.warning(f"[Report] Celery resume failed, fallback inline: {e}")

    if not dispatched:
        _resume_report_inline(task_id)

    return ApiResponse(status_code=200, message="大纲已确认，继续生成报告", data={"status": "running"})


@router.get("", response_model=ApiResponse[PaginatedResponse[ReportTaskResponse]])
async def list_reports(
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
    page: int = 1,
    page_size: int = 10,
    search: str = None,
    status: str = None,
):
    """获取当前用户的报告列表（支持分页和筛选）"""
    skip = (page - 1) * page_size
    tasks = await ReportCRUD.get_user_tasks(
        db, user_id=current_user.id, skip=skip, limit=page_size,
        search=search, status=status
    )
    total = await ReportCRUD.count_user_tasks(
        db, user_id=current_user.id, search=search, status=status
    )
    total_pages = (total + page_size - 1) // page_size
    return ApiResponse(
        status_code=200,
        message="获取成功",
        data=PaginatedResponse(
            items=[ReportTaskResponse.model_validate(t) for t in tasks],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        ),
    )


@router.get("/stats", response_model=ApiResponse[dict])
async def get_report_stats(
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """获取当前用户的报告统计"""
    from sqlalchemy import func, case
    result = await db.execute(
        select(
            func.count(ReportTask.id).label("total"),
            func.sum(case((ReportTask.status == "completed", 1), else_=0)).label("completed"),
            func.sum(
                case((ReportTask.status.in_(["pending", "running", "planning", "awaiting_approval"]), 1), else_=0)
            ).label("running"),
            func.sum(case((ReportTask.status == "failed", 1), else_=0)).label("failed"),
        ).where(ReportTask.user_id == current_user.id)
    )
    row = result.one()
    return ApiResponse(
        status_code=200,
        message="获取成功",
        data={
            "total": row.total or 0,
            "completed": row.completed or 0,
            "running": row.running or 0,
            "failed": row.failed or 0,
        },
    )


@router.get("/{task_id}", response_model=ApiResponse[ReportTaskResponse])
async def get_report(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    return ApiResponse(
        status_code=200,
        message="获取成功",
        data=ReportTaskResponse.model_validate(task),
    )


@router.get("/{task_id}/status", response_model=ApiResponse[ReportStatusResponse])
async def get_report_status(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task_with_attachments(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    raw_nodes = task.nodes or []
    node_map = {}
    for n in raw_nodes:
        if n.node_id not in node_map or n.id > node_map[n.node_id].id:
            node_map[n.node_id] = n
    raw_nodes = list(node_map.values())

    nodes = []
    for n in raw_nodes:
        node_resp = NodeResponse.model_validate(n)
        if node_resp.output_data:
            content = node_resp.output_data.get("content", "")
            if content:
                node_resp.output_summary = content[:200] if len(content) > 200 else content
        nodes.append(node_resp)

    total_steps = len(raw_nodes)
    completed_steps = sum(1 for n in raw_nodes if n.status == "completed")
    running_node = next((n for n in raw_nodes if n.status == "running"), None)
    progress = {
        "total_steps": total_steps,
        "completed_steps": completed_steps,
        "current_step": running_node.node_id if running_node else None,
    } if total_steps > 0 else None

    attachments = [
        AttachmentResponse(
            id=a.id,
            filename=a.filename,
            file_type=a.file_type,
            status="parsed" if a.parsed_content else "pending",
            parsed_length=len(a.parsed_content) if a.parsed_content else 0,
        )
        for a in (task.attachments or [])
    ]

    return ApiResponse(
        status_code=200,
        message="获取成功",
        data=ReportStatusResponse(
            id=task.id,
            status=task.status,
            mode=task.mode,
            progress=progress,
            nodes=nodes,
            attachments=attachments,
        ),
    )


@router.get("/{task_id}/attachments", response_model=ApiResponse[List[AttachmentResponse]])
async def get_report_attachments(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task_with_attachments(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    attachments = [
        AttachmentResponse(
            id=a.id,
            filename=a.filename,
            file_type=a.file_type,
            status="parsed" if a.parsed_content else "pending",
            parsed_length=len(a.parsed_content) if a.parsed_content else 0,
        )
        for a in (task.attachments or [])
    ]

    return ApiResponse(status_code=200, message="获取成功", data=attachments)


@router.get("/{task_id}/attachments/{attachment_id}/download")
async def download_report_attachment(
    task_id: int,
    attachment_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """下载任务关联的上传附件"""
    task = await ReportCRUD.get_task_with_attachments(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    att = next((a for a in (task.attachments or []) if a.id == attachment_id), None)
    if not att:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="附件不存在")

    upload_dir = Path(f"uploads/reports/{task_id}").resolve()
    file_path = Path(att.file_path).resolve()
    if not str(file_path).startswith(str(upload_dir)) or not file_path.is_file():
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="附件文件已不存在")

    return FileResponse(
        path=str(file_path),
        filename=att.filename,
        media_type=att.file_type or "application/octet-stream",
    )


@router.get("/{task_id}/result", response_model=ApiResponse[ReportResultResponse])
async def get_report_result(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    pdf_url = f"/static/{task.pdf_path}" if task.pdf_path else None
    docx_url = f"/static/{task.docx_path}" if task.docx_path else None

    return ApiResponse(
        status_code=200,
        message="获取成功",
        data=ReportResultResponse(
            task_id=task.id,
            status=task.status,
            title=task.title,
            markdown_content=task.final_report_md,
            pdf_url=pdf_url,
            docx_url=docx_url,
            completed_at=task.updated_at,
        ),
    )


@router.post("/{task_id}/stop", response_model=ApiResponse)
async def stop_report(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    if task.status not in ("pending", "planning", "running", "awaiting_approval"):
        from utils.exceptions import AppException
        raise AppException(
            status_code=400,
            message=f"任务当前状态为 {task.status}，无法停止"
        )

    await ReportCRUD.update_task_status(db, task_id, "cancelled")
    # 清扫仍在 running 的节点为 cancelled（协作式中断到达前避免时间线一直转圈；
    # 执行器探针命中后也会自行标记，二者幂等叠加）
    try:
        await ReportCRUD.cancel_running_nodes(db, task_id)
    except Exception as e:
        logger.warning(f"[Report] 清扫 running 节点失败 task={task_id}: {e}")
    await event_bus.publish(task_id, "task.status", {"task_id": task_id, "status": "cancelled"})
    logger.info(f"[Report] 任务 {task_id} 已被用户 {current_user.id} 停止")
    return ApiResponse(status_code=200, message="任务已停止", data={"status": "cancelled"})


@router.post("/{task_id}/resume", response_model=ApiResponse)
async def resume_report(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """断点续跑：从上次未完成的步骤继续执行（复用已有产物，不重复消耗 Token）。

    - 允许恢复的状态：cancelled / failed
    - 若停止时处于大纲确认点（paused_after_step=outline_plan），恢复后回到 awaiting_approval
    - 递增 run_seq 使旧执行流的取消探针立即失效，防止并发脏写
    """
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    if task.status not in ("cancelled", "failed"):
        from utils.exceptions import AppException
        raise AppException(
            status_code=400,
            message=f"任务当前状态为 {task.status}，仅已停止或失败的任务可以断点续跑",
        )

    dag = dict(task.dag_plan or {})
    dag["run_seq"] = int(dag.get("run_seq") or 0) + 1
    task.dag_plan = dag

    back_to_approval = (
        dag.get("paused_after_step") == "outline_plan"
        and not dag.get("auto_approve")
        and task.mode != "edit"
    )
    next_status = "awaiting_approval" if back_to_approval else "running"
    task.status = next_status
    task.error_msg = None
    await db.commit()
    await event_bus.publish(
        task_id, "task.status", {"task_id": task_id, "status": next_status}
    )

    dispatched = False
    if is_celery_available():
        try:
            celery_app.send_task("workers.report_worker.resume_report", args=[task_id])
            dispatched = True
        except Exception as e:
            logger.warning(f"[Report] Celery resume dispatch failed, fallback inline: {e}")

    if not dispatched:
        _resume_report_inline(task_id)

    logger.info(
        f"[Report] 任务 {task_id} 断点续跑已提交（run_seq={dag['run_seq']}, status={next_status}）"
    )
    return ApiResponse(
        status_code=200,
        message="断点续跑已启动" if not back_to_approval else "已恢复至大纲确认，请审阅大纲后继续",
        data={"status": next_status, "run_seq": dag["run_seq"]},
    )


@router.delete("/{task_id}", response_model=ApiResponse)
async def delete_report(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    cleanup_task_disk_files(task)
    await ReportCRUD.delete_task(db, task_id)
    return ApiResponse(status_code=200, message="删除成功", data=None)


@router.get("/{task_id}/pipeline", response_model=ApiResponse[dict])
async def get_report_pipeline(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task_with_attachments(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    dag_plan = task.dag_plan or {}
    is_pipeline = dag_plan.get("pipeline", False)
    steps = dag_plan.get("steps", [])

    node_map = {}
    for n in (task.nodes or []):
        if n.node_id not in node_map or n.id > node_map[n.node_id].id:
            node_map[n.node_id] = n
    step_details = []

    if is_pipeline and steps:
        for s in steps:
            node = node_map.get(s["id"])
            step_details.append({
                "id": s["id"],
                "name": s.get("name", s["id"]),
                "skill_id": s.get("skill_id", ""),
                "status": node.status if node else "pending",
                "started_at": node.started_at.isoformat() if node and node.started_at else None,
                "completed_at": node.completed_at.isoformat() if node and node.completed_at else None,
            })
    else:
        for n in (task.nodes or []):
            step_details.append({
                "id": n.node_id,
                "name": n.node_id,
                "skill_id": n.agent_type,
                "status": n.status,
                "started_at": n.started_at.isoformat() if n.started_at else None,
                "completed_at": n.completed_at.isoformat() if n.completed_at else None,
            })

    return ApiResponse(
        status_code=200,
        message="获取成功",
        data={
            "pipeline_id": f"pipeline_{task.id}" if is_pipeline else None,
            "task_id": task.id,
            "status": task.status,
            "is_pipeline": is_pipeline,
            "steps": step_details,
        },
    )


@router.get("/{task_id}/steps", response_model=ApiResponse[list])
async def get_report_steps(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task_with_attachments(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    steps = [
        {
            "id": n.node_id,
            "skill_id": n.agent_type,
            "status": n.status,
            "started_at": n.started_at.isoformat() if n.started_at else None,
            "completed_at": n.completed_at.isoformat() if n.completed_at else None,
        }
        for n in (task.nodes or [])
    ]

    return ApiResponse(status_code=200, message="获取成功", data=steps)
