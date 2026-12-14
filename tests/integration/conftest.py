from __future__ import annotations

import asyncio
import socket
from collections.abc import AsyncIterator

import pytest_asyncio
import uvicorn
from fastapi.responses import HTMLResponse

from article_crawler.test_site import create_test_site


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest_asyncio.fixture
async def test_site_url() -> AsyncIterator[str]:
    port = _free_port()
    app = create_test_site(username="test-user", password="test-password")

    @app.get("/front", response_class=HTMLResponse)
    async def front() -> str:
        menus = "".join(f'<a href="/menu/{i}">Menu</a>' for i in range(100))
        stories = "".join(f'<a href="/article/{i}">Story {i}</a>' for i in range(25))
        return f"<nav>{menus}</nav><main>{stories}</main>"

    @app.get("/article/{number}", response_class=HTMLResponse)
    async def story(number: int) -> str:
        return f"<article><h1>Headline {number}</h1><p>Story {number}.</p></article>"

    @app.get("/test-site/dynamic-news", response_class=HTMLResponse)
    async def news_listing() -> str:
        return (
            "<main><h1>Latest news</h1>"
            "<p>The section lists the latest local stories and updates from our newsroom.</p>"
            '<a href="/test-site/dynamic-news/story">Read the story</a></main>'
        )

    @app.get("/test-site/dynamic-news/story", response_class=HTMLResponse)
    async def news_story(render_body: bool = True, semantic: bool = False) -> str:
        html = """
        <html><head>
        <meta property="og:type" content="article">
        <meta property="og:title" content="Local news story">
        <link rel="canonical" href="https://[">
        </head><body><main>
        <h1>Local news story</h1>
        <p>Navigation and related headlines are already available in the initial response.</p>
        <article><p></p></article>
        </main>
        <script>
        setTimeout(() => {
            document.querySelector("article p").textContent =
                "The full story becomes visible after rendering.";
        }, 350);
        </script></body></html>
        """
        if semantic:
            html = (
                html.replace("<article>", '<div itemprop="articleBody">')
                .replace("</article>", "</div>")
                .replace("article p", "[itemprop=articleBody] p")
            )
        return html if render_body else html.split("<script>", 1)[0] + "</body></html>"

    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="error",
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    for _ in range(100):
        if server.started:
            break
        await asyncio.sleep(0.02)
    if not server.started:
        task.cancel()
        raise RuntimeError("test site failed to start")
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task
