from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[2] / ".codex"


@pytest.mark.parametrize(
    ("command", "blocked"),
    [
        ("uv run --locked pytest -q tests/unit/test_worker.py", False),
        ("cat .env.example && git status --short", False),
        ("git diff -- .env.example data/auth/.gitkeep", False),
        ("docker compose config --quiet", False),
        ("docker compose config --services", False),
        ("uv run crawling-mcp-test-site", False),
        ("rg -n 'crawling_mcp.worker' src", False),
        ("uv run --locked rg -n 'docker compose run' src", False),
        (
            "docker compose -f docker-compose.yml -f docker-compose.test.yml"
            " --profile test up -d test-site",
            False,
        ),
        ("cat '.env.local'", True),
        ("cat /tmp/Crawl_MCP/data/auth/session.json", True),
        ("uv run python -m crawling_mcp.worker", True),
        ("uv run crawling-mcp-worker", True),
        ("uv run alembic upgrade head", True),
        ("docker compose config", True),
        ("docker compose convert", True),
        ("docker compose config --quiet --environment", True),
        ("docker compose run --rm crawler-worker", True),
        ("docker compose run --rm migrate", True),
        ("docker compose --profile test run --rm -T mcp-server", True),
        ("git status --short && docker compose -f docker-compose.yml up -d", True),
        ("git status --short\ndocker compose up -d", True),
        ("docker compose --profile test up -d test-site crawler-worker", True),
        ("docker compose -f custom.yml --profile test up -d test-site", True),
    ],
)
def test_codex_pre_tool_use_response(command: str, blocked: bool) -> None:
    config = json.loads((HOOKS / "hooks.json").read_text(encoding="utf-8"))
    [group] = config["hooks"]["PreToolUse"]
    assert group["matcher"] == "Bash"
    [handler] = group["hooks"]
    result = subprocess.run(
        ["sh", "-c", handler["command"]],
        cwd=HOOKS.parent / "tests",
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
        capture_output=True,
        text=True,
        check=True,
    )

    if blocked:
        decision = json.loads(result.stdout)["hookSpecificOutput"]
        assert decision["hookEventName"] == "PreToolUse"
        assert decision["permissionDecision"] == "deny"
        assert decision["permissionDecisionReason"]
    else:
        assert not result.stdout
