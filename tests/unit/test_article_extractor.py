from datetime import UTC, datetime

import pytest

from article_crawler.extractors.articles.structured import StructuredArticleExtractor
from article_crawler.models.models import PageSnapshot


@pytest.mark.asyncio
async def test_structured_article_extraction_prefers_json_ld_and_canonical_url() -> None:
    html = """
    <html><head>
      <link rel="canonical" href="/news/42?utm_source=test">
      <meta property="og:site_name" content="Fallback Publisher">
      <script type="application/ld+json">
      {"@context":"https://schema.org","@type":"NewsArticle",
       "headline":"기사 제목","articleBody":"기사 본문입니다.",
       "author":{"@type":"Person","name":"홍길동 기자"},
       "publisher":{"@type":"Organization","name":"동아일보"},
       "datePublished":"2026-08-10T09:30:00+09:00"}
      </script>
    </head><body><article><h1>대체 제목</h1><p>대체 본문</p></article></body></html>
    """

    result = await StructuredArticleExtractor().extract_articles(
        PageSnapshot(url="https://example.com/original", html=html)
    )

    assert len(result) == 1
    assert result[0].canonical_url == "https://example.com/news/42"
    assert result[0].ar_title == "기사 제목"
    assert result[0].ar_content == "기사 본문입니다."
    assert result[0].reporter == ["홍길동 기자"]
    assert result[0].publisher == "동아일보"
    assert result[0].published_at is not None
    assert result[0].published_at.astimezone(UTC) == datetime(2026, 8, 10, 0, 30, tzinfo=UTC)


@pytest.mark.asyncio
async def test_semantic_article_fallback_and_non_article_rejection() -> None:
    extractor = StructuredArticleExtractor()
    article = await extractor.extract_articles(
        PageSnapshot(
            url="https://example.com/a",
            html="<article><h1>제목</h1><p>첫 문단</p><p>둘째 문단</p></article>",
        )
    )
    listing = await extractor.extract_articles(
        PageSnapshot(url="https://example.com/list", html="<main><a href='/a'>목록</a></main>")
    )

    assert article[0].ar_content == "첫 문단\n둘째 문단"
    assert listing == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "href",
    [
        "",
        "javascript:void(0)",
        "https://",
        "http://[",
        "https://bad host/a",
        "https://user@example.com/",
    ],
)
async def test_invalid_canonical_uses_final_url_and_preserves_identifiers(href: str) -> None:
    snapshot = PageSnapshot(
        url="https://EXAMPLE.com:443/story?part=z&idxno=42&part=a&utm_medium=feed#top",
        html=f"""
        <link rel="canonical" href="{href}">
        <meta property="og:url" content="https://example.com/other">
        <meta name="author" content=" ">
        <meta property="article:section" content=" ">
        <article><h1>제목</h1><time datetime="2026-01-01T03:00"></time><p>본문</p></article>
        """,
    )
    (article,) = await StructuredArticleExtractor().extract_articles(snapshot)
    assert article.canonical_url == "https://example.com/story?idxno=42&part=z&part=a"
    assert article.collected_at.tzinfo is UTC
    assert article.published_at is article.reporter is article.publisher is None
    assert article.category is article.subcategory is None


@pytest.mark.asyncio
async def test_canonical_precedence_multiple_authors_and_sections() -> None:
    snapshot = PageSnapshot(
        url="https://example.com/list/story",
        html="""
    <link rel="Canonical" href="../read?id=123&amp;page=2">
    <meta property="article:section" content="경제">
    <meta property="article:section1" content="산업">
    <script type="application/ld+json">
    {"@type":"NewsArticle","url":"https://example.com/alternate",
     "headline":"제목","articleBody":"본문","author":[{"name":"김가"}, "이을", "김가", ""],
     "dateModified":"2026-12-05T23:00:00Z","datePublished":"2026-12-05T02:00:00+09:00"}
    </script>""",
    )
    (article,) = await StructuredArticleExtractor().extract_articles(snapshot)
    assert article.canonical_url == "https://example.com/read?id=123&page=2"
    assert article.reporter == ["김가", "이을"]
    assert (article.category, article.subcategory) == ("경제", "산업")
    assert article.published_at is not None and article.published_at.tzinfo is UTC
    assert article.published_at == datetime(2026, 12, 4, 17, tzinfo=UTC)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "container", ['itemprop="articleBody"', 'class="article-body"', 'id="article-view-content-div"']
)
async def test_body_precedence_and_short_bulletin(container: str) -> None:
    extractor = StructuredArticleExtractor()
    snapshot = PageSnapshot(
        url="https://example.com/story/2",
        html=f"""
    <meta property="og:type" content="article">
    <meta property="og:title" content="&amp;quot;속보&amp;quot;">
    <meta name="author" content="김가 (one@example.com), 이을">
    <article><p>로그인</p></article>
    <div {container}><p>경기 종료.</p><aside><p>관련 뉴스</p></aside>
    <div class="ad"><p>광고</p></div><button>공유</button></div>""",
    )
    assert not extractor.needs_rendered_body(snapshot)
    (item,) = await extractor.extract_articles(snapshot)
    assert item.ar_content == "경기 종료."
    assert item.ar_title == '"속보"'
    assert item.reporter == ["김가", "이을"]
    snapshot.html = snapshot.html.replace("경기 종료.", "")
    assert extractor.needs_rendered_body(snapshot)
    assert await extractor.extract_articles(snapshot) == []


@pytest.mark.asyncio
async def test_never_take_article_card_as_body_on_list() -> None:
    from article_crawler.models.enums import PageType

    snapshot = PageSnapshot(
        url="https://example.com/list",
        page_type=PageType.LIST,
        html="<article><h1>목록</h1><p>첫 기사 미리보기</p></article>",
    )
    assert await StructuredArticleExtractor().extract_articles(snapshot) == []


@pytest.mark.asyncio
async def test_same_text_does_not_merge_distinct_articles() -> None:
    data = "<article><h1>속보</h1><p>경기가 시작됐습니다.</p></article>"
    for i in (1, 2):
        url = f"https://example.com/read?id={i}"
        (item,) = await StructuredArticleExtractor().extract_articles(
            PageSnapshot(url=url, html=data)
        )
        assert item.canonical_url == url


@pytest.mark.asyncio
async def test_category_trail_and_link_dense_menu() -> None:
    page = PageSnapshot(
        url="https://example.org/article/12",
        html="""
    <ol itemtype="https://schema.org/BreadcrumbList">
      <li itemprop="name">홈</li><li itemprop="name">지역</li>
      <li itemprop="name">서울</li><li itemprop="name">소식</li>
    </ol>
    <meta property="og:type" content="article">
    <meta property="og:title" content="소식">
    <article><a href="/menu">전체 카테고리와 인기 기사 목록 전체보기</a></article>
    <article><p>서울 소식입니다.</p></article>
    """,
    )
    (item,) = await StructuredArticleExtractor().extract_articles(page)
    assert item.ar_content == "서울 소식입니다."
    assert (item.category, item.subcategory) == ("지역", "서울")


@pytest.mark.asyncio
async def test_rejected_primary_body_does_not_hide_secondary_body() -> None:
    page = PageSnapshot(
        url="https://example.org/story/123",
        html="""
    <meta property="og:type" content="article"><h1>제목</h1>
    <div itemprop="articleBody">로그인</div>
    <div class="article-body"><p>본문입니다.</p><p>Copyright Example</p></div>
    """,
    )
    extractor = StructuredArticleExtractor()
    assert not extractor.needs_rendered_body(page)
    (item,) = await extractor.extract_articles(page)
    assert item.ar_content == "본문입니다."
