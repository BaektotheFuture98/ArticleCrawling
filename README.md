# ArticleCrawling

등록된 언론사 섹션에서 새로 발행된 기사를 수집해 Garage(S3)의 Iceberg 테이블에 저장합니다.
PostgreSQL의 수집 대상 테이블은 URL과 스케줄 상태를 관리합니다. `crawlctl`로 수집 대상을
등록하고 배치를 실행하거나, Worker를 상시 실행해 주기적으로 수집할 수 있습니다.

## 수집 계약

- 기준은 기사 수정 시각이 아니라 `published_at`입니다.
- target 등록 이전의 과거 기사 전체를 backfill하지 않습니다.
- `start <= published_at < end`인 기사만 수집합니다.
- `published_at`이 없거나 timezone offset이 없는 후보는 신뢰할 수 없는 시각으로 보고
  저장하지 않습니다.
- canonical URL이 같은 기사는 전체 target에서 Iceberg에 한 건만 저장합니다.
- 이미 저장된 URL을 다시 보더라도 기사 본문을 수정하지 않습니다.

수집 구간은 다음과 같습니다.

```text
base  = discovery_watermark_at 또는 target.created_at
start = base - discovery_overlap_seconds
end   = 현재 시각 - discovery_lag_seconds
```

기본 lag는 30초, overlap은 300초입니다. lag는 게시 시스템과 수집기 사이의 시계 차이를
흡수하고, overlap은 늦게 노출된 기사를 다시 확인합니다. Iceberg는 canonical URL로 중복을
확인하므로 overlap 구간을 다시 읽어도 중복 행은 생기지 않습니다. watermark는 성공한 실행에서만
전진합니다.

## 아키텍처

레이어 기반 헥사고날 구조입니다. 의존 방향은 안쪽을 향합니다.

```text
Adapters Inbound                   Bootstrap
  crawlctl / Worker                    composition, config, logging
          │                                      │
          ▼                                      ▼
Application ── inbound/outbound ports ── Adapters Outbound
  CrawlService                         Crawlee / extraction / auth
  ArticleCollectionService            PostgreSQL / Iceberg / browser
  CollectionQueryService              network / artifacts
          │
          ▼
Domain
  article / collection window / target / policies / errors
```

```text
src/crawling_mcp/
├── domain/
├── application/
│   ├── article_collection_service.py
│   ├── collection_query_service.py
│   └── ports/
│       ├── inbound/
│       └── outbound/
├── adapters/
│   ├── inbound/
│   │   ├── cli.py
│   │   └── worker/
│   └── outbound/
│       ├── authentication/
│       ├── crawling/
│       ├── extraction/
│       ├── network/
│       └── persistence/
└── bootstrap/
    ├── composition.py
    ├── config.py
    └── logging.py
```

Domain은 Application, Adapter, Bootstrap을 참조하지 않고 Application은 Adapter와
Bootstrap을 참조하지 않습니다. 이 규칙은 테스트에서 AST 기반으로 검사합니다.

## 요구 사항

- Python 3.12 이상
- [uv](https://docs.astral.sh/uv/)
- Docker Desktop 또는 호환 Docker Engine
- Playwright Chromium. 기본 모드인 `auto`의 브라우저 재시도에 사용
- 지속 기사 수집에는 Iceberg REST 카탈로그와 Garage 버킷

## 가장 빠른 로컬 실행

### 1. 의존성 설치

```bash
uv sync --locked
uv run playwright install chromium
cp .env.example .env
```

`.env.example`에는 로컬 PostgreSQL 접속 주소와 기본 테이블 `crawl_target`이 설정돼 있습니다.
CLI나 Worker를 실행하기 전에 [PostgreSQL 접속 설정](#postgresql-접속-설정)을 확인하고,
`.env`에 [Iceberg 기사 저장 설정](#기사-저장-설정)을 입력합니다.
Worker 주기, 재시도, 브라우저 같은 옵션은 [설정 모델](src/crawling_mcp/bootstrap/config.py)의
기본값을 사용합니다. 값을 바꿀 때만 해당 `ARTICLE_CRAWLING_` 변수를 `.env`에 추가합니다.
기존 로컬·배포 설정을 사용 중이면 환경변수 이름의 접두사를 `ARTICLE_CRAWLING_`으로 변경합니다.

### 2. PostgreSQL 시작 및 스키마 준비

```bash
docker compose up -d --wait postgres
docker compose exec -T postgres psql -U crawler -d crawling -v ON_ERROR_STOP=1 < sql/postgres/schema.sql
```

`schema.sql`은 새 DB에서 한 번 실행합니다. 기존 DB는 [PostgreSQL 스키마 관리](#postgresql-스키마-관리)를 따릅니다.

### 3. 수집 대상 등록 및 실행

```bash
uv run crawlctl add https://news.example.com/economy --interval 300
uv run crawlctl run-due
```

계속 실행하려면 `uv run article-crawling-worker`를 실행합니다. Worker와 일회 실행은
등록된 대상의 실행 시각과 lease를 공유합니다.

### 4. 종료

Worker를 `Ctrl-C`로 종료한 뒤 로컬 PostgreSQL도 내립니다.

```bash
docker compose down
```

DB 데이터까지 제거하는 경우에만 `docker compose down -v`를 사용합니다.

## ChatGPT 데스크톱 / Codex 하네스

ChatGPT 데스크톱의 Codex 또는 Codex CLI에서 이 저장소를 열면 [AGENTS.md](AGENTS.md)의 프로젝트 지침을 불러옵니다. 새 세션에서 `$article-crawling-verify`로 변경 검증을 시작할 수 있고, 릴리스는 `$release`로 명시적으로 호출합니다. Codex CLI에서는 `/skills`에서 `release`를 선택할 수도 있습니다.

수집 구간과 lease는 [Application 작업 지침](src/crawling_mcp/application/AGENTS.md)에서,
HTTP·Chromium과 Iceberg·PostgreSQL은 [Outbound 작업 지침](src/crawling_mcp/adapters/outbound/AGENTS.md)에서 확인합니다.

신뢰한 프로젝트에서 CLI의 `/hooks`를 열어 [PreToolUse 훅](.codex/hooks.json)의 변경된 정의를
검토하고 신뢰하면 훅이 활성화됩니다. 훅은 일반적인 셸 명령에서 환경·인증 세션 파일의 직접
참조, 비밀값을 포함할 수 있는 Compose 설정 출력, 수집 실행과 Alembic DB 변경을 차단합니다.
구성은 `docker compose config --quiet`로 확인하고 로컬 `test-site`는 단독으로 시작할 수 있습니다.
훅은 `git`과 `python3`를 사용합니다. 파일 권한과 서비스 접근 제어는 실행 환경에서 관리합니다.

하네스는 ClusterDoctor의 작업 지침, 검증·릴리스 스킬, 운영 명령 보호 훅 구조를 이 저장소에 맞춰 옮겼습니다. [ClusterDoctor 하네스](https://github.com/BaektotheFuture98/ClusterDoctor/tree/bac01c112c834226f79df671e05cbf541525d983/.claude)

## 사용 예

언론사별로 섹션 목록 URL을 하나씩 등록합니다. 한 URL이 한 수집 대상입니다.
등록한 목록을 탐색하면서 기사 URL을 찾고 발행 시각과 본문을 추출합니다.

```bash
uv run crawlctl add https://news.example.com/economy --interval 300 --mode auto
uv run crawlctl targets
```

여러 섹션은 UTF-8 텍스트 파일에 한 줄에 URL 하나씩 적고 한 번에 등록할 수 있습니다.
빈 줄과 `#`로 시작하는 줄은 건너뜁니다. 가져오기를 반복하면 URL이 같은 대상은 기존
설정과 실행 상태를 그대로 사용합니다. 파일은 등록할 때만 읽고, Worker와 배치는
PostgreSQL에 등록된 대상을 조회합니다.

```text
https://news.example.com/politics
https://news.example.com/economy
https://news.example.com/world
```

```bash
uv run crawlctl import sections.txt --interval 300
uv run crawlctl update TARGET_UUID --interval 600
uv run crawlctl run TARGET_UUID
uv run crawlctl status --target-id TARGET_UUID
uv run crawlctl article ARTICLE_UUID
```

`TARGET_UUID`에는 수집 대상 ID를, `ARTICLE_UUID`에는 Iceberg에 저장된 기사 ID를 입력합니다.
`status`는 대상의 현재 상태와 다음 실행 시각을 반환합니다. 전체 본문은 `article`에서 조회합니다.
명령 결과는 stdout의 JSON으로, 실행 로그는 stderr로 출력합니다.

cron 같은 외부 스케줄러에서는 `uv run crawlctl run-due`를 반복 실행합니다. 한 번에
`ARTICLE_CRAWLING_WORKER_BATCH_SIZE` 범위의 수집 대상을 처리하고 종료합니다. 결과에는
완료된 대상이 들어가고 실패한 대상은 `crawlctl status`와 로그에서 확인할 수 있습니다.

## 동작 과정

1. Worker가 `FOR UPDATE SKIP LOCKED`로 due target 한 건을 claim합니다.
2. target watermark, lag, overlap으로 이번 `CollectionWindow`를 계산합니다.
3. 실행 중 lease를 주기의 약 1/3 간격으로 갱신합니다.
4. 기본 `auto` 모드는 HTTP부터 시도합니다. 페이지가 JavaScript 렌더링을 요구하거나
   기사 본문을 추출할 수 없으면 Playwright Chromium에서 해당 URL을 다시 읽습니다.
   `http`는 HTTP만 사용하고 `browser`는 Chromium으로 시작합니다.
5. `ArticleExtractor`가 JSON-LD, OpenGraph, semantic article에서 후보를 추출합니다.
6. `published_at`이 윈도우 밖이거나 timezone이 없으면 건너뜁니다.
7. canonical URL로 잠금을 잡고 Iceberg에 처음 보는 기사를 저장합니다.
8. 현재 lease 소유자가 성공 시 대상의 다음 실행 시각과 watermark를 갱신합니다. 실패하면
   watermark를 유지하고 exponential backoff로 계산한 재시도 시각을 저장합니다.

한 target의 실패는 다음 target 실행을 중단하지 않습니다. 실행별 집계는 Worker 로그와
`crawlctl run`·`run-due`의 실행 결과에서 확인할 수 있습니다.

## 기사 저장 설정

Iceberg REST 카탈로그는 테이블 메타데이터를 관리하고, Garage는 데이터 파일과 메타데이터 파일을 S3 버킷에 저장합니다.

| `.env` 키 | 역할 |
| --- | --- |
| `ARTICLE_CRAWLING_ICEBERG_CATALOG_URI` | Iceberg REST 카탈로그 주소 |
| `ARTICLE_CRAWLING_ICEBERG_WAREHOUSE` | REST 카탈로그의 warehouse 식별자 또는 경로 |
| `ARTICLE_CRAWLING_ICEBERG_TABLE` | 테이블 식별자. 예를 들어 `news.crawled_article` |
| `ARTICLE_CRAWLING_ICEBERG_TABLE_LOCATION` | 선택 사항. 예를 들어 `s3://warehouse/news/crawled_article` |
| `ARTICLE_CRAWLING_ICEBERG_S3_ENDPOINT` | Garage S3 API 주소 |
| `ARTICLE_CRAWLING_ICEBERG_S3_REGION` | Garage의 S3 리전 |
| `ARTICLE_CRAWLING_ICEBERG_S3_ACCESS_KEY_ID`, `ARTICLE_CRAWLING_ICEBERG_S3_SECRET_ACCESS_KEY` | 해당 버킷을 사용할 Garage 자격 증명 |

기존 테이블은 카탈로그에 등록된 위치를 사용합니다. `TABLE_LOCATION`을 지정하면 첫 기사
저장 시 지정 경로에 테이블을 만들 수 있습니다. 카탈로그 namespace와 Garage 버킷은
미리 생성합니다. 기존 테이블의 위치와 설정이 다르면 저장을 중단합니다. 테이블은
문자열 `id`, `canonical_url`, `title`, `content`, `reporter`, `publisher`와 UTC 타임스탬프
`published_at`을 저장합니다.

Iceberg에 저장한 뒤 대상 상태 갱신에 실패하면, 재처리 시 canonical URL을 기준으로 기존 기사 행을 재사용합니다.

## PostgreSQL 접속 설정

호스트에서 `crawlctl`이나 Worker를 실행할 때는 프로젝트 루트의 `.env`에 다음과 같이 설정합니다.

```dotenv
ARTICLE_CRAWLING_REPOSITORY=postgres
ARTICLE_CRAWLING_POSTGRES_DSN=postgresql+asyncpg://crawler:crawler@127.0.0.1:54329/crawling
ARTICLE_CRAWLING_POSTGRES_TABLE=public.crawl_target
```

DSN의 `/crawling`은 데이터베이스 이름입니다. `ARTICLE_CRAWLING_POSTGRES_TABLE`은 그 DB 안의
수집 대상 테이블을 지정합니다. 기본값은 `crawl_target`이며, `news_targets`처럼 테이블명만 쓰거나
`public.news_targets`처럼 `스키마.테이블명`을 쓸 수 있습니다. 이름에는 소문자, 숫자, 밑줄을
사용할 수 있고 첫 글자는 소문자 또는 밑줄이어야 합니다.

기본 Docker Compose의 Worker는 `postgres:5432/crawling`으로 접속하고 테이블명은 같은 `.env`에서
읽습니다. Iceberg의 기사 테이블은 `ARTICLE_CRAWLING_ICEBERG_TABLE`로 별도로 지정합니다.

## PostgreSQL 스키마 관리

PostgreSQL은 수집 대상 테이블 하나에 URL, 수집 주기, 다음 실행 시각, 재시도 상태를 저장합니다.
PostgreSQL 18의 `uuidv7()`이 수집 대상 ID를 생성합니다. Iceberg 기사 ID는 canonical URL에서
파생한 UUIDv5입니다.

새 DB에는 [초기 스키마 SQL](sql/postgres/schema.sql)을 한 번 적용합니다. 지정한 테이블은 CLI나
Worker를 시작하기 전에 준비합니다.

예를 들어 초기 SQL로 만든 `public.crawl_target`의 이름을 바꿔서 사용할 수 있습니다.

```sql
ALTER TABLE public.crawl_target RENAME TO news_targets;
```

```dotenv
ARTICLE_CRAWLING_POSTGRES_TABLE=public.news_targets
```

운영 DB의 스키마를 변경할 때는 배포 전에 해당 DB에 변경 SQL을 직접 적용합니다. 새 설치에
반영하려면 초기 스키마 SQL과 Python의 [테이블 정의](src/crawling_mcp/adapters/outbound/persistence/postgres/schema.py)도 갱신합니다.

기존 DB의 `crawl_target`이 현재 스키마와 같으면 그대로 사용합니다. 새 버전으로 전환한 뒤
이전 실행 이력과 발견 기록을 삭제하려면 [정리 SQL](sql/postgres/drop_legacy_tables.sql)을 직접 실행합니다.
이 SQL은 `crawl_run`과 `article_discovery`의 데이터를 삭제하므로 보관할 데이터는 먼저 백업합니다.

`crawl_target`에 watermark, lag, overlap 컬럼이 없는 이전 DB는 과거 리비전이 포함된 커밋
`465cbcf4dbda4164cfa8e73fad1a3654175e8ad1`에서 대상 DB를 지정해 `uv run alembic upgrade head`를
한 번 실행한 뒤 전환합니다. 기존 PostgreSQL 기사 본문은 별도 데이터 이관을 통해 Iceberg에서 조회할 수 있습니다.

## Docker 전체 실행

```bash
cp .env.example .env
docker compose up -d --wait postgres
docker compose exec -T postgres psql -U crawler -d crawling -v ON_ERROR_STOP=1 < sql/postgres/schema.sql
docker compose up -d crawler-worker
docker compose ps
```

위 SQL 명령은 새 DB를 준비할 때 한 번 실행합니다. 스키마가 준비되면 Worker를 시작합니다.
Iceberg REST 카탈로그와 Garage는 별도로 준비하고, 컨테이너에서 접속 가능한 주소를 `.env`에 설정합니다.

개발용 인증 test site는 명시적인 test profile에서만 시작합니다.

```bash
docker compose -f docker-compose.yml -f docker-compose.test.yml \
  --profile test up -d test-site
```

## 인증 프로필

`config/auth_profiles.yaml`에는 secret 값이 아닌 환경변수 참조만 둡니다.

```yaml
profiles:
  example-reader:
    domain: example.com
    adapter: example_login
    username_env: EXAMPLE_USERNAME
    password_env: EXAMPLE_PASSWORD
    storage_state_path: data/auth/example-reader.json
```

```dotenv
EXAMPLE_USERNAME=reader
EXAMPLE_PASSWORD=replace-me
```

`--auth-profile`에는 프로필 이름을 전달합니다. storage state는 지정된 auth root
아래 JSON만 허용하며 path traversal을 거부합니다.

## 새 사이트 Adapter 추가

기사 추출 규칙이 사이트마다 다르면
`adapters/outbound/extraction/articles/`에 `ArticleExtractor` 구현을 추가하고
`bootstrap/composition.py`의 registry에 exact domain으로 등록합니다. 로그인 사이트라면
`adapters/outbound/authentication/`에 `AuthenticationAdapter`도 추가합니다.

Application use case나 CLI에 사이트별 selector를 넣지 않습니다.

## 테스트와 품질 검사

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src/crawling_mcp
uv run pytest
```

전용 로컬 PostgreSQL과 SQLite 기반 Iceberg 카탈로그를 사용하는 저장소 통합 테스트입니다.
테스트가 수집 상태 테이블을 초기화하므로 테스트 전용 DB를 사용합니다.

```bash
docker compose up -d --wait postgres
docker compose exec -T postgres psql -U crawler -d crawling -v ON_ERROR_STOP=1 < sql/postgres/schema.sql
ARTICLE_CRAWLING_RUN_STORAGE_INTEGRATION=1 \
  uv run pytest -q -m integration tests/integration/test_postgres_article_discovery.py
docker compose down
```

전체 integration marker는 로컬 test site와 Chromium을 사용할 수 있습니다.

```bash
uv run pytest -m integration
```

## 보안 및 제한

- HTTP/HTTPS만 허용하고 URL user-info 및 위험 scheme을 거부합니다.
- DNS의 모든 A/AAAA 응답을 검사하고 private, loopback, link-local, metadata IP를 기본
  차단합니다.
- HTTP와 Chromium 트래픽은 검증된 egress 경로를 사용합니다.
- 응답 크기, 링크 수, 요청 시간, 재시도, 전체 job 시간, 동시성을 제한합니다.
- password, cookie, Authorization, token, storage state는 로그와 실패 artifact에서
  마스킹합니다.
- robots.txt 준수는 기본값이지만 법적 권한이나 사이트 이용약관 검토를 대신하지 않습니다.
- CAPTCHA, MFA, SSO, device approval을 우회하지 않습니다.
- 과거 기사 backfill, 기사 수정 감지, 삭제 감지, snapshot/history, Kafka/outbox는 현재 범위에
  포함하지 않습니다.
