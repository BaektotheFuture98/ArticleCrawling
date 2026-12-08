from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from crawling_mcp.adapters.outbound.extraction.articles import ArticleExtractorRegistry
from crawling_mcp.adapters.outbound.persistence.iceberg import IcebergArticleRepository
from crawling_mcp.adapters.outbound.persistence.postgres import PostgresMonitoringStore
from crawling_mcp.application.article_collection_service import ArticleCollectionService
from crawling_mcp.bootstrap.composition import build_container
from crawling_mcp.bootstrap.config import IcebergSettings, Settings
from crawling_mcp.domain.articles import ArticleCandidate
from crawling_mcp.domain.models import CrawlExecution, CrawlRequest, CrawlResult, PageSnapshot
from crawling_mcp.domain.monitoring import CrawlTargetCreate

_DSN = "postgresql+asyncpg://crawler:crawler@127.0.0.1:54329/crawling"


def require_storage_test() -> None:
    if os.getenv("ARTICLE_CRAWLING_RUN_STORAGE_INTEGRATION") != "1":
        pytest.skip("set ARTICLE_CRAWLING_RUN_STORAGE_INTEGRATION=1")


async def clean(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.execute(sa.text("TRUNCATE crawl_target"))


class Extractor:
    name = "integration"

    def __init__(self, candidate: ArticleCandidate) -> None:
        self.candidate = candidate

    async def extract_articles(self, snapshot: PageSnapshot) -> list[ArticleCandidate]:
        del snapshot
        return [self.candidate]


class Runner:
    async def crawl_site(
        self, request: CrawlRequest, *, execution: CrawlExecution | None = None
    ) -> CrawlResult:
        assert execution is not None and execution.page_handler is not None
        await execution.page_handler(PageSnapshot(url=request.start_url, html="<html></html>"), [])
        return CrawlResult(
            job_id=execution.job_id,
            start_url=request.start_url,
            visited_pages=1,
            succeeded_pages=1,
        )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_collection_is_idempotent_and_does_not_apply_article_edits(
    iceberg_articles: IcebergArticleRepository,
) -> None:
    require_storage_test()
    engine = create_async_engine(_DSN)
    store = PostgresMonitoringStore(engine, iceberg_articles)
    now = datetime(2026, 8, 17, 3, 0, tzinfo=UTC)
    try:
        await clean(engine)
        async with store() as uow:
            target = await uow.targets.create(
                CrawlTargetCreate(
                    url="https://example.com/feed",
                    interval_seconds=60,
                    discovery_lag_seconds=0,
                    discovery_overlap_seconds=300,
                )
            )
            target = await uow.targets.save(
                target.model_copy(
                    update={
                        "discovery_watermark_at": now - timedelta(minutes=10),
                        "updated_at": now - timedelta(minutes=10),
                    }
                )
            )
            await uow.commit()
        original = ArticleCandidate(
            url="https://example.com/article?utm_source=test",
            title="기사 제목",
            content="원문",
            published_at=now - timedelta(minutes=1),
        )
        first_service = ArticleCollectionService(
            crawler=Runner(),
            article_extractors=ArticleExtractorRegistry(default=Extractor(original)),
            uow_factory=store,
            clock=lambda: now,
        )
        first = await first_service.run_target(target.id, force=True)
        second_service = ArticleCollectionService(
            crawler=Runner(),
            article_extractors=ArticleExtractorRegistry(
                default=Extractor(original.model_copy(update={"content": "수정본"}))
            ),
            uow_factory=store,
            clock=lambda: now + timedelta(minutes=1),
        )
        second = await second_service.run_target(target.id, force=True)

        assert first is not None and first.inserted_articles == 1
        assert second is not None and second.duplicate_articles == 1
        async with store() as uow:
            stored_target = await uow.targets.get(target.id)
            article_id = uuid5(NAMESPACE_URL, "https://example.com/article")
            article = await uow.articles.get_by_id(article_id)
        assert stored_target is not None
        assert stored_target.discovery_watermark_at == now + timedelta(minutes=1)
        assert article is not None and article.id.version == 5
        assert article.url == "https://example.com/article"
        assert article.content == "원문"
    finally:
        await store.close()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_target_queries_use_the_configured_table(
    monkeypatch: pytest.MonkeyPatch, iceberg_settings: IcebergSettings, tmp_path: Path
) -> None:
    require_storage_test()
    monkeypatch.setenv("ARTICLE_CRAWLING_POSTGRES_DSN", _DSN)
    monkeypatch.delenv("ARTICLE_CRAWLING_POSTGRES_TABLE", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("ARTICLE_CRAWLING_POSTGRES_TABLE=monitoring_test.news_targets\n")
    settings = Settings(_env_file=env_file, repository="postgres")
    application = build_container(settings, iceberg_settings=iceberg_settings)
    engine = create_async_engine(_DSN)
    try:
        async with engine.begin() as connection:
            await connection.execute(sa.text("CREATE SCHEMA monitoring_test"))
            await connection.execute(
                sa.text(
                    "CREATE TABLE monitoring_test.news_targets (LIKE crawl_target INCLUDING ALL)"
                )
            )
        try:
            queries = application.collection_query_service
            url = "https://example.com/custom-feed"
            targets = await queries.register_targets(
                [CrawlTargetCreate(url=url, interval_seconds=60)]
            )
            assert await queries.get_crawl_status(target_id=targets[0].id) == targets
            async with application.monitoring_store() as uow:
                claimed = await uow.targets.claim_due(
                    now=datetime.now(UTC), limit=1, lease_owner="test-worker", lease_seconds=60
                )
                await uow.commit()
            assert [target.id for target in claimed] == [targets[0].id]
            async with engine.connect() as connection:
                assert (
                    await connection.scalar(
                        sa.text("SELECT count(*) FROM crawl_target WHERE url = :url"), {"url": url}
                    )
                    == 0
                )
        finally:
            async with engine.begin() as connection:
                await connection.execute(sa.text("DROP TABLE monitoring_test.news_targets"))
                await connection.execute(sa.text("DROP SCHEMA monitoring_test"))
    finally:
        await application.close()
        await engine.dispose()
