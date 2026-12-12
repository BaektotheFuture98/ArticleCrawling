from __future__ import annotations

from article_crawler.crawler.router import NavigationRegistry, PageRouter
from article_crawler.models.enums import PageType
from article_crawler.models.models import PageSnapshot


def test_router_classifies_start_list_and_detail_pages() -> None:
    router = PageRouter()

    assert router.classify(PageSnapshot(url="https://example.com", html="")) is PageType.START
    assert (
        router.classify(PageSnapshot(url="https://example.com/products", html="<ul></ul>"))
        is PageType.LIST
    )
    assert (
        router.classify(PageSnapshot(url="https://example.com/product/1", html=""))
        is PageType.DETAIL
    )


def test_router_preserves_explicit_non_default_label() -> None:
    router = PageRouter()
    snapshot = PageSnapshot(url="https://example.com/anything", html="", page_type=PageType.LIST)

    assert router.classify(snapshot) is PageType.LIST


class CustomNavigation:
    def classify(self, snapshot: PageSnapshot) -> PageType:
        return PageType.LIST

    def links(self, snapshot: PageSnapshot) -> list[str]:
        return [link for link in snapshot.links if "/allowed/" in link]


def test_router_delegates_classification_and_links_to_domain_adapter() -> None:
    registry = NavigationRegistry()
    registry.register("example.com", CustomNavigation())
    router = PageRouter(registry=registry)
    snapshot = PageSnapshot(
        url="https://example.com/custom",
        html="",
        links=["https://example.com/allowed/1", "https://example.com/blocked/2"],
    )

    assert router.classify(snapshot, domain="example.com") is PageType.LIST
    assert router.links(snapshot, domain="example.com") == ["https://example.com/allowed/1"]
