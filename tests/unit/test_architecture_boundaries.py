from __future__ import annotations

import ast
from pathlib import Path

_SOURCE = Path("src/article_crawler")


def imports_under(root: Path) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                found.append((path, node.module))
            elif isinstance(node, ast.Import):
                found.extend((path, alias.name) for alias in node.names)
    return found


def test_models_and_protocols_depend_only_on_models() -> None:
    violations = [
        (path, module)
        for directory in ("models", "protocols")
        for path, module in imports_under(_SOURCE / directory)
        if module.startswith("article_crawler.")
        and not module.startswith("article_crawler.models.")
    ]
    assert violations == []


def test_pipeline_uses_interfaces_for_external_dependencies() -> None:
    violations = [
        (path, module)
        for path, module in imports_under(_SOURCE)
        if path == _SOURCE / "pipeline.py"
        and module.startswith("article_crawler.")
        and not module.startswith(("article_crawler.models.", "article_crawler.protocols."))
    ]
    assert violations == []
