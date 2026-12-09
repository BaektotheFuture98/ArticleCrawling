from __future__ import annotations

from pathlib import Path

import pytest

from crawling_mcp.adapters.inbound import cli
from crawling_mcp.bootstrap import build_container
from crawling_mcp.bootstrap.config import Settings
from crawling_mcp.domain.errors import InvalidUrlError
from crawling_mcp.domain.monitoring import CrawlTarget, CrawlTargetStatus


@pytest.mark.asyncio
async def test_import_registers_urls_once_without_replacing_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "sections.txt"
    source.write_text(
        "# News sections\n\nhttps://example.com/economy\n"
        "https://EXAMPLE.com/economy#latest\nhttps://example.com/world\n",
        encoding="utf-8-sig",
    )
    settings = Settings(_env_file=None, repository="memory")
    application = build_container(settings)
    monkeypatch.setattr(cli, "build_worker_container", lambda _: application)
    parser = cli.build_parser()

    first = await cli.execute(parser.parse_args(["import", str(source)]), settings)
    repeated = await cli.execute(
        parser.parse_args(["import", str(source), "--no-enabled"]), settings
    )

    assert first == repeated
    assert isinstance(first, list)
    assert [target.url for target in first] == [
        "https://example.com/economy",
        "https://example.com/world",
    ]
    assert all(target.enabled for target in first)


@pytest.mark.asyncio
async def test_invalid_import_does_not_register_other_urls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "sections.txt"
    source.write_text("https://example.com/news\nfile:///private/article\n", encoding="utf-8")
    settings = Settings(_env_file=None, repository="memory")
    application = build_container(settings)
    monkeypatch.setattr(cli, "build_worker_container", lambda _: application)
    parser = cli.build_parser()

    with pytest.raises(InvalidUrlError):
        await cli.execute(parser.parse_args(["import", str(source)]), settings)

    assert await application.collection_query_service.list_targets() == []


@pytest.mark.asyncio
async def test_cli_uses_integer_target_ids_for_update_and_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(_env_file=None, repository="memory")
    application = build_container(settings)
    monkeypatch.setattr(cli, "build_worker_container", lambda _: application)
    parser = cli.build_parser()

    target = await cli.execute(
        parser.parse_args(["add", "https://example.com/feed", "--publisher", "예시신문"]),
        settings,
    )
    assert isinstance(target, CrawlTarget)
    assert target.id == 1
    assert target.publisher == "예시신문"
    target_id = str(target.id)
    updated = await cli.execute(parser.parse_args(["update", target_id, "--no-enabled"]), settings)
    assert isinstance(updated, CrawlTarget) and not updated.enabled
    assert updated.publisher == "예시신문"

    renamed = await cli.execute(
        parser.parse_args(["update", target_id, "--publisher", "새 예시신문"]), settings
    )
    assert isinstance(renamed, CrawlTarget) and renamed.publisher == "새 예시신문"

    status = await cli.execute(parser.parse_args(["status", "--target-id", target_id]), settings)
    assert isinstance(status, list) and len(status) == 1
    assert isinstance(status[0], CrawlTargetStatus)
    assert status[0].model_dump(exclude={"next_crawl_at"}) == renamed.model_dump()
    assert status[0].next_crawl_at is None

    cleared = await cli.execute(
        parser.parse_args(["update", target_id, "--clear-publisher"]), settings
    )
    assert isinstance(cleared, CrawlTarget) and cleared.publisher is None
