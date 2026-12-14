"""Article body selection shared by rendering checks and extraction."""

import re
from copy import copy
from html import unescape
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

_BODY = (
    "#articleBody, "
    "#articleBodyContents, #news_body_id, #article_body, .article-body, "
    ".article_body, .news_body, .article_view, .view_cont"
)
_SITE_BODY = {
    "news.ikbc.co.kr": "#body_wrap .content",
    "www.hankookilbo.com": "#main-content",
    "www.newsway.co.kr": "#view-text",
    "www.donga.com": ".news_view",
    "www.yna.co.kr": ".story-news",
    "www.ohmynews.com": ".at_contents",
    "www.newstomato.com": ".rns_text",
}
_NOISE = (
    "script,style,noscript,iframe,nav,aside,footer,header,form,button,h1,"
    '[hidden], [aria-hidden="true"], .ad,.ads,.advertisement,.banner,'
    ".view-tag,.view-reporter,.view-related,.hidden-content,.view-bottom,"
    ".related,.related-news,.related-articles,.recommend,.share,.sns,"
    ".reporter-profile,.reporter-info,.byline,.copyright,.comments,.tag-group"
)
_UI = re.compile(
    r"^(?:www\.|로그인|회원가입|기자명|기사검색|전체메뉴|공유하기|많이 본 기사|"
    r"저작권자|Copyright|무단전재|SNS 기사보내기)",
    re.I,
)


def clean(value: str) -> str:
    return " ".join(unescape(value).split())


def select_body(
    soup: BeautifulSoup, url: str, title: str | None, structured: str | None, marked: bool
) -> str | None:
    host = urlsplit(url).hostname or ""
    selector = _SITE_BODY.get(host)
    candidates: list[tuple[int, str]] = []

    def consider(text: str, priority: int, paragraphs: int = 0) -> None:
        text = text.strip()
        if (
            not text
            or text == title
            or _UI.match(text)
            or re.fullmatch(r".{1,25} 기자( 구독)?", text)
        ):
            return
        if text in {"메뉴", "기사제보", "구독", "검색", "기사 공유", "공유", "댓글"}:
            return
        candidates.append((priority + min(len(text), 3000) + min(paragraphs, 20) * 35, text))

    if structured:
        consider(clean(structured), 450)
    # Prefer the article itself over layout wrappers containing unrelated widgets.
    primary = soup.select('[itemprop="articleBody"], #article-view-content-div, #article-body')
    groups = [(primary, 350)]
    if selector and marked:
        groups.insert(0, (soup.select(selector), 400))
    # Try secondary containers only after a rejected or missing primary body.
    groups.append((soup.select(_BODY), 200))
    groups.append((soup.find_all("article"), 0))
    seen: set[int] = set()
    for nodes, priority in groups:
        if priority <= 200 and candidates:
            break
        for original in nodes:
            if id(original) in seen or original.find_parent(["nav", "aside", "footer", "a"]):
                continue
            seen.add(id(original))
            if not priority and (not marked or primary) and not original.find("h1"):
                continue
            node = copy(original)
            for unwanted in node.select(_NOISE):
                unwanted.decompose()
            for paragraph in node.find_all("p"):
                if _UI.match(clean(paragraph.get_text(" ", strip=True))):
                    paragraph.decompose()
            full = clean(node.get_text(" ", strip=True))
            if (
                not full
                or sum(len(a.get_text(strip=True)) for a in node.find_all("a")) > len(full) * 0.45
            ):
                continue
            lines = [clean(p.get_text(" ", strip=True)) for p in node.find_all("p")]
            lines = [v for v in lines if v and v != title]
            if not priority and not lines and not marked:
                continue
            value = (
                "\n".join(lines)
                if lines and (not priority or sum(map(len, lines)) >= len(full) * 0.5)
                else full
            )
            if title and value.startswith(title):
                value = value[len(title) :].strip()
            consider(value, priority, len(lines))
    return max(candidates, key=lambda pair: pair[0])[1] if candidates else None
