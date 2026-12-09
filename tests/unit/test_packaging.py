from __future__ import annotations

from pathlib import Path

import yaml


def test_compose_declares_services_and_isolated_data_volumes() -> None:
    compose = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))

    assert set(compose["services"]) == {
        "postgres",
        "crawler-job",
        "test-site",
    }
    assert set(compose["volumes"]) == {
        "auth-data",
        "failures-data",
        "screenshots-data",
        "postgres-data",
    }
    mounts = set(compose["services"]["crawler-job"]["volumes"])
    assert mounts == {
        "auth-data:/app/data/auth",
        "failures-data:/app/data/failures",
        "screenshots-data:/app/data/screenshots",
    }
    job = compose["services"]["crawler-job"]
    assert job["environment"]["ARTICLE_CRAWLING_ALLOW_PRIVATE_NETWORKS"] == "false"
    assert "entrypoint" not in job
    assert job["depends_on"] == {"postgres": {"condition": "service_healthy"}}
    assert "minio" not in compose["services"]
    assert compose["services"]["test-site"]["profiles"] == ["test"]


def test_test_compose_override_scopes_private_access_to_test_site() -> None:
    override = yaml.safe_load(Path("docker-compose.test.yml").read_text(encoding="utf-8"))

    job = override["services"]["crawler-job"]
    assert job["environment"]["ARTICLE_CRAWLING_ALLOW_PRIVATE_NETWORKS"] == "true"
    assert job["environment"]["ARTICLE_CRAWLING_DOMAIN_ALLOWLIST"] == '["test-site"]'
    assert job["depends_on"]["test-site"]["condition"] == "service_healthy"


def test_dockerfile_uses_matching_playwright_image_and_non_root_user() -> None:
    dockerfile = Path("Dockerfile").read_text(encoding="utf-8")

    assert "mcr.microsoft.com/playwright/python:v1.62.0-noble" in dockerfile
    assert "USER crawling" in dockerfile
    assert 'ENTRYPOINT ["/app/.venv/bin/crawlctl"]' in dockerfile
    assert 'CMD ["run-all"]' in dockerfile


def test_project_declares_async_postgres_dependencies() -> None:
    project = Path("pyproject.toml").read_text(encoding="utf-8")

    assert '"sqlalchemy>=2.0,<3"' in project
    assert '"asyncpg>=0.30,<1"' in project
