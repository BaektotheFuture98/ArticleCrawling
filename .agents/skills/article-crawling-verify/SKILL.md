---
name: article-crawling-verify
description: Verify ArticleCrawling changes to crawling, authentication, CLI, batch collection, storage, or the repository harness before reporting completion.
---

# ArticleCrawling 변경 검증

1. `git status --short`, `git diff`, `git diff --cached`로 변경 범위를 확인한다. 브랜치 전체를 검증할 때는 `git diff <기준>...HEAD`도 확인한다. 관련 디렉터리의 `AGENTS.md`에서 불변식을 찾아 검증에 반영한다.
2. 변경과 직접 관련된 검사부터 실행한다.

   | 변경 | 우선 검사 |
   | --- | --- |
   | CLI 요청·응답 | `tests/unit/test_cli.py` |
   | 수집 구간·잠금·배치 | `tests/unit/test_article_collection_service.py`, `tests/unit/test_monitoring_repositories.py` |
   | HTTP·Chromium·인증 | 관련 단위 테스트와 `uv run --locked pytest -q -m integration tests/integration/test_public_crawl.py` 또는 해당 로컬 인증·egress fixture |
   | Iceberg·PostgreSQL | `tests/unit/test_iceberg_articles.py`, `tests/unit/test_migrations.py`. 스키마·잠금·마이그레이션 변경 시에는 README의 전용 PostgreSQL 통합 테스트도 확인 |
   | Codex 훅 | `uv run --locked pytest -q tests/unit/test_codex_hook.py` |
   | 지침·문서 | 관련 경로·앵커·설정 예제·스킬 frontmatter 점검 |

3. Python이나 실행 설정 변경은 아래 기본 검증을 실행한다. 실제 Garage 연결과 마이그레이션 검증은 테스트용 인프라가 있을 때 수행하고, SQLite 카탈로그 검증과 구분해 보고한다.

   ```bash
   uv run --locked ruff check .
   uv run --locked ruff format --check .
   uv run --locked mypy src
   uv run --locked pytest -q
   ```

4. CLI 계약, 운영 절차, 수집 한도, 저장 설정이 바뀌면 [README](../../../README.md)와 관련 지침을 대조한다. 환경변수 이름은 `.env.example`과 설정 모델을 기준으로 확인하고, 운영 진입점 추가 시 `.codex/hooks/guard_production.py`의 적용 범위도 점검한다.
5. 실행한 검사와 결과, 미검증 범위와 이유를 보고한다.
