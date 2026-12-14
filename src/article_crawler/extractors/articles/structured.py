from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from article_crawler.extractors.articles.body import clean, select_body
from article_crawler.models.articles import ArticleCandidate
from article_crawler.models.enums import PageType
from article_crawler.models.errors import InvalidUrlError
from article_crawler.models.models import PageSnapshot
from article_crawler.models.policies import normalize_url

_ARTICLE_TYPES = {"Article", "NewsArticle", "ReportageNewsArticle", "AnalysisNewsArticle"}


def _text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = " ".join(value.split())
    return normalized or None


def _named(value: object) -> str | None:
    if isinstance(value, str):
        return _text(value)
    if isinstance(value, dict):
        return _text(value.get("name"))
    if isinstance(value, list):
        names = [name for item in value if (name := _named(item))]
        return ", ".join(names) or None
    return None


def _canonical_url(soup: BeautifulSoup, final_url: str) -> str:
    for link in soup.select('link[rel~="canonical" i][href]'):
        href = link.get("href")
        if not isinstance(href, str) or not href.strip():
            continue
        href = href.strip()
        if any(char.isspace() for char in href) or "\\" in href:
            continue
        try:
            parts = urlsplit(href)
            if (parts.scheme or href.startswith("//")) and not parts.hostname:
                continue
            return normalize_url(urljoin(final_url, href))
        except (InvalidUrlError, ValueError):
            continue
    return normalize_url(final_url)


def _names(value: object) -> list[str]:
    values = value if isinstance(value, list) else [value]
    return [name for item in values if (name := _named(item))]


def _published(value: object) -> datetime | None:
    text = _text(value)
    if text is None:
        return None
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
        return parsed.astimezone(UTC) if parsed.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def _json_objects(value: object) -> list[dict[str, Any]]:
    if isinstance(value, list):
        objects: list[dict[str, Any]] = []
        for item in value:
            objects.extend(_json_objects(item))
        return objects
    if not isinstance(value, dict):
        return []
    objects = [value]
    graph = value.get("@graph")
    if graph is not None:
        objects.extend(_json_objects(graph))
    return objects


def _is_article(value: dict[str, Any]) -> bool:
    article_type = value.get("@type")
    if isinstance(article_type, str):
        return article_type in _ARTICLE_TYPES
    if isinstance(article_type, list):
        return any(isinstance(item, str) and item in _ARTICLE_TYPES for item in article_type)
    return False


class StructuredArticleExtractor:
    """Extract articles from schema.org, OpenGraph, then semantic HTML."""

    @property
    def name(self) -> str:
        return "structured-article"

    @staticmethod
    def _meta(
        soup: BeautifulSoup, *, property_name: str | None = None, name: str | None = None
    ) -> str | None:
        attrs = {"property": property_name} if property_name else {"name": name}
        tag = soup.find("meta", attrs=attrs)
        return _text(tag.get("content")) if isinstance(tag, Tag) else None

    @staticmethod
    def _json_article(soup: BeautifulSoup) -> dict[str, Any]:
        for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
            try:
                payload = json.loads(script.get_text())
            except (TypeError, json.JSONDecodeError):
                continue
            for value in _json_objects(payload):
                if _is_article(value):
                    return value
        return {}

    def _title(self, soup: BeautifulSoup, structured: dict[str, Any]) -> str | None:
        heading = soup.select_one("article h1, main h1") or soup.find("h1")
        return (
            _text(structured.get("headline"))
            or self._meta(soup, property_name="og:title")
            or (_text(heading.get_text(" ", strip=True)) if isinstance(heading, Tag) else None)
        )

    def _read_body(
        self,
        soup: BeautifulSoup,
        snapshot: PageSnapshot,
        structured: dict[str, Any],
        title: str | None,
    ) -> str | None:
        marked = bool(structured or self._meta(soup, property_name="og:type") == "article")
        return select_body(soup, snapshot.url, title, _text(structured.get("articleBody")), marked)

    def needs_rendered_body(self, snapshot: PageSnapshot) -> bool:
        if snapshot.status_code == 304:
            return False
        soup = BeautifulSoup(snapshot.html, "lxml")
        structured = self._json_article(soup)
        if (
            not structured
            and self._meta(soup, property_name="og:type") != "article"
            and not soup.select_one('[itemprop="articleBody"]')
        ):
            return False
        title = self._title(soup, structured)
        return not self._read_body(soup, snapshot, structured, title)

    async def extract_articles(self, snapshot: PageSnapshot) -> list[ArticleCandidate]:
        soup = BeautifulSoup(snapshot.html, "lxml")
        structured = self._json_article(soup)
        if (
            snapshot.page_type in {PageType.LIST, PageType.START}
            and not soup.select_one('[itemprop="articleBody"]')
            and self._meta(soup, property_name="og:type") != "article"
        ):
            return []
        article = soup.select_one("article")
        title = self._title(soup, structured)
        if not title:
            return []
        content = self._read_body(soup, snapshot, structured, title)
        if not content:
            return []

        reporters = _names(structured.get("author"))
        if not reporters:
            reporters = [
                name
                for tag in soup.select('meta[name="author" i], meta[property="article:author" i]')
                if (name := _text(tag.get("content")))
                and not name.startswith(("http://", "https://"))
            ]
        if not reporters and article:
            reporters = [
                name
                for tag in article.select('[rel~="author"]')
                if (name := _text(tag.get_text(" ", strip=True)))
            ]
        reporters = [
            name
            for text in reporters
            for part in re.split(r"\s*(?:;|、|,\s*(?=[가-힣]))\s*", text)
            if (name := clean(re.sub(r"https?://\S+|[\w.+-]+@[\w.-]+", "", part)).strip(" ()<>"))
        ]
        sections = _names(structured.get("articleSection"))
        category = (
            self._meta(soup, property_name="article:section")
            or (sections[0] if sections else None)
            or self._meta(soup, name="category")
        )
        subcategory = (
            self._meta(soup, property_name="article:section1")
            or self._meta(soup, property_name="article:subsection")
            or self._meta(soup, name="subcategory")
        )
        if not category:
            trail = [
                clean(node.get_text(" ", strip=True))
                for node in soup.select('[itemtype$="/BreadcrumbList"] [itemprop="name"]')
            ]
            trail = [v for v in trail if v and v.lower() not in {"홈", "home", title.lower()}]
            if trail:
                category = trail[0]
                if not subcategory and len(trail) > 1:
                    subcategory = trail[1]
        if not subcategory and len(sections) > 1 and sections[0] == category:
            subcategory = sections[1]
        publisher = _named(structured.get("publisher")) or self._meta(
            soup, property_name="og:site_name"
        )
        published_at = _published(structured.get("datePublished")) or _published(
            self._meta(soup, property_name="article:published_time")
        )
        if published_at is None and isinstance(article, Tag):
            time_tag = article.select_one(
                'time[itemprop="datePublished"][datetime]'
            ) or article.select_one('time[datetime]:not([itemprop="dateModified"]):not(.updated)')
            if isinstance(time_tag, Tag):
                published_at = _published(time_tag.get("datetime"))

        return [
            ArticleCandidate(
                canonical_url=_canonical_url(soup, snapshot.url),
                ar_title=clean(title),
                ar_content=content,
                reporter=reporters or None,
                publisher=publisher,
                published_at=published_at,
                category=clean(category) if category else None,
                subcategory=clean(subcategory) if subcategory and subcategory != category else None,
            )
        ]
