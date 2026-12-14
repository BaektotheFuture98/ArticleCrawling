from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

from article_crawler.composition import build_collection_container, build_container
from article_crawler.config import Settings
from article_crawler.models.collection import CollectionWindow
from article_crawler.models.monitoring import (
    ConfigureTargetRequest,
    CrawlTargetCreate,
)
from article_crawler.models.policies import normalize_url


def add_target_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--enabled", action=argparse.BooleanOptionalAction)


def parse_target_id(value: str) -> int:
    target_id = int(value)
    if not 1 <= target_id <= 2**63 - 1:
        raise argparse.ArgumentTypeError("target ID must be a positive BIGINT")
    return target_id


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="crawlctl", description="Manage article collection.")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser(
        "add", help="Register a section URL", argument_default=argparse.SUPPRESS
    )
    add.add_argument("url")
    load = commands.add_parser(
        "import",
        help="Register section URLs from a UTF-8 text file",
        argument_default=argparse.SUPPRESS,
    )
    load.add_argument("file", type=Path)
    update = commands.add_parser(
        "update", help="Update a collection target", argument_default=argparse.SUPPRESS
    )
    update.add_argument("target_id", type=parse_target_id)
    update.add_argument("--url")
    for command in (add, load):
        command.add_argument("--publisher", help="Name of the news publisher")
    publisher = update.add_mutually_exclusive_group()
    publisher.add_argument("--publisher", help="Name of the news publisher")
    publisher.add_argument("--clear-publisher", dest="publisher", action="store_const", const=None)
    for command in (add, load, update):
        add_target_options(command)

    targets = commands.add_parser("targets", help="List collection targets")
    targets.add_argument("--limit", default=100, type=int)
    targets.add_argument("--enabled", action=argparse.BooleanOptionalAction)
    run = commands.add_parser("run", help="Run one registered target now")
    run.add_argument("target_id", type=parse_target_id)
    run.add_argument(
        "--since", type=datetime.fromisoformat, help="Replay start (inclusive ISO 8601 with offset)"
    )
    run.add_argument(
        "--until", type=datetime.fromisoformat, help="Replay end (exclusive ISO 8601 with offset)"
    )
    commands.add_parser("run-all", help="Run all enabled targets once")
    status = commands.add_parser("status", help="Show current collection target state")
    status.add_argument("--target-id", type=parse_target_id)
    status.add_argument("--limit", type=int, default=50)
    article = commands.add_parser("article", help="Read one article, including its body")
    article.add_argument("canonical_url")
    auth = commands.add_parser("validate-session", help="Check an authentication profile")
    auth.add_argument("auth_profile")
    return parser


def file_urls(path: Path) -> list[str]:
    with path.open(encoding="utf-8-sig") as source:
        urls = [url for line in source if (url := line.strip()) and not url.startswith("#")]
    if not urls:
        raise ValueError("URL file is empty")
    return urls


async def execute(arguments: argparse.Namespace, settings: Settings) -> object:
    command = arguments.command
    options = vars(arguments).copy()
    del options["command"]
    candidates = []
    if command in {"add", "import"}:
        urls = [options.pop("url")] if command == "add" else file_urls(options.pop("file"))
        candidates = [CrawlTargetCreate(url=url, **options) for url in urls]

    application = (
        build_container(settings)
        if command == "validate-session"
        else build_collection_container(settings)
    )
    try:
        queries = application.collection_query_service
        match command:
            case "add" | "import":
                targets = await queries.register_targets(candidates)
                return targets[0] if command == "add" else targets
            case "update":
                if "url" in options:
                    options["url"] = normalize_url(options["url"], remove_tracking=False)
                return await queries.configure_target(
                    ConfigureTargetRequest.model_validate(options)
                )
            case "targets":
                return await queries.list_targets(**options)
            case "status":
                return await queries.get_crawl_status(**options)
            case "article":
                article = await queries.get_article(arguments.canonical_url)
                if article is None:
                    raise ValueError("article was not found")
                return article
            case "run":
                if arguments.since is not None or arguments.until is not None:
                    start, end = arguments.since, arguments.until
                    if not start or not end or not start.tzinfo or not end.tzinfo or start >= end:
                        raise ValueError("Expected an ordered interval with timezone offsets")
                    await application.start()
                    return await application.collection_service.replay(
                        arguments.target_id,
                        CollectionWindow(start=start.astimezone(UTC), end=end.astimezone(UTC)),
                    )
                await application.start()
                return await queries.run_target(arguments.target_id)
            case "run-all":
                await application.start()
                return await application.collection_service.run_all_targets()
            case "validate-session":
                await application.start()
                valid = await application.auth_service.validate_session(arguments.auth_profile)
                return {"valid": valid}
    finally:
        await application.close()
    raise AssertionError(f"unhandled command: {command}")
