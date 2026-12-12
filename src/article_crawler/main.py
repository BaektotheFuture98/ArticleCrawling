from __future__ import annotations

import asyncio
import json
import sys

from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from article_crawler.cli import build_parser, execute
from article_crawler.config import Settings
from article_crawler.logging_config import configure_logging
from article_crawler.models.errors import CrawlError
from article_crawler.models.monitoring import CollectionBatchResult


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
