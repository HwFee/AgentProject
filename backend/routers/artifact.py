import asyncio
import logging
from datetime import datetime
import os
from typing import List, Optional

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from config.celery import celery_app, is_celery_available
from crud.artifact import ArtifactCRUD
from crud.chat_message import ChatMessageCRUD
from crud.report import ReportCRUD
from crud.source import SourceCRUD
from crud.tool_event import ToolEventCRUD
from models.report import ArtifactVersion
from schemas.responses import ApiResponse
from services.event_bus import event_bus
from utils.dependencies import get_current_user, get_db

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/reports", tags=["artifacts"])


class ArtifactVersionResponse(BaseModel):
    id: int
    version: int
    content: Optional[str] = None
    content_hash: Optional[str] = None
    change_reason: Optional[str] = None
    created_by: Optional[str] = None
    source_type: str
    source_step_id: Optional[str] = None
    extra_metadata: Optional[dict] = None
    created_at: str
    model_config = ConfigDict(from_attributes=True)


class ArtifactResponse(BaseModel):
    id: int
    report_id: int
    step_id: str
    skill_id: str
    logical_name: str
    filename: str
    artifact_type: str
    current_version_id: Optional[int] = None
    current_version: Optional[ArtifactVersionResponse] = None
    version_count: int = 0
    created_at: str
    updated_at: str
    model_config = ConfigDict(from_attributes=True)


class RestoreVersionRequest(BaseModel):
    version_id: int
    created_by: str = "user"


class UpdateArtifactRequest(BaseModel):
    content: str
    change_reason: Optional[str] = "用户手动编辑"


class InlineEditRequest(BaseModel):
    artifact_id: int
    selected_text: str
    instruction: str
    before_context: str = ""
    after_context: str = ""


class ChatEditRequest(BaseModel):
    message: str
    target_step_id: Optional[str] = None
    target_artifact_id: Optional[int] = None


class ToolEventResponse(BaseModel):
    id: int
    report_id: int
    step_id: str
    skill_id: str
    event_type: str
    title: str
    description: Optional[str] = None
    status: str
    input_data: Optional[dict] = None
    output_data: Optional[dict] = None
    artifact_id: Optional[int] = None
    artifact_version_id: Optional[int] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    sort_order: int = 0
    model_config = ConfigDict(from_attributes=True)


class ChatMessageResponse(BaseModel):
    id: int
    report_id: int
    role: str
    content: str
    action_type: Optional[str] = None
    target_step_id: Optional[str] = None
    target_artifact_id: Optional[int] = None
    selection_context: Optional[dict] = None
    status: str
    result_meta: Optional[dict] = None
    created_at: str
    model_config = ConfigDict(from_attributes=True)


class ReportSourceResponse(BaseModel):
    id: int
    report_id: int
    citation_index: int
    title: str
    url: str
    domain: str
    snippet: Optional[str] = None
    fetched_excerpt: Optional[str] = None
    step_id: str
    model_config = ConfigDict(from_attributes=True)


@router.get("/{task_id}/artifacts", response_model=ApiResponse[List[ArtifactResponse]])
async def get_report_artifacts(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    artifacts = await ArtifactCRUD.get_report_artifacts(db, task_id)
    version_counts = {}
    if artifacts:
        version_result = await db.execute(
            select(ArtifactVersion.artifact_id, func.count(ArtifactVersion.id))
            .where(ArtifactVersion.artifact_id.in_([a.id for a in artifacts]))
            .group_by(ArtifactVersion.artifact_id)
        )
        version_counts = {artifact_id: count for artifact_id, count in version_result.all()}
    result = []
    for art in artifacts:
        cv = art.current_version
        cv_resp = None
        if cv:
            cv_resp = ArtifactVersionResponse(
                id=cv.id,
                version=cv.version,
                content=cv.content,
                content_hash=cv.content_hash,
                change_reason=cv.change_reason,
                created_by=cv.created_by,
                source_type=cv.source_type,
                source_step_id=cv.source_step_id,
                extra_metadata=cv.extra_metadata,
                created_at=cv.created_at.isoformat() if cv.created_at else "",
            )
        result.append(ArtifactResponse(
            id=art.id,
            report_id=art.report_id,
            step_id=art.step_id,
            skill_id=art.skill_id,
            logical_name=art.logical_name,
            filename=art.filename,
            artifact_type=art.artifact_type,
            current_version_id=art.current_version_id,
            current_version=cv_resp,
            version_count=version_counts.get(art.id, 0),
            created_at=art.created_at.isoformat() if art.created_at else "",
            updated_at=art.updated_at.isoformat() if art.updated_at else "",
        ))
    return ApiResponse(status_code=200, message="获取成功", data=result)


@router.get("/{task_id}/artifacts/latest", response_model=ApiResponse[Optional[ArtifactResponse]])
async def get_latest_artifact(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    artifacts = await ArtifactCRUD.get_report_artifacts(db, task_id)
    final_art = None
    for art in artifacts:
        if art.logical_name == "最终报告":
            final_art = art
            break
    if not final_art and artifacts:
        final_art = artifacts[-1]
    if not final_art:
        return ApiResponse(status_code=200, message="无产物", data=None)

    versions = await ArtifactCRUD.get_artifact_versions(db, final_art.id)
    cv = final_art.current_version
    cv_resp = None
    if cv:
        cv_resp = ArtifactVersionResponse(
            id=cv.id,
            version=cv.version,
            content=cv.content,
            content_hash=cv.content_hash,
            change_reason=cv.change_reason,
            created_by=cv.created_by,
            source_type=cv.source_type,
            source_step_id=cv.source_step_id,
            extra_metadata=cv.extra_metadata,
            created_at=cv.created_at.isoformat() if cv.created_at else "",
        )
    return ApiResponse(status_code=200, message="获取成功", data=ArtifactResponse(
        id=final_art.id,
        report_id=final_art.report_id,
        step_id=final_art.step_id,
        skill_id=final_art.skill_id,
        logical_name=final_art.logical_name,
        filename=final_art.filename,
        artifact_type=final_art.artifact_type,
        current_version_id=final_art.current_version_id,
        current_version=cv_resp,
        version_count=len(versions),
        created_at=final_art.created_at.isoformat() if final_art.created_at else "",
        updated_at=final_art.updated_at.isoformat() if final_art.updated_at else "",
    ))


@router.get("/{task_id}/artifacts/{artifact_id}", response_model=ApiResponse[ArtifactResponse])
async def get_artifact_detail(
    task_id: int,
    artifact_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    art = await ArtifactCRUD.get_artifact(db, artifact_id)
    if not art or art.report_id != task_id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="产物不存在")

    versions = await ArtifactCRUD.get_artifact_versions(db, art.id)
    cv = art.current_version
    cv_resp = None
    if cv:
        cv_resp = ArtifactVersionResponse(
            id=cv.id,
            version=cv.version,
            content=cv.content,
            content_hash=cv.content_hash,
            change_reason=cv.change_reason,
            created_by=cv.created_by,
            source_type=cv.source_type,
            source_step_id=cv.source_step_id,
            extra_metadata=cv.extra_metadata,
            created_at=cv.created_at.isoformat() if cv.created_at else "",
        )
    return ApiResponse(status_code=200, message="获取成功", data=ArtifactResponse(
        id=art.id,
        report_id=art.report_id,
        step_id=art.step_id,
        skill_id=art.skill_id,
        logical_name=art.logical_name,
        filename=art.filename,
        artifact_type=art.artifact_type,
        current_version_id=art.current_version_id,
        current_version=cv_resp,
        version_count=len(versions),
        created_at=art.created_at.isoformat() if art.created_at else "",
        updated_at=art.updated_at.isoformat() if art.updated_at else "",
    ))


@router.put("/{task_id}/artifacts/{artifact_id}", response_model=ApiResponse[ArtifactVersionResponse])
async def update_artifact_content(
    task_id: int,
    artifact_id: int,
    req: UpdateArtifactRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """手动保存产物编辑内容并创建新版本"""
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    art = await ArtifactCRUD.get_artifact(db, artifact_id)
    if not art or art.report_id != task_id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="产物不存在")

    new_version = await ArtifactCRUD.create_version(
        db=db,
        artifact_id=artifact_id,
        content=req.content,
        source_type="user_edit",
        change_reason=req.change_reason or "用户手动编辑",
        created_by=f"user_{current_user.id}",
    )

    if art.logical_name == "最终报告":
        task.final_report_md = req.content
        task.pdf_path = None
        task.docx_path = None
        await db.commit()

    await event_bus.publish(
        task_id,
        "artifact.updated",
        {
            "task_id": task_id,
            "artifact_id": artifact_id,
            "step_id": art.step_id,
            "logical_name": art.logical_name,
            "version": new_version.version,
            "source_type": "user_edit",
        },
    )

    return ApiResponse(
        status_code=200,
        message="保存成功",
        data=ArtifactVersionResponse(
            id=new_version.id,
            version=new_version.version,
            content=new_version.content,
            content_hash=new_version.content_hash,
            change_reason=new_version.change_reason,
            created_by=new_version.created_by,
            source_type=new_version.source_type,
            source_step_id=new_version.source_step_id,
            extra_metadata=new_version.extra_metadata,
            created_at=new_version.created_at.isoformat() if new_version.created_at else "",
        ),
    )


@router.get("/{task_id}/artifacts/{artifact_id}/versions", response_model=ApiResponse[List[ArtifactVersionResponse]])
async def get_artifact_versions(
    task_id: int,
    artifact_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    art = await ArtifactCRUD.get_artifact(db, artifact_id)
    if not art or art.report_id != task_id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="产物不存在")

    versions = await ArtifactCRUD.get_artifact_versions(db, artifact_id)
    result = [
        ArtifactVersionResponse(
            id=v.id,
            version=v.version,
            content=v.content,
            content_hash=v.content_hash,
            change_reason=v.change_reason,
            created_by=v.created_by,
            source_type=v.source_type,
            source_step_id=v.source_step_id,
            extra_metadata=v.extra_metadata,
            created_at=v.created_at.isoformat() if v.created_at else "",
        )
        for v in versions
    ]
    return ApiResponse(status_code=200, message="获取成功", data=result)


@router.post("/{task_id}/artifacts/{artifact_id}/restore", response_model=ApiResponse[ArtifactVersionResponse])
async def restore_artifact_version(
    task_id: int,
    artifact_id: int,
    req: RestoreVersionRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    art = await ArtifactCRUD.get_artifact(db, artifact_id)
    if not art or art.report_id != task_id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="产物不存在")

    try:
        new_version = await ArtifactCRUD.restore_version(
            db, artifact_id, req.version_id, created_by=req.created_by
        )
    except ValueError as e:
        from utils.exceptions import AppException
        raise AppException(status_code=400, message=str(e))

    if art.logical_name == "最终报告":
        task.final_report_md = new_version.content
        task.pdf_path = None
        task.docx_path = None
        await db.commit()

    await event_bus.publish(
        task_id,
        "artifact.updated",
        {
            "task_id": task_id,
            "artifact_id": artifact_id,
            "step_id": art.step_id,
            "logical_name": art.logical_name,
            "version": new_version.version,
            "source_type": new_version.source_type,
        },
    )

    return ApiResponse(
        status_code=200,
        message="版本恢复成功",
        data=ArtifactVersionResponse(
            id=new_version.id,
            version=new_version.version,
            content=new_version.content,
            content_hash=new_version.content_hash,
            change_reason=new_version.change_reason,
            created_by=new_version.created_by,
            source_type=new_version.source_type,
            source_step_id=new_version.source_step_id,
            extra_metadata=new_version.extra_metadata,
            created_at=new_version.created_at.isoformat() if new_version.created_at else "",
        ),
    )


@router.post("/{task_id}/export", response_model=ApiResponse[dict])
async def export_report_files(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """按需重新导出最新最终报告为 PDF 与 DOCX"""
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    content = task.final_report_md or ""
    if not content:
        artifacts = await ArtifactCRUD.get_report_artifacts(db, task_id)
        final_art = next((a for a in artifacts if a.logical_name == "最终报告"), None)
        if final_art and final_art.current_version:
            content = final_art.current_version.content or ""

    if not content:
        from utils.exceptions import AppException
        raise AppException(status_code=400, message="暂无可导出的报告内容")

    from services.export import ExportService

    ts = int(datetime.now().timestamp())
    pdf_filename = f"report_{task_id}_{ts}.pdf"
    docx_filename = f"report_{task_id}_{ts}.docx"
    pdf_full = "/".join(["images", "reports", pdf_filename])
    docx_full = "/".join(["images", "reports", docx_filename])
    os.makedirs(os.path.dirname(pdf_full), exist_ok=True)

    pdf_path = "/".join(["reports", pdf_filename]) if ExportService.export_pdf(content, pdf_full) else None
    docx_path = "/".join(["reports", docx_filename]) if ExportService.export_docx(content, docx_full) else None

    task.pdf_path = pdf_path
    task.docx_path = docx_path
    await db.commit()

    return ApiResponse(
        status_code=200,
        message="导出成功",
        data={
            "pdf_path": pdf_path,
            "docx_path": docx_path,
            "pdf_url": f"/static/{pdf_path}" if pdf_path else None,
            "docx_url": f"/static/{docx_path}" if docx_path else None,
        },
    )


@router.post("/{task_id}/inline-edit", status_code=202)
async def inline_edit_artifact(
    task_id: int,
    req: InlineEditRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """异步划词局部改写：立即持久化用户指令消息并返回 202，后台流式改写选区"""
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    if task.status not in ("completed", "failed", "awaiting_approval"):
        from utils.exceptions import AppException
        raise AppException(status_code=400, message="当前状态不支持局部改写")

    art = await ArtifactCRUD.get_artifact(db, req.artifact_id)
    if not art or art.report_id != task_id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="产物不存在")

    current_content = (art.current_version.content if art.current_version else "") or ""
    if not req.selected_text or req.selected_text not in current_content:
        from utils.exceptions import AppException
        raise AppException(status_code=400, message="未能在当前文档中精确定位所选文本，请重新选择")

    selection_ctx = {
        "selected_text": req.selected_text,
        "before_context": req.before_context[:300],
        "after_context": req.after_context[:300],
    }
    user_msg = await ChatMessageCRUD.create_message(
        db,
        report_id=task_id,
        role="user",
        content=f"[划词改写] {req.instruction}",
        action_type="inline_edit",
        target_artifact_id=req.artifact_id,
        selection_context=selection_ctx,
        status="completed",
    )
    assistant_msg = await ChatMessageCRUD.create_message(
        db,
        report_id=task_id,
        role="assistant",
        content="",
        action_type="inline_edit",
        target_artifact_id=req.artifact_id,
        selection_context=selection_ctx,
        status="pending",
    )

    dispatched = False
    if is_celery_available():
        try:
            celery_app.send_task(
                "workers.report_worker.run_inline_edit_task",
                args=[
                    task_id,
                    assistant_msg.id,
                    req.artifact_id,
                    req.selected_text,
                    req.instruction,
                    req.before_context,
                    req.after_context,
                    current_user.id,
                ],
            )
            dispatched = True
        except Exception as e:
            logger.warning(f"[InlineEdit] Celery dispatch failed, fallback inline: {e}")

    if not dispatched:
        from workers.report_worker import _run_inline_edit_async

        asyncio.create_task(
            _run_inline_edit_async(
                task_id=task_id,
                message_id=assistant_msg.id,
                artifact_id=req.artifact_id,
                selected_text=req.selected_text,
                instruction=req.instruction,
                before_context=req.before_context,
                after_context=req.after_context,
                user_id=current_user.id,
            )
        )

    payload = ApiResponse(
        status_code=202,
        message="局部改写指令已提交",
        data={
            "action": "inline_edit",
            "status": "pending",
            "message_id": assistant_msg.id,
            "user_message_id": user_msg.id,
        },
    ).model_dump()
    return JSONResponse(status_code=202, content=payload)


@router.post("/{task_id}/chat", status_code=202)
async def chat_edit(
    task_id: int,
    req: ChatEditRequest,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """异步提交对话编辑指令（持久化消息并通过 SSE 推送进展）"""
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    if task.status not in ("completed", "failed"):
        from utils.exceptions import AppException
        raise AppException(status_code=400, message="报告尚未完成，无法编辑")

    user_msg = await ChatMessageCRUD.create_message(
        db,
        report_id=task_id,
        role="user",
        content=req.message,
        target_step_id=req.target_step_id,
        target_artifact_id=req.target_artifact_id,
        status="completed",
    )
    assistant_msg = await ChatMessageCRUD.create_message(
        db,
        report_id=task_id,
        role="assistant",
        content="",
        action_type="pending",
        target_step_id=req.target_step_id,
        target_artifact_id=req.target_artifact_id,
        status="pending",
    )

    dispatched = False
    if is_celery_available():
        try:
            celery_app.send_task(
                "workers.report_worker.run_chat_task",
                args=[
                    task_id,
                    assistant_msg.id,
                    req.message,
                    req.target_step_id,
                    req.target_artifact_id,
                    current_user.id,
                ],
            )
            dispatched = True
        except Exception as e:
            logger.warning(f"[Chat] Celery dispatch failed, fallback inline: {e}")

    if not dispatched:
        from workers.report_worker import _run_chat_async

        asyncio.create_task(
            _run_chat_async(
                task_id=task_id,
                message_id=assistant_msg.id,
                message=req.message,
                target_step_id=req.target_step_id,
                target_artifact_id=req.target_artifact_id,
                user_id=current_user.id,
            )
        )

    payload = ApiResponse(
        status_code=202,
        message="修改指令已提交",
        data={
            "action": "queued",
            "status": "pending",
            "message_id": assistant_msg.id,
            "user_message_id": user_msg.id,
        },
    ).model_dump()
    return JSONResponse(status_code=202, content=payload)


@router.post("/{task_id}/rerun/{step_id}", status_code=202)
async def rerun_step(
    task_id: int,
    step_id: str,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """异步触发从指定步骤重跑"""
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    if task.status not in ("completed", "failed", "cancelled"):
        from utils.exceptions import AppException
        raise AppException(status_code=400, message="报告尚未完成，无法重跑")

    # 递增 run_seq：若存在残留旧执行流，其取消探针将立即命中，防止并发脏写；
    # 同时将状态置离 cancelled/failed，否则后台 rerun_from_step 的
    # update_task_status_guarded（条件 status != 'cancelled'）必然拦截导致重跑必败。
    # 入队后、启动前若再次被 /stop 取消，仍会被守卫精准拦下。
    dag = dict(task.dag_plan or {})
    dag["run_seq"] = int(dag.get("run_seq") or 0) + 1
    task.dag_plan = dag
    task.status = "running"
    task.error_msg = None
    await db.commit()
    await event_bus.publish(task_id, "task.status", {"task_id": task_id, "status": "running"})

    await ChatMessageCRUD.create_message(
        db,
        report_id=task_id,
        role="user",
        content=f"@{step_id} 重跑步骤及其下游",
        action_type="rerun",
        target_step_id=step_id,
        status="completed",
    )
    assistant_msg = await ChatMessageCRUD.create_message(
        db,
        report_id=task_id,
        role="assistant",
        content="",
        action_type="rerun",
        target_step_id=step_id,
        status="pending",
    )

    dispatched = False
    if is_celery_available():
        try:
            celery_app.send_task(
                "workers.report_worker.run_rerun_task",
                args=[task_id, step_id, assistant_msg.id, current_user.id],
            )
            dispatched = True
        except Exception as e:
            logger.warning(f"[Rerun] Celery dispatch failed, fallback inline: {e}")

    if not dispatched:
        from workers.report_worker import _run_rerun_async

        asyncio.create_task(
            _run_rerun_async(
                task_id=task_id,
                step_id=step_id,
                message_id=assistant_msg.id,
                user_id=current_user.id,
            )
        )

    payload = ApiResponse(
        status_code=202,
        message="重跑任务已提交",
        data={
            "action": "rerun",
            "step_id": step_id,
            "status": "running",
            "message_id": assistant_msg.id,
        },
    ).model_dump()
    return JSONResponse(status_code=202, content=payload)


@router.get("/{task_id}/chat/messages", response_model=ApiResponse[List[ChatMessageResponse]])
async def get_chat_messages(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    msgs = await ChatMessageCRUD.get_messages_by_report(db, task_id)
    data = [
        ChatMessageResponse(
            id=m.id,
            report_id=m.report_id,
            role=m.role,
            content=m.content,
            action_type=m.action_type,
            target_step_id=m.target_step_id,
            target_artifact_id=m.target_artifact_id,
            selection_context=m.selection_context,
            status=m.status,
            result_meta=m.result_meta,
            created_at=m.created_at.isoformat() if m.created_at else "",
        )
        for m in msgs
    ]
    return ApiResponse(status_code=200, message="获取成功", data=data)


@router.get("/{task_id}/sources", response_model=ApiResponse[List[ReportSourceResponse]])
async def get_report_sources(
    task_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    sources = await SourceCRUD.get_sources_by_report(db, task_id)
    data = [ReportSourceResponse.model_validate(s) for s in sources]
    return ApiResponse(status_code=200, message="获取成功", data=data)


@router.get("/{task_id}/tool-events", response_model=ApiResponse[List[ToolEventResponse]])
async def get_tool_events(
    task_id: int,
    step_id: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        from utils.exceptions import AppException
        raise AppException(status_code=404, message="报告不存在")

    if step_id:
        events = await ToolEventCRUD.get_events_by_step(db, task_id, step_id)
    else:
        events = await ToolEventCRUD.get_events_by_report(db, task_id)

    result = [
        ToolEventResponse(
            id=evt.id,
            report_id=evt.report_id,
            step_id=evt.step_id,
            skill_id=evt.skill_id,
            event_type=evt.event_type,
            title=evt.title,
            description=evt.description,
            status=evt.status,
            input_data=evt.input_data,
            output_data=evt.output_data,
            artifact_id=evt.artifact_id,
            artifact_version_id=evt.artifact_version_id,
            started_at=evt.started_at.isoformat() if evt.started_at else None,
            completed_at=evt.completed_at.isoformat() if evt.completed_at else None,
            sort_order=evt.sort_order,
        )
        for evt in events
    ]
    return ApiResponse(status_code=200, message="获取成功", data=result)
