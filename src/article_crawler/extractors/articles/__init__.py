"""Site-aware article extraction adapters."""

from article_crawler.extractors.articles.registry import ArticleExtractorRegistry
from article_crawler.extractors.articles.structured import StructuredArticleExtractor

__all__ = ["ArticleExtractorRegistry", "StructuredArticleExtractor"]
