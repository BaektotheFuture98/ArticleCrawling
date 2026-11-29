# Python Crawling MCP

Python Crawling MCP는 MCP Client가 요청한 공개 페이지와 사전에 등록된 인증 사이트를 안전하게 수집하는 STDIO 서버입니다. 임의 사이트의 로그인 방법을 추측하지 않으며, 지원 사이트마다 로그인·세션 검증·페이지 분류·추출 규칙을 Adapter로 등록합니다.

잠금 파일 기준 주요 버전은 Python 3.12, MCP Python SDK 1.29.0, Crawlee 1.9.0, Playwright 1.62.0, Pydantic 2.13.4입니다.

## 아키텍처

```text
FastMCP Adapter
    ↓ 입력 검증, Application Service 호출, 응답 직렬화
CrawlService ── AuthService ── MonitoringService ── ArticlePersistenceService
    ↓ Protocol ports
CrawlerEngine / PageExtractor / ArticleExtractor / focused Repository ports
    ↑
Crawlee HTTP / shared Playwright browser / validated egress proxy / PostgreSQL
```

MCP Tool은 Playwright와 Crawlee를 직접 사용하지 않습니다. `CrawlService`는 Protocol에만 의존하므로 같은 로직을 CLI, REST API 또는 Worker Adapter에서 재사용할 수 있습니다. 서버 lifespan이 Playwright와 Chromium을 한 번 시작하고, 작업별 BrowserContext로 세션을 격리합니다.

지속 크롤링은 Hermes가 MCP를 polling하는 대신 별도 Python Worker가 담당합니다.

```text
Hermes -> MCP query/command tools -> MonitoringQueryService -> PostgreSQL

Crawler Worker -> MonitoringService -> CrawlService -> Adaptive Engine
                                      -> HTTP / shared Playwright
               -> ArticleExtractor -> ArticleCandidate
               -> ArticlePersistenceService -> Iceberg (Garage) + PostgreSQL crawler state
```

반복 가능한 수집·비교·저장은 Python 코드에서 수행하고, Hermes는 변경이 발생한 뒤 분석·요약·판단이 필요할 때만 호출합니다.

## 디렉터리

```text
src/crawling_mcp/
├── domain/           # 모델, enum, 오류, URL·링크 정책
├── application/      # CrawlService, AuthService, Monitoring/ArticlePersistence service
├── ports/            # crawler/auth/extractor/repository/browser/network/robots Protocol
├── adapters/
│   ├── mcp/          # 네 MCP Tool
│   ├── worker/       # polling scheduler와 graceful runner
│   ├── crawlee/      # HTTP/browser/adaptive engine, factory, router
│   ├── auth/         # registry, no-auth, saved session, example login
│   ├── extractors/   # 범용 PageItem extractor와 registry
│   ├── article_extractors/ # 기사 전용 structured/site adapter
│   └── storage/      # memory/file 및 PostgreSQL repository
├── infrastructure/   # 설정, SSRF, egress proxy, robots, logging, browser, artifacts
├── bootstrap.py      # dependency composition root
├── server.py         # FastMCP lifespan
└── test_site.py      # 개발 전용 로그인 사이트
```

최종 기사는 Garage의 Iceberg 테이블에 저장하고, PostgreSQL에는 수집 타깃·관찰 상태·실행 이력을 저장합니다. Worker는 범용 CrawlResult 파일 저장을 끕니다.

## 로컬 설치와 실행

Python 3.12 이상과 [uv](https://docs.astral.sh/uv/)가 필요합니다.

```bash
uv sync
uv run playwright install chromium
cp .env.example .env
uv run alembic upgrade head
uv run python -m crawling_mcp
```

`alembic upgrade head`는 PostgreSQL에 수집 상태 테이블을 준비합니다. 서버나 Worker를 시작하기 전에 실제 Iceberg 접속 값을 설정합니다.

Worker는 별도 프로세스로 실행합니다.

```bash
uv run python -m crawling_mcp.worker
```

Worker는 MCP를 호출하지 않고 `MonitoringService -> CrawlService`를 직접 호출합니다. 지속 크롤링 Worker는 `CRAWLING_MCP_REPOSITORY=postgres`에서만 시작됩니다.

서버는 STDIO transport를 사용합니다. stdout은 MCP protocol 전용이고 구조화 로그는 stderr로 출력됩니다.

개발용 로그인 사이트는 별도 터미널에서 실행합니다.

```bash
uv run python -m crawling_mcp.test_site
```

개발 계정은 `test-user` / `test-password`입니다. 이 값은 로컬 테스트 전용이며 운영 계정으로 사용하면 안 됩니다.

## ChatGPT 데스크톱 / Codex 하네스

ChatGPT 데스크톱의 Codex 또는 Codex CLI에서 이 저장소를 열면 [AGENTS.md](AGENTS.md)의 프로젝트 지침을 불러옵니다. 새 세션에서 `$crawl-mcp-verify`로 변경 검증을 시작할 수 있고, `$crawl-mcp-release`는 릴리스를 준비할 때 명시적으로 호출합니다.

저장소를 신뢰한 뒤 CLI의 `/hooks`에서 [PreToolUse 훅](.codex/hooks.json)을 검토하고 신뢰하면, Codex 셸에서 환경 파일·인증 세션 파일의 직접 참조, 비밀값을 포함할 수 있는 Compose 설정 출력, Worker·DB 기동 명령을 차단합니다. 구성 검증에는 `docker compose config --quiet`를 사용합니다. 아래 테스트 설정의 `test-site` 단독 기동은 허용됩니다. 훅은 `git`과 `python3`가 필요하며 일반적인 셸 명령을 검사합니다. 파일 권한과 서비스 접근 제어는 실행 환경에서 관리합니다.

하네스는 ClusterDoctor의 작업 지침, 검증·릴리스 스킬, 운영 명령 보호 훅 구조를 이 저장소에 맞춰 옮겼습니다. [ClusterDoctor 하네스](https://github.com/BaektotheFuture98/ClusterDoctor/tree/bac01c112c834226f79df671e05cbf541525d983/.claude)

## Docker 실행

`.env`를 만든 후 다음을 실행합니다.

```bash
cp .env.example .env
docker compose up -d
```

기본 Compose는 개발용 PostgreSQL 18, Alembic migration, MCP Server, Crawler Worker를 시작합니다. Garage와 Iceberg REST 카탈로그는 각 배포 환경에서 제공하며, 컨테이너에서 접근 가능한 주소를 `.env`에 설정합니다. 운영 PostgreSQL은 `DATABASE_URL` 또는 `CRAWLING_MCP_POSTGRES_DSN`으로 지정할 수 있습니다.

기본 Compose는 사설망 접근을 차단하며 테스트 사이트를 시작하지 않습니다. 로컬 Docker 인증 예제는 명시적인 test override와 profile로 실행합니다.

```bash
docker compose -f docker-compose.yml -f docker-compose.test.yml --profile test up -d test-site
docker compose -f docker-compose.yml -f docker-compose.test.yml --profile test run --rm -T mcp-server
```

`mcp-server`는 마이그레이션 서비스에 의존합니다. Codex 보호 훅을 사용 중이면 두 번째 명령은 개발용 DB를 확인한 뒤 직접 터미널에서 실행합니다.

test override는 private-network 허용과 domain allowlist를 `test-site` 하나로 함께 제한합니다. 인터넷 대상 운영 배포에서는 기본 `CRAWLING_MCP_ALLOW_PRIVATE_NETWORKS=false`를 유지하십시오. 인증, 결과, 실패, 스크린샷 디렉터리는 각각 별도 named volume입니다. 이미지는 비-root `crawling` 사용자로 실행됩니다.

## MCP Client 연결

Codex, Claude Desktop 등 STDIO MCP Client에서는 절대 경로를 사용합니다.

```json
{
  "mcpServers": {
    "python-crawling-mcp": {
      "command": "uv",
      "args": [
        "--directory",
        "/absolute/path/python-crawling-mcp",
        "run",
        "python",
        "-m",
        "crawling_mcp"
      ]
    }
  }
}
```

## MCP Tools

MCP에는 기존 수동 크롤링 Tool과 지속 크롤링용 고수준 Tool이 함께 등록됩니다.

### `scrape_page`

```json
{
  "url": "https://example.com/page",
  "crawl_mode": "auto",
  "auth_profile": null
}
```

성공 결과에는 `url`, `title`, `content`, `metadata`, `meta_description`, `canonical_url`, `language`, `http_status_code`, `collected_at`이 포함됩니다.

### `crawl_site`

```json
{
  "start_url": "https://example.com",
  "crawl_mode": "auto",
  "auth_profile": null,
  "max_pages": 20,
  "max_depth": 2,
  "include_patterns": [],
  "exclude_patterns": [],
  "same_domain_only": true,
  "max_request_retries": 2,
  "request_timeout_seconds": 30,
  "job_timeout_seconds": 300,
  "max_concurrency": 3,
  "respect_robots_txt": true,
  "request_delay_seconds": 0.5,
  "remove_tracking_parameters": true
}
```

결과에는 job ID, 방문/성공/실패 수, items, failures, 시작/완료 시각이 포함됩니다. URL fragment와 선택한 tracking parameter를 제거한 URL이 중복 키로 사용됩니다.

### `validate_session`

```json
{"auth_profile": "example-reader"}
```

저장된 Playwright storage state를 격리된 context에 로드한 뒤 사이트 Adapter의 실제 인증 표식을 확인합니다. 만료 세션을 자동 갱신하지는 않으며 `scrape_page` 또는 `crawl_site` 호출 때 재로그인합니다.

### `list_supported_sites`

등록된 domain, authentication Adapter 이름, extractor 이름만 반환합니다. 환경변수 이름, storage path와 secret은 반환하지 않습니다.

### `configure_crawl_target`

target ID 없이 호출하면 생성하고, ID가 있으면 전달한 필드만 수정합니다. 기존 인증 프로필을 해제하려면 `"auth_profile": null`을 전달합니다. 필드를 생략하면 기존 값을 유지합니다.

```json
{
  "url": "https://example.com/news",
  "interval_seconds": 300,
  "enabled": true,
  "crawl_mode": "auto",
  "max_pages": 20,
  "max_depth": 2
}
```

### `list_crawl_targets`

```json
{"enabled": true, "limit": 50}
```

설정과 스케줄 상태만 반환하며 기사 본문은 반환하지 않습니다.

### `run_crawl_target`

```json
{"target_id": "0198..."}
```

등록 target을 즉시 한 번 실행하고 visited/new/updated/unchanged/failed 집계만 반환합니다.

### `get_crawl_status`

```json
{"target_id": "0198...", "limit": 20}
```

최근 Worker job 집계를 반환합니다. target ID를 생략하면 여러 target의 최신 상태를 반환합니다.

### `get_recent_article_changes`

```json
{"target_id": "0198...", "limit": 20}
```

`article_id`, URL, change type, 제목, publisher, 작성시간, 마지막 변경시간만 반환합니다. `ar_content`는 포함하지 않습니다.

### `get_article`

```json
{"article_id": "0198..."}
```

Hermes가 실제 분석 대상으로 선택한 단일 ARTICLE의 `ar_content`를 반환합니다.

## 지속 크롤링 흐름

1. Worker가 `FOR UPDATE SKIP LOCKED`로 due target을 한 건씩 실행 직전에 claim하고, 실행 중 lease를 주기의 1/3 간격으로 갱신합니다.
2. MonitoringService가 `ARTICLE_CRAWL_STATE`의 ETag/Last-Modified와 알려진 URL을 준비합니다.
3. 기본 `auto` 모드는 HTTP를 우선 사용합니다. 기사 상세 페이지에 제목이나 기사 메타데이터만 있고 본문이 없으면 해당 페이지를 Chromium으로 한 번 다시 읽습니다. 렌더링 후에도 본문이 없으면 실패로 기록합니다. HTTP 크롤러는 이번 실행에서 발견한 링크를 우선 방문하고, 남은 페이지 한도에서 기존 URL을 재검증합니다.
4. HTTP 304는 parsing, extractor, hash, Browser fallback을 모두 생략합니다.
5. ArticleExtractor가 각 페이지 콜백에서 JSON-LD → OpenGraph → semantic article 순서로 `ArticleCandidate`를 만들고 즉시 저장합니다. 모니터링 경로는 전체 페이지 본문이나 `CrawlResult.items`를 메모리에 누적하지 않습니다.
6. 제목·본문·기자·발행사·작성시간·canonical URL을 정규화하고 SHA-256으로 비교합니다.
7. canonical URL을 기준으로 Iceberg에 기사를 한 건 저장합니다. 같은 PostgreSQL을 사용하는 Worker는 canonical URL별 잠금으로 동시에 같은 기사를 쓰는 일을 막습니다.
8. 모든 관찰은 target별 `(target_id, article_id)` `ARTICLE_CRAWL_STATE`의 last seen/validator를 독립적으로 갱신합니다.
9. 현재 lease owner만 기사와 관찰 상태를 저장하고 target과 `CRAWL_RUN`을 완료할 수 있습니다. Worker가 중단돼 남은 RUNNING 기록은 다음 claim에서 `lease_expired` 실패로 복구합니다.
10. 성공 시 다음 실행시간을, 실패 시 retry/backoff를 저장합니다. 성공한 페이지 없이 모든 페이지 처리가 실패한 실행에도 retry/backoff가 적용됩니다.

한 target의 timeout이나 오류는 다른 target 실행을 중단하지 않습니다. lease가 만료되거나 다른 Worker에 넘어간 오래된 실행은 새 소유자의 상태를 덮어쓸 수 없습니다. Worker 종료 시 SIGINT/SIGTERM을 받아 현재 polling loop를 정리하고 Browser/PostgreSQL lifecycle을 닫습니다.

## 기사 저장 설정

Iceberg REST 카탈로그는 테이블 메타데이터를 관리하고, Garage는 데이터 파일과 메타데이터 파일을 S3 버킷에 저장합니다.

| `.env` 키 | 역할 |
| --- | --- |
| `CRAWLING_MCP_ICEBERG_CATALOG_URI` | Iceberg REST 카탈로그 주소 |
| `CRAWLING_MCP_ICEBERG_WAREHOUSE` | REST 카탈로그의 warehouse 식별자 또는 경로 |
| `CRAWLING_MCP_ICEBERG_TABLE` | 테이블 식별자. 예를 들어 `news.crawled_article` |
| `CRAWLING_MCP_ICEBERG_TABLE_LOCATION` | 선택 사항. 예를 들어 `s3://warehouse/news/crawled_article` |
| `CRAWLING_MCP_ICEBERG_S3_ENDPOINT` | Garage S3 API 주소 |
| `CRAWLING_MCP_ICEBERG_S3_REGION` | Garage의 S3 리전 |
| `CRAWLING_MCP_ICEBERG_S3_ACCESS_KEY_ID`, `CRAWLING_MCP_ICEBERG_S3_SECRET_ACCESS_KEY` | 해당 버킷을 사용할 Garage 자격 증명 |

기존 테이블은 카탈로그에 등록된 위치를 사용합니다. 경로를 지정했을 때 테이블이 없으면, 이미 준비한 namespace와 Garage 버킷에 첫 기사 저장 시 생성합니다. 기존 테이블의 위치와 설정이 다르면 저장을 중단합니다. 테이블 계약은 문자열 `id`, `canonical_url`, `title`, `content`, `reporter`, `publisher`와 UTC 타임스탬프 `published_at`입니다.

Iceberg 쓰기가 성공한 뒤 PostgreSQL 관찰 상태를 커밋합니다. 상태 커밋 실패로 같은 기사를 재처리할 경우 canonical URL을 기준으로 기존 기사 행을 재사용합니다.

## PostgreSQL 수집 상태

- `CRAWL_TARGET`: URL, interval, enabled, mode/auth/crawl 옵션, 실행·retry·lease 상태
- `ARTICLE_CRAWL_STATE`: `(target_id, article_id)` 복합 기본 키, target별 canonical URL·content hash·HTTP validator·first/last seen·마지막 의미 있는 변경
- `CRAWL_RUN`: target별 실행 상태와 visited/new/updated/unchanged/failed 집계

타깃과 실행 ID는 PostgreSQL 18의 `uuidv7()`으로 생성합니다. 새 Iceberg 기사의 ID는 canonical URL로 생성합니다. 기존 환경을 마이그레이션할 때 PostgreSQL `article` 데이터는 보존됩니다. 기존 HTTP 검증자는 초기화해 이후 수집에서 Iceberg에 아직 없는 기사도 응답 본문을 다시 받을 수 있게 합니다.

`DELETED`는 첫 버전에서 저장하지 않습니다. bounded crawl이나 부분 실패로 방문하지 못한 페이지를 실제 삭제로 오판할 수 있기 때문입니다.

## Hermes 사용 방식

권장 흐름은 다음과 같습니다.

1. 최초 한 번 `configure_crawl_target`으로 감시 대상을 등록합니다.
2. 일반적인 주기 실행은 Worker에 맡기고 Hermes가 `crawl_site`를 polling하지 않습니다.
3. 분석이 필요할 때 `get_crawl_status` 또는 `get_recent_article_changes`를 호출합니다.
4. 관심 있는 article만 `get_article`로 가져와 요약·판단합니다.
5. 긴급 재수집이 필요할 때만 `run_crawl_target`을 호출합니다.

기존 방식은 매 주기마다 Agent 실행, MCP 호출, 전체 CrawlResult context 전송이 발생했습니다. 새 방식은 변경이 없어도 Python Worker와 HTTP 304/작은 DB update만 수행합니다. LLM context에는 작은 change summary만 들어가고 선택한 본문만 상세 조회하므로 호출 횟수와 token 사용량이 함께 감소합니다.

## 향후 분산 확장

각 Worker의 scheduler는 단일 polling loop지만 여러 Worker가 동시에 실행돼도 PostgreSQL lease, heartbeat, owner fencing과 `SKIP LOCKED`로 target을 안전하게 분배합니다. 규모가 커지면 다음 경계만 교체합니다.

- `adapters/worker/scheduler.py`: PostgreSQL polling을 Kafka/queue consumer로 교체
- `TargetRepository.claim_due`: scheduler producer 또는 dispatcher로 이동
- lease 컬럼: queue visibility timeout과 기존 heartbeat/fencing 계약을 결합
- `MonitoringService`: 기존 target-scoped idempotency와 lease owner 계약을 유지
- PostgreSQL의 수집 상태와 메시지 발행을 연결할 때는 outbox를 고려합니다.

CrawlerEngine, CrawlService, ArticleExtractor, ArticlePersistenceService, MCP query adapter는 분산 Worker 전환 시 변경하지 않습니다.

## 인증 프로필 등록

`config/auth_profiles.yaml`에는 secret이 아닌 참조만 저장합니다.

```yaml
profiles:
  example-reader:
    domain: example.com
    adapter: example_login
    username_env: EXAMPLE_USERNAME
    password_env: EXAMPLE_PASSWORD
    storage_state_path: data/auth/example-reader.json
```

`.env` 또는 Secret Provider가 참조된 환경변수를 제공합니다.

```dotenv
EXAMPLE_USERNAME=reader
EXAMPLE_PASSWORD=replace-me
```

MCP 요청으로 사용자명이나 비밀번호를 전달하지 마십시오. storage state 경로는 `data/auth` 아래 JSON 파일만 허용하며 path traversal과 root 탈출을 거부합니다.

## 새 Login Adapter 추가

1. `AuthenticationAdapter` Protocol의 `is_authenticated`와 `authenticate`를 구현합니다.
2. role, label, placeholder, 안정된 name/id/data-testid, CSS 순으로 Locator 후보를 둡니다.
3. 후보는 count 1, visible, enabled 조건을 모두 확인합니다.
4. 클릭 완료가 아니라 보호 URL, 로그아웃 버튼, 프로필 또는 인증 API로 성공을 검증합니다.
5. `bootstrap.py`의 `AuthRegistry`에 exact domain과 Adapter를 등록합니다.
6. profile YAML에는 secret 값 대신 환경변수 이름만 추가합니다.
7. 로그인, 저장 세션 재사용, 만료 후 재로그인, locator 변경 실패 테스트를 추가합니다.

`ExampleLoginAdapter`가 이 흐름의 실행 가능한 예제입니다.

## 새 Extractor 추가

1. `PageExtractor` Protocol의 `name`과 비동기 `extract`를 구현합니다.
2. engine-neutral `PageSnapshot`에서 `PageItem` 목록을 반환합니다.
3. `bootstrap.py`의 `ExtractorRegistry`에 domain과 함께 등록합니다.
4. 필요하면 `PageRouter` 또는 사이트 classifier로 `START`, `LIST`, `DETAIL`을 구분합니다.
5. 실제 HTML fixture로 제거 태그, 메타데이터, 구조화 필드를 테스트합니다.

미등록 공개 사이트는 `GenericExtractor`를 사용합니다. 인증 profile이 지정된 미등록 사이트는 명확한 `UNSUPPORTED_SITE` 오류를 반환합니다.

## 테스트와 품질 검사

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest
uv run pytest -m integration
CRAWLING_MCP_RUN_STORAGE_INTEGRATION=1 uv run pytest -m integration tests/integration/test_postgres_monitoring.py
```

기본 pytest는 빠른 단위 테스트만 실행합니다. `integration` marker는 로컬 FastAPI 포트와 Chromium을 사용하며 공개 수집, 인증, storage-state 재사용, 만료 후 재로그인, 목록·상세 탐색, 실패 처리를 검증합니다.

## 실패 파일

브라우저 navigation 또는 extraction 실패 시 가능한 범위에서 다음을 저장합니다.

```text
data/failures/{job_id}/
├── error.json
├── page.html
├── screenshot.png
└── accessibility_snapshot.txt
```

`error.json`은 traceback을 포함하지 않으며 민감 key를 재귀적으로 마스킹합니다. HTML의 password/token input value도 저장 전에 제거합니다. 아티팩트 저장 실패는 원래 도메인 오류를 덮어쓰지 않습니다.

## 보안

- HTTP/HTTPS만 허용하며 URL user-info, file, ftp, data scheme을 거부합니다.
- hostname을 IDNA로 정규화한 뒤 모든 A/AAAA 응답을 검사합니다.
- loopback, private, link-local, unspecified, multicast, reserved 및 metadata IP를 기본 차단합니다.
- DNS 응답 중 하나라도 차단 주소면 전체 요청을 거부합니다.
- 응답 HTML은 운영자 설정 `CRAWLING_MCP_MAX_CONTENT_BYTES` 상한을 넘으면 파싱·추출을 중단합니다.
- 페이지별 발견 링크 수, DNS 답변 수, egress 연결 시간과 연결별 수신 byte에도 운영자 상한을 적용합니다.
- 최초 URL, 발견 링크, navigation 직전과 redirect 최종 URL을 다시 검증합니다.
- HTTP와 Chromium 트래픽은 loopback egress proxy를 통과하며, proxy가 검증된 정확한 IP로 연결합니다. redirect와 iframe·이미지·스크립트 같은 하위 리소스도 같은 정책을 적용받습니다.
- 선택적 domain allowlist는 private-IP 차단을 우회하지 않습니다.
- password, cookie, Authorization, token, storage state는 로그에서 마스킹됩니다.
- robots.txt 준수는 기본 활성화지만 사이트 이용약관과 법적 권한 검토를 대신하지 않습니다.

## 현재 한계

- CAPTCHA, MFA, SSO, device approval을 우회하지 않습니다.
- 임의 사이트 로그인 form을 자동 추측하지 않습니다.
- Adaptive HTTP→browser 전환은 본문 길이·JS shell·login redirect 휴리스틱입니다.
- Browser traversal은 작업별 context 안에서 bounded worker queue를 사용하며 `max_concurrency`, 사이트별 요청 간격, robots.txt를 함께 적용합니다.
- FileRepository는 기존 수동 크롤링용 단일 호스트 Adapter입니다. 지속 Worker는 PostgreSQL을 요구합니다.
- scheduler는 현재 단일 polling 프로세스이며 Kafka/outbox는 아직 포함하지 않습니다.
- 운영 사설망 crawling은 기본 제공하지 않습니다. `allow_private_networks`는 로컬 통합 테스트 또는 격리된 테스트 Compose에서만 사용하십시오.
