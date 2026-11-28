import logging
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from models.report import AgentNode, ReportAttachment, ReportTask
from schemas.report import ReportGenerateRequest

logger = logging.getLogger(__name__)


class ReportCRUD:
    """报告任务 CRUD 操作"""

    @staticmethod
    async def create_task(
        db: AsyncSession,
        user_id: int,
        title: str,
        requirement: str,
        mode: str = "generate",
        template_file_id: Optional[int] = None,
        dag_plan: Optional[dict] = None,
    ) -> ReportTask:
        """创建报告任务"""
        task = ReportTask(
            user_id=user_id,
            title=title,
            requirement=requirement,
            status="pending",
            mode=mode,
            template_file_id=template_file_id,
            dag_plan=dag_plan,
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
        return task

    @staticmethod
    async def mark_orphan_running_tasks_failed(
        db: AsyncSession, max_age_seconds: int = 900
    ) -> int:
        """启动兜底：将超时仍卡在 running/planning 的孤儿任务置为 failed"""
        from datetime import timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(seconds=max_age_seconds)
        result = await db.execute(
            select(ReportTask).where(
                ReportTask.status.in_(["running", "planning"]),
                ReportTask.updated_at < cutoff,
            )
        )
        tasks = list(result.scalars().all())
        for t in tasks:
            t.status = "failed"
            t.error_msg = t.error_msg or "任务执行超时或工作进程意外中断，请重跑恢复"
        if tasks:
            await db.commit()
        return len(tasks)

    @staticmethod
    async def heal_placeholder_titles(db: AsyncSession) -> int:
        """回填修复仍停留在 Prompt 占位符的任务标题（从最终报告或产物 H1 提取正式标题）"""
        from models.report import ReportArtifact
        from pipeline.title_sync import extract_markdown_h1_title, should_auto_replace_title

        result = await db.execute(
            select(ReportTask).options(
                selectinload(ReportTask.artifacts).selectinload(ReportArtifact.current_version)
            )
        )
        tasks = list(result.scalars().all())
        updated = 0
        for t in tasks:
            if not should_auto_replace_title(t):
                continue
            candidate = extract_markdown_h1_title(t.final_report_md or "")
            if not candidate and t.artifacts:
                for preferred_step in ("de_ai_polish", "draft_report", "outline_plan"):
                    art = next((a for a in t.artifacts if a.step_id == preferred_step), None)
                    if art and art.current_version and art.current_version.content:
                        candidate = extract_markdown_h1_title(art.current_version.content)
                        if candidate:
                            break
            if candidate and t.title != candidate:
                t.title = candidate
                updated += 1
        if updated:
            await db.commit()
        return updated

    @staticmethod
    async def get_task(db: AsyncSession, task_id: int) -> Optional[ReportTask]:
        """获取单个任务"""
        result = await db.execute(select(ReportTask).where(ReportTask.id == task_id))
        return result.scalar_one_or_none()

    @staticmethod
    async def get_task_with_attachments(
        db: AsyncSession, task_id: int
    ) -> Optional[ReportTask]:
        """获取单个任务，包含节点和附件"""
        result = await db.execute(
            select(ReportTask)
            .where(ReportTask.id == task_id)
            .options(
                selectinload(ReportTask.nodes),
                selectinload(ReportTask.attachments),
            )
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def create_attachment(
        db: AsyncSession,
        task_id: int,
        filename: str,
        file_path: str,
        file_type: str,
    ) -> ReportAttachment:
        """创建附件记录"""
        attachment = ReportAttachment(
            task_id=task_id,
            filename=filename,
            file_path=file_path,
            file_type=file_type,
        )
        db.add(attachment)
        await db.commit()
        await db.refresh(attachment)
        return attachment

    @staticmethod
    async def get_user_tasks(
        db: AsyncSession, user_id: int, skip: int = 0, limit: int = 20,
        search: str = None, status: str = None
    ) -> List[ReportTask]:
        """获取用户的任务列表"""
        query = select(ReportTask).where(ReportTask.user_id == user_id)
        if search:
            query = query.where(ReportTask.title.ilike(f"%{search}%"))
        if status:
            query = query.where(ReportTask.status == status)
        query = query.order_by(ReportTask.created_at.desc()).offset(skip).limit(limit)
        result = await db.execute(query)
        return result.scalars().all()

    @staticmethod
    async def count_user_tasks(
        db: AsyncSession, user_id: int, search: str = None, status: str = None
    ) -> int:
        """统计用户的任务数量"""
        query = select(func.count(ReportTask.id)).where(ReportTask.user_id == user_id)
        if search:
            query = query.where(ReportTask.title.ilike(f"%{search}%"))
        if status:
            query = query.where(ReportTask.status == status)
        result = await db.execute(query)
        return result.scalar()

    @staticmethod
    async def update_task_status(
        db: AsyncSession, task_id: int, status: str, error_msg: str = None
    ):
        """更新任务状态"""
        task = await ReportCRUD.get_task(db, task_id)
        if task:
            task.status = status
            if error_msg:
                task.error_msg = error_msg
            await db.commit()

    @staticmethod
    async def get_task_status(db: AsyncSession, task_id: int) -> Optional[str]:
        """仅读取任务状态列。

        只 select status 列（不走 ORM 实体加载），绕开会话的 identity map，
        取到的是数据库里的最新值，而不是当前会话缓存的旧快照。取消操作由
        API 进程在另一条连接上写入，worker 会话里可能仍缓存着旧的 status。
        """
        result = await db.execute(
            select(ReportTask.status).where(ReportTask.id == task_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def get_task_probe_state(db: AsyncSession, task_id: int):
        """取消探针专用轻量查询：返回 (status, run_seq)，任务不存在返回 None。

        只 select 必要列，绕过 identity map 读取数据库最新值。
        """
        result = await db.execute(
            select(ReportTask.status, ReportTask.dag_plan).where(ReportTask.id == task_id)
        )
        row = result.first()
        if row is None:
            return None
        status, dag_plan = row[0], row[1]
        run_seq = (dag_plan or {}).get("run_seq") if isinstance(dag_plan, dict) else None
        return status, run_seq

    @staticmethod
    async def update_task_status_guarded(
        db: AsyncSession, task_id: int, status: str, error_msg: str = None
    ) -> bool:
        """条件状态跃迁：仅当数据库最新状态非 cancelled 时更新，防止取消竞态被覆写。

        用于 planning/running 等自动状态推进；返回 True 表示实际发生了写入。
        """
        from sqlalchemy import update as sql_update

        values = {"status": status}
        if error_msg:
            values["error_msg"] = error_msg
        result = await db.execute(
            sql_update(ReportTask)
            .where(ReportTask.id == task_id, ReportTask.status != "cancelled")
            .values(**values)
        )
        await db.commit()
        # 使会话内缓存实体失效，避免旧快照
        db.expire_all()
        return (result.rowcount or 0) > 0

    @staticmethod
    async def is_task_cancelled(task_id: int) -> bool:
        """检查任务是否已被用户取消（协作式取消的轻量探针）。

        使用独立会话读取最新状态，避免读到执行会话缓存的旧快照。
        """
        # 延迟导入：config.database 在导入时会创建数据库引擎（有副作用），
        # 只在真正需要时引入，保证 crud 模块在无 DB 环境下可安全导入（如单元测试）。
        from config.database import WorkerSession

        async with WorkerSession() as db:
            status = await ReportCRUD.get_task_status(db, task_id)
            # 任务行不存在（已被删除）时视为已取消：阻止后台 worker 在删除后继续写入孤儿数据
            return status is None or status == "cancelled"

    @staticmethod
    async def update_task_result(
        db: AsyncSession,
        task_id: int,
        markdown: str,
        pdf_path: str = None,
        docx_path: str = None,
    ):
        """更新任务结果。

        若任务当前状态为 cancelled（用户已停止），跳过写入，避免把 cancelled
        覆盖回 completed。状态用 get_task_status 直读数据库，防止读到会话
        缓存的旧快照后误覆盖。
        """
        if await ReportCRUD.get_task_status(db, task_id) == "cancelled":
            logger.info(f"[CRUD] 任务 {task_id} 已取消，跳过结果写入")
            return
        task = await ReportCRUD.get_task(db, task_id)
        if task:
            task.final_report_md = markdown
            task.pdf_path = pdf_path
            task.docx_path = docx_path
            task.status = "completed"
            # 任务完成后清空历史报错，避免 failed 恢复成功的报告详情页残留红色错误横幅
            task.error_msg = None
            await db.commit()

    @staticmethod
    async def create_agent_node(
        db: AsyncSession, task_id: int, node_id: str, agent_type: str, model: str
    ) -> AgentNode:
        """创建 Agent 执行节点记录"""
        node = AgentNode(
            task_id=task_id,
            node_id=node_id,
            agent_type=agent_type,
            model_used=model,
            status="pending",
        )
        db.add(node)
        await db.commit()
        await db.refresh(node)
        return node

    @staticmethod
    async def update_node_status(
        db: AsyncSession,
        node_id: int,
        status: str,
        output_data: dict = None,
        token_usage: dict = None,
    ):
        """更新节点执行状态"""
        from sqlalchemy import select

        result = await db.execute(select(AgentNode).where(AgentNode.id == node_id))
        node = result.scalar_one_or_none()
        if node:
            node.status = status
            if status == "running" and node.started_at is None:
                node.started_at = datetime.now(timezone.utc)
            if status in ("completed", "failed", "cancelled"):
                node.completed_at = datetime.now(timezone.utc)
            if output_data is not None:
                node.output_data = output_data
            if token_usage is not None:
                node.token_usage = token_usage
            await db.commit()

    @staticmethod
    async def cancel_running_nodes(db: AsyncSession, task_id: int) -> int:
        """将任务所有 running 节点批量清扫为 cancelled 并写入 completed_at。

        供 /stop 路由与管理后台停止共用：协作式中断到达前避免时间线一直转圈；
        执行器探针命中后也会自行标记，二者幂等叠加。返回清扫行数。
        """
        from sqlalchemy import update as sql_update

        result = await db.execute(
            sql_update(AgentNode)
            .where(AgentNode.task_id == task_id, AgentNode.status == "running")
            .values(status="cancelled", completed_at=datetime.now(timezone.utc))
        )
        await db.commit()
        return result.rowcount or 0

    @staticmethod
    async def delete_task(db: AsyncSession, task_id: int) -> bool:
        """删除任务（显式逐表级联删除全部关联数据）。

        不使用 ORM 关系级联：async 会话下依赖 flush 期隐式加载，且新增表漏配关系即留孤儿行；
        SQLite 会复用已删除的最大 id，孤儿数据会在同 id 新报告中复活。
        """
        task = await ReportCRUD.get_task(db, task_id)
        if not task:
            return False
        from sqlalchemy import delete, update
        from models.report import (
            ArtifactVersion,
            ReportArtifact,
            ReportChatMessage,
            ReportSource,
            ReportToolEvent,
        )

        artifact_ids = select(ReportArtifact.id).where(ReportArtifact.report_id == task_id)
        await db.execute(
            update(ReportArtifact)
            .where(ReportArtifact.report_id == task_id)
            .values(current_version_id=None)
        )
        await db.execute(delete(ArtifactVersion).where(ArtifactVersion.artifact_id.in_(artifact_ids)))
        await db.execute(delete(ReportArtifact).where(ReportArtifact.report_id == task_id))
        await db.execute(delete(ReportChatMessage).where(ReportChatMessage.report_id == task_id))
        await db.execute(delete(ReportToolEvent).where(ReportToolEvent.report_id == task_id))
        await db.execute(delete(ReportSource).where(ReportSource.report_id == task_id))
        await db.execute(delete(ReportAttachment).where(ReportAttachment.task_id == task_id))
        await db.execute(delete(AgentNode).where(AgentNode.task_id == task_id))
        await db.execute(delete(ReportTask).where(ReportTask.id == task_id))
        await db.commit()
        return True
