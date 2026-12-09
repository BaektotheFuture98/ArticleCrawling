"""Guard common commands that touch ArticleCrawling secrets or operational state."""

from __future__ import annotations

import json
import re
import shlex
import sys
from collections.abc import Iterator

_ENV_FILE = re.compile(r"(?<![\w.-])\.env(?:\.[\w.-]+)?")
_AUTH_PATH = re.compile(r"(?<![\w.-])data/auth(?:/[^\s\"';&|<>]*)?(?![\w./-])")
_ASSIGNMENT = re.compile(r"[A-Za-z_]\w*=")
_PYTHON = re.compile(r"python(?:3(?:\.\d+)?)?")
_MIGRATION_ACTIONS = {"upgrade", "downgrade", "stamp"}
_CLI_OPERATIONS = (["run"], ["run-all"], ["run-due"], ["validate-session"])
_SHELL_SEPARATORS = ";&|()\n"

_OPERATIONAL_COMMAND = "수집 실행과 DB 변경 전에 대상 환경을 확인하세요."
_COMPOSE_OPERATION = "Compose로 서비스나 DB를 기동하기 전에 대상 환경을 확인하세요."
_COMPOSE_CONFIG = "Compose 설정 출력에 비밀값이 포함될 수 있습니다. config --quiet로 확인하세요."


def shell_commands(command: str) -> Iterator[list[str]]:
    lexer = shlex.shlex(
        command.replace("\\\n", ""), posix=True, punctuation_chars=_SHELL_SEPARATORS
    )
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    words: list[str] = []
    for token in lexer:
        if token and not token.strip(_SHELL_SEPARATORS):
            if words:
                yield words
                words = []
        else:
            words.append(token)
    if words:
        yield words


def leading_options(
    words: list[str], value_options: set[str]
) -> tuple[list[tuple[str, str]], list[str]]:
    options = []
    index = 0
    while index < len(words) and words[index].startswith("-"):
        name, equals, value = words[index].partition("=")
        index += 1
        if name == "--":
            break
        if name in value_options and not equals and index < len(words):
            value = words[index]
            index += 1
        options.append((name, value))
    return options, words[index:]


def compose_denial(words: list[str], *, local_docker: bool) -> str | None:
    options, command = leading_options(
        words,
        {
            "-f",
            "--file",
            "--profile",
            "-p",
            "--project-name",
            "--project-directory",
            "--env-file",
            "--ansi",
            "--parallel",
            "--progress",
        },
    )
    if not command:
        return None

    action, *args = command
    if action in {"config", "convert"}:
        safe_output = {"-q", "--quiet", "--services", "--profiles", "--images", "--volumes"}
        if len(args) != 1 or args[0] not in safe_output:
            return _COMPOSE_CONFIG
    elif action in {"up", "start", "restart", "run"}:
        local_files = all(
            name == "--profile"
            or (
                name in {"-f", "--file"}
                and value in {"docker-compose.yml", "docker-compose.test.yml"}
            )
            for name, value in options
        )
        safe_flags = {"-d", "--detach", "--no-deps"} if action == "up" else set()
        if action == "run":
            safe_flags = {"--rm", "-T", "--no-TTY", "--no-deps"}
        services = [arg for arg in args if arg not in safe_flags]
        if not (local_docker and local_files and services == ["test-site"]):
            return _COMPOSE_OPERATION
    return None


def command_denial(words: list[str]) -> str | None:
    while words and _ASSIGNMENT.match(words[0]):
        words = words[1:]
    if not words:
        return None

    executable, *args = words
    if executable.rsplit("/", 1)[-1] == "uv":
        _, uv_args = leading_options(args, {"--directory", "--project"})
        if uv_args[:1] == ["run"]:
            _, words = leading_options(
                uv_args[1:], {"--directory", "--project", "--python", "-p", "--with", "--env-file"}
            )
            if not words:
                return None
            executable, *args = words

    executable = executable.rsplit("/", 1)[-1]
    if executable == "docker":
        options, command = leading_options(
            args, {"--config", "--context", "-c", "--host", "-H", "--log-level", "-l"}
        )
        if command[:1] == ["compose"]:
            return compose_denial(command[1:], local_docker=not options)
    elif (
        executable == "article-crawling-worker"
        or (executable == "alembic" and _MIGRATION_ACTIONS.intersection(args))
        or (executable == "crawlctl" and args[:1] in _CLI_OPERATIONS)
    ):
        return _OPERATIONAL_COMMAND
    elif _PYTHON.fullmatch(executable):
        for index, arg in enumerate(args):
            if arg == "-m" and index + 1 < len(args):
                module = args[index + 1]
                if (
                    (module == "crawling_mcp" and args[index + 2 : index + 3] in _CLI_OPERATIONS)
                    or module == "crawling_mcp.worker"
                    or (module == "alembic" and _MIGRATION_ACTIONS.intersection(args[index + 2 :]))
                ):
                    return _OPERATIONAL_COMMAND
                break
            if arg == "-c" or not arg.startswith("-"):
                break
    return None


def denial_reason(command: str) -> str | None:
    if any(match[0] != ".env.example" for match in _ENV_FILE.finditer(command)):
        return "환경 파일의 비밀값을 보호합니다. 설정 이름은 .env.example에서 확인하세요."

    if any(match[0] != "data/auth/.gitkeep" for match in _AUTH_PATH.finditer(command)):
        return "인증 세션 파일에는 쿠키가 있을 수 있습니다. 합성 세션 fixture로 검증하세요."

    try:
        for words in shell_commands(command):
            reason = command_denial(words)
            if reason:
                return reason
    except ValueError:
        # The shell reports malformed quoting if the command is submitted.
        pass
    return None


def main() -> None:
    payload = json.load(sys.stdin)
    reason = denial_reason(payload["tool_input"]["command"])
    if reason:
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": reason,
                    }
                }
            )
        )


if __name__ == "__main__":
    main()
