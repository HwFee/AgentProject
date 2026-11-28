import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from crud.report import ReportCRUD
from services.event_bus import event_bus, format_sse_frame
from utils.dependencies import get_current_user, get_db
from utils.exceptions import AppException

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/reports", tags=["stream"])


@router.get("/{task_id}/stream")
async def stream_report_events(
    task_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """实时 SSE 事件流：推送步骤状态、工具事件、流式生成片段、大纲 HITL 与对话回复。"""
    task = await ReportCRUD.get_task(db, task_id)
    if not task or task.user_id != current_user.id:
        raise AppException(status_code=404, message="报告不存在")

    initial_snapshot = {
        "task_id": task.id,
        "status": task.status,
        "paused_after_step": (task.dag_plan or {}).get("paused_after_step"),
        "error_msg": task.error_msg,
    }

    async def event_generator():
        yield format_sse_frame("task.status", initial_snapshot)
        async for msg in event_bus.subscribe(task_id, heartbeat_seconds=15.0):
            if await request.is_disconnected():
                break
            if msg is None:
                yield ": keep-alive\n\n"
                continue
            evt_type = str(msg.get("event") or "message")
            evt_data = msg.get("data") or {}
            yield format_sse_frame(evt_type, evt_data)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
