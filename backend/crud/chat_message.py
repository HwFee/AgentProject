from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.report import ReportChatMessage


class ChatMessageCRUD:
    """持久化对话编辑消息 CRUD"""

    @staticmethod
    async def create_message(
        db: AsyncSession,
        report_id: int,
        role: str,
        content: str,
        action_type: Optional[str] = None,
        target_step_id: Optional[str] = None,
        target_artifact_id: Optional[int] = None,
        selection_context: Optional[dict] = None,
        status: str = "completed",
        result_meta: Optional[dict] = None,
    ) -> ReportChatMessage:
        msg = ReportChatMessage(
            report_id=report_id,
            role=role,
            content=content,
            action_type=action_type,
            target_step_id=target_step_id,
            target_artifact_id=target_artifact_id,
            selection_context=selection_context,
            status=status,
            result_meta=result_meta,
        )
        db.add(msg)
        await db.commit()
        await db.refresh(msg)
        return msg

    @staticmethod
    async def update_message(
        db: AsyncSession,
        message_id: int,
        *,
        content: Optional[str] = None,
        status: Optional[str] = None,
        action_type: Optional[str] = None,
        result_meta: Optional[dict] = None,
    ) -> Optional[ReportChatMessage]:
        result = await db.execute(
            select(ReportChatMessage).where(ReportChatMessage.id == message_id)
        )
        msg = result.scalar_one_or_none()
        if not msg:
            return None
        if content is not None:
            msg.content = content
        if status is not None:
            msg.status = status
        if action_type is not None:
            msg.action_type = action_type
        if result_meta is not None:
            msg.result_meta = result_meta
        await db.commit()
        await db.refresh(msg)
        return msg

    @staticmethod
    async def get_messages_by_report(
        db: AsyncSession, report_id: int
    ) -> List[ReportChatMessage]:
        result = await db.execute(
            select(ReportChatMessage)
            .where(ReportChatMessage.report_id == report_id)
            .order_by(ReportChatMessage.created_at.asc(), ReportChatMessage.id.asc())
        )
        return list(result.scalars().all())

    @staticmethod
    async def mark_orphan_pending_messages_failed(db: AsyncSession) -> int:
        result = await db.execute(
            select(ReportChatMessage).where(
                ReportChatMessage.status.in_(["pending", "streaming"])
            )
        )
        msgs = list(result.scalars().all())
        for m in msgs:
            m.status = "failed"
            if not m.content:
                m.content = "服务重启或连接中断，请重新发送修改指令"
        if msgs:
            await db.commit()
        return len(msgs)
