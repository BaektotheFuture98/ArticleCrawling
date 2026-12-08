from __future__ import annotations

from pathlib import Path

import pytest

from crawling_mcp.adapters.inbound import cli
from crawling_mcp.bootstrap import build_container
from crawling_mcp.bootstrap.config import Settings
from crawling_mcp.domain.errors import InvalidUrlError
from crawling_mcp.domain.monitoring import CrawlTarget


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

    first = await cli.execute(
        parser.parse_args(["import", str(source), "--interval", "120"]), settings
    )
    repeated = await cli.execute(
        parser.parse_args(["import", str(source), "--interval", "500"]), settings
    )

    assert first == repeated
    assert isinstance(first, list)
    assert [target.url for target in first] == [
        "https://example.com/economy",
        "https://example.com/world",
    ]
    assert [target.interval_seconds for target in first] == [120, 120]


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
async def test_cli_update_preserves_and_explicitly_clears_auth_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(_env_file=None, repository="memory")
    application = build_container(settings)
    monkeypatch.setattr(cli, "build_worker_container", lambda _: application)
    parser = cli.build_parser()

    target = await cli.execute(
        parser.parse_args(["add", "https://example.com/feed", "--auth-profile", "reader"]),
        settings,
    )
    assert isinstance(target, CrawlTarget)
    target_id = str(target.id)
    updated = await cli.execute(
        parser.parse_args(["update", target_id, "--interval", "90"]), settings
    )
    cleared = await cli.execute(
        parser.parse_args(["update", target_id, "--clear-auth-profile"]), settings
    )
    assert isinstance(updated, CrawlTarget) and updated.auth_profile == "reader"
    assert isinstance(cleared, CrawlTarget) and cleared.auth_profile is None

    status = await cli.execute(parser.parse_args(["status", "--target-id", target_id]), settings)
    assert status == [cleared]
