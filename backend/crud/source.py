from typing import List
from urllib.parse import urlparse

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.report import ReportSource


class SourceCRUD:
    """结构化引用来源 CRUD"""

    @staticmethod
    async def replace_report_sources(
        db: AsyncSession,
        report_id: int,
        sources: List[dict],
        step_id: str = "research_collect",
    ) -> List[ReportSource]:
        await db.execute(
            delete(ReportSource).where(
                ReportSource.report_id == report_id,
                ReportSource.step_id == step_id,
            )
        )
        created: List[ReportSource] = []
        for idx, src in enumerate(sources, 1):
            url = str(src.get("url") or src.get("link") or "")
            domain = str(src.get("domain") or "")
            if not domain and url:
                try:
                    domain = urlparse(url).netloc
                except Exception:
                    domain = ""
            item = ReportSource(
                report_id=report_id,
                citation_index=int(src.get("citation_index") or idx),
                title=str(src.get("title") or url or f"来源 {idx}")[:500],
                url=url,
                domain=domain[:255],
                snippet=src.get("snippet"),
                fetched_excerpt=src.get("fetched_excerpt"),
                step_id=step_id,
            )
            db.add(item)
            created.append(item)
        await db.commit()
        return created

    @staticmethod
    async def get_sources_by_report(
        db: AsyncSession, report_id: int
    ) -> List[ReportSource]:
        result = await db.execute(
            select(ReportSource)
            .where(ReportSource.report_id == report_id)
            .order_by(ReportSource.citation_index.asc(), ReportSource.id.asc())
        )
        return list(result.scalars().all())
