from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from crawling_mcp.bootstrap import build_collection_container, build_container
from crawling_mcp.bootstrap.config import Settings
from crawling_mcp.bootstrap.logging import configure_logging
from crawling_mcp.domain.errors import CrawlError
from crawling_mcp.domain.monitoring import (
    CollectionBatchResult,
    ConfigureTargetRequest,
    CrawlTargetCreate,
)
from crawling_mcp.domain.policies import normalize_url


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
    commands.add_parser("run-all", help="Run all enabled targets once")
    status = commands.add_parser("status", help="Show current collection target state")
    status.add_argument("--target-id", type=parse_target_id)
    status.add_argument("--limit", type=int, default=50)
    article = commands.add_parser("article", help="Read one article, including its body")
    article.add_argument("article_id", type=UUID)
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
                article = await queries.get_article(arguments.article_id)
                if article is None:
                    raise ValueError("article was not found")
                return article
            case "run":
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


def json_model(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    raise TypeError(f"cannot serialize {type(value).__name__}")


def main() -> None:
    arguments = build_parser().parse_args()
    try:
        settings = Settings()
        configure_logging(settings.log_level)
        result = asyncio.run(execute(arguments, settings))
    except ValidationError as error:
        for issue in error.errors(include_input=False, include_context=False, include_url=False):
            field = ".".join(str(part) for part in issue["loc"])
            print(f"crawlctl: {field}: {issue['msg']}", file=sys.stderr)
        raise SystemExit(2) from None
    except (OSError, SQLAlchemyError) as error:
        print(f"crawlctl: {type(error).__name__}; check the input file or storage", file=sys.stderr)
        raise SystemExit(1) from None
    except (CrawlError, KeyError, RuntimeError, ValueError) as error:
        # Provider exceptions can carry endpoints or credentials in their messages.
        print(f"crawlctl: {type(error).__name__}; see the collection log", file=sys.stderr)
        raise SystemExit(1) from None
    print(json.dumps(result, default=json_model, ensure_ascii=False))
    if isinstance(result, CollectionBatchResult) and result.failed:
        raise SystemExit(1)
