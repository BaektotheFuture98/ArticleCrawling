from __future__ import annotations

import json
import sys
from argparse import Namespace
from pathlib import Path

import pytest

from article_crawler import cli, main
from article_crawler.composition import build_container
from article_crawler.config import Settings
from article_crawler.models.articles import ArticleCandidate
from article_crawler.models.errors import InvalidUrlError
from article_crawler.models.monitoring import CollectionBatchResult, CollectionFailure, CrawlTarget


def test_run_all_prints_batch_json_before_exiting_on_target_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def execute_batch(arguments: Namespace, settings: Settings) -> CollectionBatchResult:
        del settings
        assert arguments.command == "run-all"
        return CollectionBatchResult(
            failed=[CollectionFailure(target_id=42, error_type="TimeoutError")],
            skipped_target_ids=[43],
        )

    monkeypatch.setattr(sys, "argv", ["crawlctl", "run-all"])
    monkeypatch.setattr(main, "Settings", lambda: Settings(_env_file=None))
    monkeypatch.setattr(main, "execute", execute_batch)

    with pytest.raises(SystemExit) as error:
        main.main()

    assert error.value.code == 1
    assert json.loads(capsys.readouterr().out) == {
        "completed": [],
        "failed": [{"target_id": 42, "error_type": "TimeoutError"}],
        "skipped_target_ids": [43],
    }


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
    monkeypatch.setattr(cli, "build_collection_container", lambda _: application)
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
    monkeypatch.setattr(cli, "build_collection_container", lambda _: application)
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
    monkeypatch.setattr(cli, "build_collection_container", lambda _: application)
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
    assert status == [renamed]

    cleared = await cli.execute(
        parser.parse_args(["update", target_id, "--clear-publisher"]), settings
    )
    assert isinstance(cleared, CrawlTarget) and cleared.publisher is None


@pytest.mark.asyncio
async def test_article_lookup_by_canonical_url_serializes_new_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(_env_file=None, repository="memory")
    app = build_container(settings)
    monkeypatch.setattr(cli, "build_collection_container", lambda _: app)
    candidate = ArticleCandidate(
        canonical_url="https://example.com/read?id=17",
        ar_title="제목",
        ar_content="본문",
        publisher="예시신문",
        reporter=["김가"],
    )
    async with app.monitoring_store() as uow:
        await uow.articles.insert_or_get(candidate)
    args = cli.build_parser().parse_args(["article", "https://EXAMPLE.com/read?utm_source=x&id=17"])
    payload = json.loads(json.dumps(await cli.execute(args, settings), default=main.json_model))
    assert payload["canonical_url"] == candidate.canonical_url
    assert payload["reporter"] == ["김가"]
    assert payload["ar_title"] == "제목" and payload["ar_content"] == "본문"
    assert payload["published_at"] is payload["category"] is payload["subcategory"] is None
    assert payload["collected_at"].endswith("Z") and payload["ingested_at"].endswith("Z")
    assert not {"id", "url", "title", "content"}.intersection(payload)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "interval",
    [
        ["--since", "2026-08-10T00:00:00Z"],
        ["--until", "2026-08-10T00:00:00Z"],
        ["--since", "2026-08-10T00:00:00", "--until", "2026-08-10T01:00:00Z"],
        ["--since", "2026-08-10T01:00:00Z", "--until", "2026-08-10T00:00:00Z"],
    ],
)
async def test_replay_rejects_incomplete_or_invalid_range(
    monkeypatch: pytest.MonkeyPatch, interval: list[str]
) -> None:
    settings = Settings(_env_file=None, repository="memory")
    app = build_container(settings)
    monkeypatch.setattr(cli, "build_collection_container", lambda _: app)
    with pytest.raises(ValueError, match="ordered interval"):
        await cli.execute(cli.build_parser().parse_args(["run", "1", *interval]), settings)
