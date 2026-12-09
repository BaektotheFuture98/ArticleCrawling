from __future__ import annotations

import inspect

from crawling_mcp.adapters.outbound.persistence.postgres import target_repository


def test_database_owned_ids_are_never_supplied_by_repository_inserts() -> None:
    sources = inspect.getsource(target_repository)

    assert "values(id=" not in sources
    assert ".returning(" in sources


def test_target_claim_uses_postgres_skip_locked() -> None:
    manual = inspect.getsource(target_repository.PostgresTargetRepository.claim)

    assert "skip_locked=True" in manual and "with_for_update" in manual
