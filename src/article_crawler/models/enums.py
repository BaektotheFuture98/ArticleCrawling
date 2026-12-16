from __future__ import annotations

from enum import StrEnum


class PageType(StrEnum):
    """Router labels used during traversal."""

    START = "START"
    LIST = "LIST"
    DETAIL = "DETAIL"


class ErrorCode(StrEnum):
    """Stable error codes for crawling failures."""

    INVALID_URL = "INVALID_URL"
    BLOCKED_URL = "BLOCKED_URL"
    UNSUPPORTED_SITE = "UNSUPPORTED_SITE"
    AUTHENTICATION_REQUIRED = "AUTHENTICATION_REQUIRED"
    AUTHENTICATION_FAILED = "AUTHENTICATION_FAILED"
    NAVIGATION_ERROR = "NAVIGATION_ERROR"
    CRAWL_LIMIT_EXCEEDED = "CRAWL_LIMIT_EXCEEDED"
