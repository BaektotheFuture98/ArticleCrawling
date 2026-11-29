---
name: crawl-mcp-verify
description: Use before reporting a Crawl_MCP change complete or validating a branch that changes MCP tools, crawling, authentication, worker scheduling, or PostgreSQL storage.
---

# Crawl_MCP 변경 검증

1. 저장소 루트에서 `git status --short`와 `git diff`로 작업 범위와 기존 변경을 확인한다. 브랜치 전체를 검증하는 경우 지정된 기준 브랜치와의 diff도 확인한다.
2. 영향받는 단위 테스트부터 `uv run --locked pytest -q tests/unit/<파일>.py`로 실행한다.
3. Python이나 실행 설정을 바꿨다면 아래 기본 검증을 실행한다. 문서나 스킬만 바꿨다면 링크, 명령, 스킬 메타데이터를 확인한다. 훅을 바꿨다면 허용·차단 응답을 다루는 `tests/unit/test_codex_hook.py`를 실행한다.

   ```bash
   uv run --locked ruff check .
   uv run --locked ruff format --check .
   uv run --locked mypy src
   uv run --locked pytest -q
   ```

4. HTTP/브라우저/인증 동작을 바꿨다면 테스트용 Chromium과 로컬 fixture로 관련 `uv run --locked pytest -m integration` 테스트를 검증한다. PostgreSQL 저장·lease·migration 변경에는 전용 테스트 PostgreSQL을 사용한다. 저장소 통합 테스트 실행 조건은 [프로젝트 README](../../../README.md#테스트와-품질-검사)를 따른다.
5. MCP 도구 계약, 설정 키, 운영 절차나 한도가 바뀌면 README와 해당 설정 예제를 대조한다.
6. 실행한 명령과 결과, 실행하지 못한 검증과 이유를 보고한다.
