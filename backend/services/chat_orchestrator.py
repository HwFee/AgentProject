import json
import logging
import os
from datetime import datetime
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from crud.artifact import ArtifactCRUD
from crud.chat_message import ChatMessageCRUD
from crud.report import ReportCRUD
from crud.source import SourceCRUD
from pipeline.executor import PipelineExecutor
from pipeline.planner import PipelinePlanner
from pipeline.types import PipelineContext, PipelinePlan
from services.event_bus import event_bus

logger = logging.getLogger(__name__)

STEP_DEPENDENCY_MAP = {
    "requirement_intake": [],
    "outline_plan": ["requirement_intake"],
    "research_collect": ["outline_plan"],
    "data_analyze": ["outline_plan"],
    "draft_report": ["outline_plan", "research_collect", "data_analyze"],
    "de_ai_polish": ["draft_report"],
    "quality_check": ["de_ai_polish", "requirement_intake"],
    "export_files": ["quality_check"],
}

STEP_DOWNSTREAM_MAP = {
    "requirement_intake": [
        "outline_plan",
        "research_collect",
        "data_analyze",
        "draft_report",
        "de_ai_polish",
        "quality_check",
        "export_files",
    ],
    "outline_plan": [
        "research_collect",
        "data_analyze",
        "draft_report",
        "de_ai_polish",
        "quality_check",
        "export_files",
    ],
    "research_collect": [
        "draft_report",
        "de_ai_polish",
        "quality_check",
        "export_files",
    ],
    "data_analyze": [
        "draft_report",
        "de_ai_polish",
        "quality_check",
        "export_files",
    ],
    "draft_report": ["de_ai_polish", "quality_check", "export_files"],
    "de_ai_polish": ["quality_check", "export_files"],
    "quality_check": ["export_files"],
    "export_files": [],
}

SKILL_ID_TO_STEP = {
    "requirement.intake": "requirement_intake",
    "planning.outline": "outline_plan",
    "research.collect": "research_collect",
    "data.analyze": "data_analyze",
    "writing.draft_report": "draft_report",
    "writing.de_ai_polish": "de_ai_polish",
    "review.quality_check": "quality_check",
    "export.report_files": "export_files",
}


class ChatOrchestrator:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def process_message(
        self,
        task_id: int,
        message: str,
        target_step_id: Optional[str] = None,
        target_artifact_id: Optional[int] = None,
        user_id: int = 0,
        message_id: Optional[int] = None,
    ) -> dict:
        task = await ReportCRUD.get_task(db=self.db, task_id=task_id)
        if not task:
            return {"error": "Task not found", "action": "none"}

        mentioned_step_id = self._infer_mentioned_step(message)
        step_id = target_step_id or mentioned_step_id
        if step_id:
            return await self.rerun_from_step(
                task_id=task_id,
                step_id=step_id,
                user_id=user_id,
                change_reason=message,
                message_id=message_id,
            )

        if target_artifact_id:
            return await self._edit_artifact(
                task_id=task_id,
                artifact_id=target_artifact_id,
                message=message,
                user_id=user_id,
                message_id=message_id,
            )

        step_id = self._infer_target_step(message)
        if step_id:
            return await self.rerun_from_step(
                task_id=task_id,
                step_id=step_id,
                user_id=user_id,
                change_reason=message,
                message_id=message_id,
            )

        return await self._edit_final_report(
            task_id=task_id,
            message=message,
            user_id=user_id,
            message_id=message_id,
        )

    async def process_message_async(
        self,
        task_id: int,
        message_id: int,
        message: str,
        target_step_id: Optional[str] = None,
        target_artifact_id: Optional[int] = None,
        user_id: int = 0,
    ) -> dict:
        await ChatMessageCRUD.update_message(self.db, message_id, status="streaming")
        try:
            result = await self.process_message(
                task_id=task_id,
                message=message,
                target_step_id=target_step_id,
                target_artifact_id=target_artifact_id,
                user_id=user_id,
                message_id=message_id,
            )
            summary = self._summarize_result(result)
            status = "failed" if result.get("error") or result.get("status") == "failed" else "completed"
            await ChatMessageCRUD.update_message(
                self.db,
                message_id,
                content=summary,
                status=status,
                action_type=result.get("action", "none"),
                result_meta=result,
            )
            await event_bus.publish(
                task_id,
                "chat.completed",
                {
                    "message_id": message_id,
                    "action_type": result.get("action", "none"),
                    "status": status,
                    "content": summary,
                    "result_meta": result,
                },
            )
            return result
        except Exception as e:
            logger.exception(f"[ChatOrchestrator] process_message_async failed: {e}")
            err_text = f"处理失败：{e}"
            await ChatMessageCRUD.update_message(
                self.db,
                message_id,
                content=err_text,
                status="failed",
                action_type="none",
                result_meta={"error": str(e)},
            )
            await event_bus.publish(
                task_id,
                "chat.completed",
                {
                    "message_id": message_id,
                    "action_type": "none",
                    "status": "failed",
                    "content": err_text,
                    "result_meta": {"error": str(e)},
                },
            )
            return {"error": str(e), "action": "none"}

    async def rerun_from_step_async(
        self,
        task_id: int,
        step_id: str,
        message_id: Optional[int] = None,
        user_id: int = 0,
        change_reason: str = "User requested rerun",
    ) -> dict:
        if message_id:
            await ChatMessageCRUD.update_message(self.db, message_id, status="streaming")
        result = await self.rerun_from_step(
            task_id=task_id,
            step_id=step_id,
            user_id=user_id,
            change_reason=change_reason,
            message_id=message_id,
        )
        summary = self._summarize_result(result)
        status = "failed" if result.get("error") or result.get("status") == "failed" else "completed"
        if message_id:
            await ChatMessageCRUD.update_message(
                self.db,
                message_id,
                content=summary,
                status=status,
                action_type=result.get("action", "rerun"),
                result_meta=result,
            )
            await event_bus.publish(
                task_id,
                "chat.completed",
                {
                    "message_id": message_id,
                    "action_type": result.get("action", "rerun"),
                    "status": status,
                    "content": summary,
                    "result_meta": result,
                },
            )
        return result

    async def rerun_from_step(
        self,
        task_id: int,
        step_id: str,
        user_id: int = 0,
        change_reason: str = "User requested rerun",
        message_id: Optional[int] = None,
    ) -> dict:
        task = await ReportCRUD.get_task_with_attachments(db=self.db, task_id=task_id)
        if not task:
            return {"error": "Task not found", "action": "none"}

        planner = PipelinePlanner()
        plan = planner.plan(task)

        step_map = {s.id: s for s in plan.steps}
        if step_id not in step_map:
            return {"error": f"Step {step_id} not found", "action": "none"}

        affected_steps = [step_id] + STEP_DOWNSTREAM_MAP.get(step_id, [])
        affected_steps = [s for s in affected_steps if s in step_map]

        context = await self._rebuild_context(task, plan)

        from workers.report_worker import _build_skill_pool

        skill_pool = _build_skill_pool()

        partial_plan = PipelinePlan(
            id=f"rerun_{plan.id}_{step_id}",
            task_id=task_id,
            steps=[step_map[s] for s in affected_steps],
        )

        dag = dict(task.dag_plan or {})
        run_seq = int(dag.get("run_seq") or 0)
        final_report_snapshot = task.final_report_md

        executor = PipelineExecutor(partial_plan, skill_pool, self.db, run_seq=run_seq or None)
        executor._step_results = {
            sid: {"output": context.artifacts.get(step_map[sid].output_key, "")}
            for sid in step_map
            if sid not in affected_steps
        }

        if not await ReportCRUD.update_task_status_guarded(self.db, task_id, "running"):
            return {
                "action": "rerun",
                "step_id": step_id,
                "affected_steps": affected_steps,
                "status": "cancelled",
                "error": "任务已被取消，重跑未启动",
            }
        await event_bus.publish(task_id, "task.status", {"task_id": task_id, "status": "running"})

        if message_id:
            await event_bus.publish(
                task_id,
                "chat.delta",
                {"message_id": message_id, "delta": f"正在从「{step_map[step_id].name}」开始重跑后续步骤...\n"},
            )

        try:
            context = await executor.execute(context)

            if executor._cancelled or await ReportCRUD.is_task_cancelled(task_id):
                logger.info(f"[ChatOrchestrator] 重跑任务 {task_id} 已取消，跳过导出与完成广播")
                return {
                    "action": "rerun",
                    "step_id": step_id,
                    "affected_steps": affected_steps,
                    "status": "cancelled",
                }

            final_report = (
                context.artifacts.get("polished_report")
                or context.artifacts.get("draft_report")
                or final_report_snapshot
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
                self.db, task_id, final_report, pdf_path, docx_path
            )
            try:
                from pipeline.title_sync import extract_markdown_h1_title, should_auto_replace_title

                latest_task = await ReportCRUD.get_task(self.db, task_id)
                if latest_task and should_auto_replace_title(latest_task):
                    h1_title = extract_markdown_h1_title(final_report)
                    if h1_title and latest_task.title != h1_title:
                        latest_task.title = h1_title
                        await self.db.commit()
            except Exception:
                pass
            await event_bus.publish(
                task_id, "task.status", {"task_id": task_id, "status": "completed"}
            )

            return {
                "action": "rerun",
                "step_id": step_id,
                "affected_steps": affected_steps,
                "change_reason": change_reason,
                "status": "completed",
            }
        except Exception as e:
            logger.exception(f"[ChatOrchestrator] Rerun failed: {e}")
            await ReportCRUD.update_task_status_guarded(
                self.db, task_id, "failed", error_msg=f"Rerun failed: {str(e)}"
            )
            await event_bus.publish(
                task_id, "task.status", {"task_id": task_id, "status": "failed", "error_msg": str(e)}
            )
            return {
                "action": "rerun",
                "step_id": step_id,
                "affected_steps": affected_steps,
                "status": "failed",
                "error": str(e),
            }

    async def inline_edit_async(
        self,
        task_id: int,
        message_id: int,
        artifact_id: int,
        selected_text: str,
        instruction: str,
        before_context: str = "",
        after_context: str = "",
        user_id: int = 0,
    ) -> dict:
        await ChatMessageCRUD.update_message(self.db, message_id, status="streaming")
        try:
            artifact = await ArtifactCRUD.get_artifact(self.db, artifact_id)
            if not artifact or artifact.report_id != task_id:
                raise ValueError("产物不存在")

            current_content = (
                artifact.current_version.content if artifact.current_version else ""
            ) or ""
            if not selected_text or selected_text not in current_content:
                raise ValueError("未能在当前文档中精确定位所选文本，请重新选择")

            from services.llm_client import DeepSeekClient
            from services.model_router import ModelRouter

            client = DeepSeekClient()
            model = ModelRouter.select("write")
            messages = [
                {
                    "role": "system",
                    "content": (
                        "你是一个精确的文档局部编辑助手。用户选定了文档中的一段文字并给出修改指令。"
                        "请只输出改写后的该片段正文（保持 Markdown 格式与前后衔接一致），不要输出解释或前后文。"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"上文片段：\n{before_context[-300:]}\n\n"
                        f"【待改写选区】：\n{selected_text}\n\n"
                        f"下文片段：\n{after_context[:300]}\n\n"
                        f"修改指令：{instruction}"
                    ),
                },
            ]

            async def _on_delta(delta: str):
                await event_bus.publish(
                    task_id, "chat.delta", {"message_id": message_id, "delta": delta}
                )

            resp = await client.chat_stream(messages=messages, model=model, on_delta=_on_delta)
            rewritten = (resp.get("content") or selected_text).strip()
            new_content = current_content.replace(selected_text, rewritten, 1)

            new_version = await ArtifactCRUD.create_version(
                db=self.db,
                artifact_id=artifact_id,
                content=new_content,
                source_type="inline_edit",
                change_reason=f"划词改写: {instruction[:120]}",
                created_by=f"user_{user_id}",
                metadata={"selected_text": selected_text[:200], "rewritten_preview": rewritten[:200]},
            )

            if artifact.logical_name == "最终报告":
                task = await ReportCRUD.get_task(self.db, task_id)
                if task:
                    task.final_report_md = new_content
                    task.pdf_path = None
                    task.docx_path = None
                    await self.db.commit()

            result_payload = {
                "action": "inline_edit",
                "artifact_id": artifact_id,
                "new_version": new_version.version,
                "rewritten_text": rewritten,
                "status": "completed",
            }
            summary = f"已完成局部改写并保存为 v{new_version.version}。"
            await ChatMessageCRUD.update_message(
                self.db,
                message_id,
                content=summary,
                status="completed",
                action_type="inline_edit",
                result_meta=result_payload,
            )
            await event_bus.publish(
                task_id,
                "artifact.updated",
                {
                    "task_id": task_id,
                    "artifact_id": artifact_id,
                    "step_id": artifact.step_id,
                    "logical_name": artifact.logical_name,
                    "version": new_version.version,
                    "source_type": "inline_edit",
                },
            )
            await event_bus.publish(
                task_id,
                "chat.completed",
                {
                    "message_id": message_id,
                    "action_type": "inline_edit",
                    "status": "completed",
                    "content": summary,
                    "result_meta": result_payload,
                },
            )
            return result_payload
        except Exception as e:
            logger.exception(f"[ChatOrchestrator] inline_edit_async failed: {e}")
            err_text = f"局部改写失败：{e}"
            await ChatMessageCRUD.update_message(
                self.db,
                message_id,
                content=err_text,
                status="failed",
                action_type="inline_edit",
                result_meta={"error": str(e)},
            )
            await event_bus.publish(
                task_id,
                "chat.completed",
                {
                    "message_id": message_id,
                    "action_type": "inline_edit",
                    "status": "failed",
                    "content": err_text,
                    "result_meta": {"error": str(e)},
                },
            )
            return {"error": str(e), "action": "none"}

    async def inline_edit(
        self,
        task_id: int,
        artifact_id: int,
        selected_text: str,
        instruction: str,
        before_context: str = "",
        after_context: str = "",
        user_id: int = 0,
    ) -> dict:
        artifact = await ArtifactCRUD.get_artifact(self.db, artifact_id)
        if not artifact or artifact.report_id != task_id:
            return {"error": "Artifact not found", "action": "none"}

        current_content = (
            artifact.current_version.content if artifact.current_version else ""
        ) or ""
        if not selected_text or selected_text not in current_content:
            return {"error": "未能在当前文档中精确定位所选文本，请重试选择", "action": "none"}

        selection_ctx = {
            "selected_text": selected_text,
            "before_context": before_context[:300],
            "after_context": after_context[:300],
        }
        await ChatMessageCRUD.create_message(
            self.db,
            report_id=task_id,
            role="user",
            content=f"[划词改写] {instruction}",
            action_type="inline_edit",
            target_artifact_id=artifact_id,
            selection_context=selection_ctx,
            status="completed",
        )
        assistant_msg = await ChatMessageCRUD.create_message(
            self.db,
            report_id=task_id,
            role="assistant",
            content="",
            action_type="inline_edit",
            target_artifact_id=artifact_id,
            selection_context=selection_ctx,
            status="streaming",
        )

        from services.llm_client import DeepSeekClient
        from services.model_router import ModelRouter

        client = DeepSeekClient()
        model = ModelRouter.select("write")
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个精确的文档局部编辑助手。用户选定了文档中的一段文字并给出修改指令。"
                    "请只输出改写后的该片段正文（保持 Markdown 格式与前后衔接一致），不要输出解释或前后文。"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"上文片段：\n{before_context[-300:]}\n\n"
                    f"【待改写选区】：\n{selected_text}\n\n"
                    f"下文片段：\n{after_context[:300]}\n\n"
                    f"修改指令：{instruction}"
                ),
            },
        ]

        async def _on_delta(delta: str):
            await event_bus.publish(
                task_id, "chat.delta", {"message_id": assistant_msg.id, "delta": delta}
            )

        resp = await client.chat_stream(messages=messages, model=model, on_delta=_on_delta)
        rewritten = (resp.get("content") or selected_text).strip()
        new_content = current_content.replace(selected_text, rewritten, 1)

        new_version = await ArtifactCRUD.create_version(
            db=self.db,
            artifact_id=artifact_id,
            content=new_content,
            source_type="inline_edit",
            change_reason=f"划词改写: {instruction[:120]}",
            created_by=f"user_{user_id}",
            metadata={"selected_text": selected_text[:200], "rewritten_preview": rewritten[:200]},
        )

        if artifact.logical_name == "最终报告":
            task = await ReportCRUD.get_task(self.db, task_id)
            if task:
                task.final_report_md = new_content
                task.pdf_path = None
                task.docx_path = None
                await self.db.commit()

        result_payload = {
            "action": "inline_edit",
            "artifact_id": artifact_id,
            "new_version": new_version.version,
            "rewritten_text": rewritten,
            "status": "completed",
        }
        summary = f"已完成局部改写并保存为 v{new_version.version}。"
        await ChatMessageCRUD.update_message(
            self.db,
            assistant_msg.id,
            content=summary,
            status="completed",
            action_type="inline_edit",
            result_meta=result_payload,
        )
        await event_bus.publish(
            task_id,
            "artifact.updated",
            {
                "task_id": task_id,
                "artifact_id": artifact_id,
                "step_id": artifact.step_id,
                "logical_name": artifact.logical_name,
                "version": new_version.version,
                "source_type": "inline_edit",
            },
        )
        await event_bus.publish(
            task_id,
            "chat.completed",
            {
                "message_id": assistant_msg.id,
                "action_type": "inline_edit",
                "status": "completed",
                "content": summary,
                "result_meta": result_payload,
            },
        )
        return result_payload

    async def _edit_artifact(
        self,
        task_id: int,
        artifact_id: int,
        message: str,
        user_id: int = 0,
        message_id: Optional[int] = None,
    ) -> dict:
        artifact = await ArtifactCRUD.get_artifact(self.db, artifact_id)
        if not artifact or artifact.report_id != task_id:
            return {"error": "Artifact not found", "action": "none"}

        current_content = ""
        if artifact.current_version:
            current_content = artifact.current_version.content or ""

        from services.llm_client import DeepSeekClient
        from services.model_router import ModelRouter

        client = DeepSeekClient()
        model = ModelRouter.select("write")

        messages = [
            {
                "role": "system",
                "content": "你是一个文档编辑助手。请根据用户的修改指令，修改以下文档内容。直接输出修改后的完整文档，不要解释修改过程。",
            },
            {"role": "user", "content": f"修改指令：{message}\n\n当前文档内容：\n{current_content}"},
        ]

        async def _on_delta(delta: str):
            await event_bus.publish(
                task_id,
                "artifact.delta",
                {"artifact_id": artifact_id, "step_id": artifact.step_id, "delta": delta},
            )

        if message_id:
            await event_bus.publish(
                task_id,
                "chat.delta",
                {"message_id": message_id, "delta": f"正在按指令改写「{artifact.filename}」...\n"},
            )

        response = await client.chat_stream(messages=messages, model=model, on_delta=_on_delta)
        new_content = response.get("content", current_content)

        new_version = await ArtifactCRUD.create_version(
            db=self.db,
            artifact_id=artifact_id,
            content=new_content,
            source_type="chat_edit",
            change_reason=message,
            created_by=f"user_{user_id}",
        )

        if artifact.logical_name == "最终报告":
            task = await ReportCRUD.get_task(self.db, task_id)
            if task:
                task.final_report_md = new_content
                task.pdf_path = None
                task.docx_path = None
                await self.db.commit()

        await event_bus.publish(
            task_id,
            "artifact.updated",
            {
                "task_id": task_id,
                "artifact_id": artifact_id,
                "step_id": artifact.step_id,
                "logical_name": artifact.logical_name,
                "version": new_version.version,
                "source_type": "chat_edit",
            },
        )

        return {
            "action": "edit_artifact",
            "artifact_id": artifact_id,
            "new_version": new_version.version,
            "status": "completed",
        }

    async def _edit_final_report(
        self,
        task_id: int,
        message: str,
        user_id: int = 0,
        message_id: Optional[int] = None,
    ) -> dict:
        task = await ReportCRUD.get_task(self.db, task_id)
        if not task:
            return {"error": "Task not found", "action": "none"}

        current_content = task.final_report_md or ""

        from services.llm_client import DeepSeekClient
        from services.model_router import ModelRouter

        client = DeepSeekClient()
        model = ModelRouter.select("write")

        messages = [
            {
                "role": "system",
                "content": "你是一个文档编辑助手。请根据用户的修改指令，修改以下报告内容。直接输出修改后的完整报告，不要解释修改过程。保持 Markdown 格式。",
            },
            {"role": "user", "content": f"修改指令：{message}\n\n当前报告内容：\n{current_content}"},
        ]

        async def _on_delta(delta: str):
            await event_bus.publish(
                task_id,
                "artifact.delta",
                {"step_id": "export_files", "delta": delta},
            )

        if message_id:
            await event_bus.publish(
                task_id,
                "chat.delta",
                {"message_id": message_id, "delta": "正在按指令改写最终报告...\n"},
            )

        response = await client.chat_stream(messages=messages, model=model, on_delta=_on_delta)
        new_content = response.get("content", current_content)

        final_artifact = None
        artifacts = await ArtifactCRUD.get_report_artifacts(self.db, task_id)
        for art in artifacts:
            if art.logical_name == "最终报告":
                final_artifact = art
                break

        if final_artifact:
            ver = await ArtifactCRUD.create_version(
                db=self.db,
                artifact_id=final_artifact.id,
                content=new_content,
                source_type="chat_edit",
                change_reason=message,
                created_by=f"user_{user_id}",
            )
            art_id = final_artifact.id
            ver_num = ver.version
        else:
            art = await ArtifactCRUD.create_artifact(
                db=self.db,
                report_id=task_id,
                step_id="export_files",
                skill_id="export.report_files",
                logical_name="最终报告",
                filename="最终报告.md",
                artifact_type="markdown",
                content=new_content,
                source_type="chat_edit",
                change_reason=message,
                created_by=f"user_{user_id}",
            )
            art_id = art.id
            ver_num = 1

        task.final_report_md = new_content
        task.pdf_path = None
        task.docx_path = None
        await self.db.commit()

        await event_bus.publish(
            task_id,
            "artifact.updated",
            {
                "task_id": task_id,
                "artifact_id": art_id,
                "step_id": "export_files",
                "logical_name": "最终报告",
                "version": ver_num,
                "source_type": "chat_edit",
            },
        )

        return {
            "action": "edit_final_report",
            "message": message,
            "status": "completed",
        }

    async def _rebuild_context(self, task, plan: PipelinePlan) -> PipelineContext:
        artifacts_dict = {
            "requirement": task.requirement,
            "title": task.title,
            "mode": task.mode,
            "template_file_id": getattr(task, "template_file_id", None),
        }

        attachments_data = []
        if hasattr(task, "attachments") and task.attachments:
            for att in task.attachments:
                attachments_data.append({
                    "id": att.id,
                    "filename": att.filename,
                    "content": att.parsed_content or "",
                    "file_path": att.file_path,
                    "file_type": att.file_type,
                })
        artifacts_dict["attachments"] = attachments_data

        db_artifacts = await ArtifactCRUD.get_report_artifacts(self.db, task.id)
        for art in db_artifacts:
            if art.current_version and art.current_version.content:
                step = next((s for s in plan.steps if s.id == art.step_id), None)
                if step:
                    artifacts_dict[step.output_key] = art.current_version.content

        try:
            db_sources = await SourceCRUD.get_sources_by_report(self.db, task.id)
            if db_sources:
                artifacts_dict["sources"] = [
                    {
                        "citation_index": s.citation_index,
                        "title": s.title,
                        "url": s.url,
                        "link": s.url,
                        "domain": s.domain,
                        "snippet": s.snippet,
                        "fetched_excerpt": s.fetched_excerpt,
                    }
                    for s in db_sources
                ]
        except Exception:
            pass

        return PipelineContext(
            task_id=task.id,
            requirement=task.requirement,
            artifacts=artifacts_dict,
        )

    @staticmethod
    def _summarize_result(result: dict) -> str:
        if result.get("error"):
            return f"处理失败：{result['error']}"
        action = result.get("action")
        if action == "rerun":
            steps = ", ".join(result.get("affected_steps") or [result.get("step_id", "")])
            return (
                f"已完成重跑（涉及步骤：{steps}）。"
                if result.get("status") == "completed"
                else f"重跑未完成（状态：{result.get('status')}）。"
            )
        if action == "edit_artifact":
            return f"已更新产物内容，生成新版本 v{result.get('new_version', '?')}。"
        if action == "edit_final_report":
            return "已按您的指令改写最终报告（PDF/DOCX 可按需重新导出）。"
        if action == "inline_edit":
            return f"已完成局部划词改写并保存为 v{result.get('new_version', '?')}。"
        return result.get("message") or "指令已处理。"

    def _infer_mentioned_step(self, message: str) -> Optional[str]:
        aliases = {
            "requirement_intake": ["需求理解", "需求解析", "需求"],
            "outline_plan": ["生成大纲", "报告大纲", "大纲"],
            "research_collect": ["资料收集", "调研", "搜索", "资料"],
            "data_analyze": ["数据分析", "数据", "图表"],
            "draft_report": ["撰写初稿", "初稿", "撰写"],
            "de_ai_polish": ["去 AI 化润色", "去AI化润色", "去AI", "润色"],
            "quality_check": ["质量检查", "质量", "评审", "检查"],
            "export_files": ["导出文件", "导出", "PDF", "DOCX"],
        }
        msg_lower = message.lower()
        for step_id, names in aliases.items():
            if f"@{step_id}".lower() in msg_lower:
                return step_id
            for name in names:
                if f"@{name}".lower() in msg_lower:
                    return step_id
        return None

    def _infer_target_step(self, message: str) -> Optional[str]:
        msg_lower = message.lower()
        keywords = {
            "research_collect": ["资料", "搜索", "调研", "收集", "补充", "research"],
            "outline_plan": ["大纲", "结构", "目录", "outline"],
            "draft_report": ["初稿", "撰写", "重写", "draft"],
            "de_ai_polish": ["润色", "去AI", "风格", "polish"],
            "quality_check": ["检查", "评审", "质量", "review", "quality"],
            "export_files": ["导出", "PDF", "DOCX", "export"],
            "data_analyze": ["数据", "分析", "图表", "data", "analyze"],
        }
        for step_id, kws in keywords.items():
            for kw in kws:
                if kw in message or kw.lower() in msg_lower:
                    return step_id
        return None
