# ArticleCrawling Codex 지침

ArticleCrawling은 언론사 섹션에서 새 기사를 수집하는 Python 3.12 애플리케이션이다. 설치, 도구 계약, 설정과 동작 흐름은 [README.md](README.md)를 기준으로 확인한다.

이 저장소의 작업은 Superpowers 없이 진행한다. 프로젝트 작업 절차는 이 문서와 저장소에 포함된 Codex 스킬을 따른다.

## 변경 위치

| 변경 범위 | 먼저 확인할 코드 |
| --- | --- |
| CLI 명령과 응답 | `src/crawling_mcp/adapters/inbound/cli.py` |
| 수집·인증 흐름 | `src/crawling_mcp/application/`의 [작업 지침](src/crawling_mcp/application/AGENTS.md) |
| HTTP·Chromium, URL 검증 | `src/crawling_mcp/adapters/outbound/`의 [작업 지침](src/crawling_mcp/adapters/outbound/AGENTS.md) |
| 배치 수집, 기사 저장 | `src/crawling_mcp/adapters/inbound/cli.py`, `application/article_collection_service.py`, `adapters/outbound/persistence/`, `sql/postgres/schema.sql` |

`src/crawling_mcp/` 아래의 `AGENTS.md`에는 해당 영역의 불변식과 검증 위치를 둔다. 운영 명령과 설정 예제는 README를 기준으로 삼는다. PostgreSQL 스키마는 배포 전에 직접 적용한다.

## 유지할 동작

- CLI는 입력 검증, 서비스 호출, JSON 출력를 맡는다. Application Service는 Protocol을 통해 구현체를 호출하고, 의존성 조립은 `bootstrap/composition.py`에 둔다.
- Kubernetes CronJob이 `crawlctl run-all`로 배치 수집을 실행한다. 기사는 Garage의 Iceberg 테이블에 저장하고 PostgreSQL의 `crawl_target`에는 수집 대상과 현재 실행 상태를 둔다. Iceberg 접속 정보와 테이블 위치는 `.env.example`의 설정 키를 따른다.
- HTTP와 Chromium의 egress 검증, 인증 프로필의 exact-domain 등록, 작업별 BrowserContext 격리, CLI의 stdout JSON과 stderr 로그 분리를 유지한다.
- 설정 이름은 `.env.example`과 설정 모델에서 확인한다. 테스트와 문서에는 합성 URL, 계정, 쿠키와 응답을 사용한다. 실제 환경 파일과 인증 세션의 값은 출력하거나 변경에 포함하지 않는다.

## 검증과 릴리스

- 잠금 파일을 사용하는 설치 명령은 `uv sync --locked`이다. 변경 후에는 [article-crawling-verify](.agents/skills/article-crawling-verify/SKILL.md)의 범위별 검증을 따르고 실제 결과를 보고한다.
- 기본 검증에는 단위 테스트와 로컬 fixture를 사용한다. 수집 실행과 DB 마이그레이션은 대상 환경이 확인된 실행으로 다룬다.
- 릴리스 작업에는 명시적으로 요청된 경우 [release](.agents/skills/release/SKILL.md)를 사용한다.
