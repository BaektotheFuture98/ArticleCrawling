# Crawl_MCP Codex 지침

Crawl_MCP는 공개 페이지와 등록된 인증 사이트를 수집하는 Python 3.12 STDIO MCP 서버다. 설치, 도구 계약, 설정과 동작 흐름은 [README.md](README.md)를 기준으로 확인한다.

이 저장소의 작업은 Superpowers 없이 진행한다. 프로젝트 작업 절차는 이 문서와 저장소에 포함된 Codex 스킬을 따른다.

## 변경 위치

| 변경 범위 | 먼저 확인할 코드 |
| --- | --- |
| MCP 입력·응답, 프로세스 수명 | `src/crawling_mcp/adapters/mcp/tools.py`, `server.py`, `bootstrap.py` |
| 수집·인증 흐름 | `src/crawling_mcp/application/crawl_service.py`, `auth_service.py`, `ports/` |
| HTTP·Chromium, URL 검증 | `src/crawling_mcp/adapters/crawlee/`, `domain/policies.py`, `infrastructure/security.py`, `infrastructure/egress_proxy.py` |
| 지속 수집, 스케줄링, 기사 저장 | `src/crawling_mcp/worker.py`, `adapters/worker/`, `application/monitoring_service.py`, `application/article_persistence_service.py`, `adapters/storage/postgres/`, `alembic/versions/` |

표에서 파일명만 적은 항목은 같은 행의 `src/crawling_mcp/` 아래를 가리킨다. Alembic 리비전은 저장소 루트에 있다.

## 유지할 동작

- MCP 어댑터는 입력 검증, 서비스 호출, 응답 직렬화를 맡는다. Application Service는 Protocol을 통해 구현체를 호출하고, 의존성 조립은 `bootstrap.py`에 둔다.
- Worker가 지속 수집을 수행한다. 기사 본문은 Garage의 Iceberg 테이블에 저장하고 PostgreSQL에는 수집 상태와 실행 이력을 둔다. Iceberg 접속 정보와 테이블 위치는 `.env.example`의 설정 키를 따른다.
- HTTP와 Chromium의 egress 검증, 인증 프로필의 exact-domain 등록, 작업별 BrowserContext 격리, STDIO의 stdout 프로토콜과 stderr 로그 분리를 유지한다.
- 설정 이름은 `.env.example`과 설정 모델에서 확인한다. 테스트와 문서에는 합성 URL, 계정, 쿠키와 응답을 사용한다. 실제 환경 파일과 인증 세션의 값은 출력하거나 변경에 포함하지 않는다.

## 검증과 릴리스

- 잠금 파일을 사용하는 설치 명령은 `uv sync --locked`이다. 변경 후에는 [crawl-mcp-verify](.agents/skills/crawl-mcp-verify/SKILL.md)의 범위별 검증을 따르고 실제 결과를 보고한다.
- 기본 검증에는 단위 테스트와 로컬 fixture를 사용한다. Worker 기동과 DB 마이그레이션은 대상 환경이 확인된 실행으로 다룬다.
- 릴리스 작업에는 명시적으로 요청된 경우 [crawl-mcp-release](.agents/skills/crawl-mcp-release/SKILL.md)를 사용한다.
