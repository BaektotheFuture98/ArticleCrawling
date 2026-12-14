# ArticleCrawling

등록된 언론사 섹션에서 새로 발행된 기사를 수집해 Garage(S3)의 Iceberg 테이블에 저장합니다.
PostgreSQL에는 수집 대상 URL과 마지막 시도 시각을 저장합니다. `crawlctl`로 대상을 등록하고
수집을 실행합니다. 정기 실행은 Kubernetes CronJob에 등록합니다.

## 수집 계약

- 기준은 기사 수정 시각이 아니라 `published_at`입니다.
- `start <= published_at < end`인 기사만 수집합니다.
- `published_at`이 없거나 timezone offset이 없는 후보는 신뢰할 수 없는 시각으로 보고
  저장하지 않습니다.
- canonical URL이 같은 기사는 전체 target에서 Iceberg에 한 건만 저장합니다.
- 이미 저장된 URL을 다시 보더라도 기사 본문을 수정하지 않습니다.

수집 구간은 다음과 같습니다.

```text
end   = 현재 시각 - 30초
base  = 직전 수집 시도가 끝난 시각 또는 첫 실행의 현재 시각
start = base - 5분 30초
```

첫 실행은 최근 5분의 발행 구간을 확인합니다. 이후에는 직전 시도 시점을 기준으로 5분을 겹쳐
늦게 노출된 기사도 다시 확인합니다. Iceberg는 canonical URL로 중복을 확인합니다.
실패가 반복되어 겹치는 시간 범위를 벗어난 기사는 다음 실행에서 누락될 수 있습니다.

## 아키텍처

`crawlctl run-all`은 `main.py`에서 시작합니다. `cli.py`가 명령을 해석하고
`pipeline.py`가 활성 대상을 한 건씩 잠가 수집합니다.

```text
활성 대상 조회 → 대상 잠금 및 수집 구간 계산 → Chromium 탐색
    → 기사 추출 → 발행 시각 필터 → 중복 확인 및 Iceberg 저장
    → PostgreSQL에 마지막 시도 시각 기록
```

```text
src/article_crawler/
├── main.py            # CLI 실행 진입점, JSON 출력과 종료 코드
├── cli.py             # 명령 인수 검증과 서비스 호출
├── pipeline.py        # 배치 수집과 대상별 처리 순서
├── target_commands.py # 대상 등록, 설정 변경 및 조회
├── config.py          # 환경변수 설정
├── composition.py     # 브라우저, 저장소, 서비스 연결
├── crawler/          # Chromium 탐색, URL 및 네트워크 검증
├── extractors/       # 페이지 및 기사 추출
├── repositories/     # PostgreSQL 및 Iceberg 접근
├── models/           # 기사, 수집 대상 및 발행 시각 규칙
├── protocols/        # 수집과 저장에 사용하는 인터페이스
└── auth/             # 인증 프로필과 세션
```

수집 순서는 `pipeline.py`에서 읽을 수 있습니다. 저장소와 추출기는 `composition.py`에서 연결하며,
테스트에서는 같은 인터페이스에 메모리 저장소를 연결합니다. 모델은 이 계층들의 구현을 참조하지 않습니다.

## 요구 사항

- Python 3.12 이상
- [uv](https://docs.astral.sh/uv/)
- Docker Desktop 또는 호환 Docker Engine
- Playwright Chromium. 목록 탐색과 기사 본문 로딩에 사용
- 지속 기사 수집에는 Iceberg REST 카탈로그와 Garage 버킷

## 가장 빠른 로컬 실행

### 1. 의존성 설치

```bash
uv sync --locked
uv run playwright install chromium
cp .env.example .env
```

`.env.example`에는 로컬 PostgreSQL 접속 주소와 기본 테이블 `crawl_target`이 설정돼 있습니다.
CLI를 실행하기 전에 [PostgreSQL 접속 설정](#postgresql-접속-설정)을 확인하고,
`.env`에 [Iceberg 기사 저장 설정](#기사-저장-설정)을 입력합니다.
브라우저 같은 옵션은 [설정 모델](src/article_crawler/config.py)의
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
uv run crawlctl add https://news.example.com/economy --publisher "예시신문"
uv run crawlctl run-all
```

등록 직후 수집할 수 있습니다. `run-all`은 활성 대상을 한 번씩 처리한 뒤 종료합니다.
정기 실행 주기는 [Kubernetes CronJob](#kubernetes-cronjob)에 설정합니다.

### 4. 종료

수집이 끝나면 로컬 PostgreSQL을 내립니다.

```bash
docker compose down
```

DB 데이터까지 제거하는 경우에만 `docker compose down -v`를 사용합니다.

## ChatGPT 데스크톱 / Codex 하네스

ChatGPT 데스크톱의 Codex 또는 Codex CLI에서 이 저장소를 열면 [AGENTS.md](AGENTS.md)의 프로젝트 지침을 불러옵니다. 새 세션에서 `$article-crawling-verify`로 변경 검증을 시작할 수 있고, 릴리스는 `$release`로 명시적으로 호출합니다. Codex CLI에서는 `/skills`에서 `release`를 선택할 수도 있습니다.

수집 구간과 대상 잠금은 [수집 작업 지침](src/article_crawler/AGENTS.md)에서,
Chromium·네트워크 정책과 Iceberg·PostgreSQL은 [크롤러 작업 지침](src/article_crawler/crawler/AGENTS.md)에서 확인합니다.

신뢰한 프로젝트에서 CLI의 `/hooks`를 열어 [PreToolUse 훅](.codex/hooks.json)의 변경된 정의를
검토하고 신뢰하면 훅이 활성화됩니다. 훅은 일반적인 셸 명령에서 환경·인증 세션 파일의 직접
참조, 비밀값을 포함할 수 있는 Compose 설정 출력과 수집 실행을 차단합니다.
구성은 `docker compose config --quiet`로 확인하고 로컬 `test-site`는 단독으로 시작할 수 있습니다.
훅은 `git`과 `python3`를 사용합니다. 파일 권한과 서비스 접근 제어는 실행 환경에서 관리합니다.

하네스는 ClusterDoctor의 작업 지침, 검증·릴리스 스킬, 운영 명령 보호 훅 구조를 이 저장소에 맞춰 옮겼습니다. [ClusterDoctor 하네스](https://github.com/BaektotheFuture98/ClusterDoctor/tree/bac01c112c834226f79df671e05cbf541525d983/.claude)

## 사용 예

언론사별로 섹션 목록 URL을 하나씩 등록합니다. 한 URL이 한 수집 대상입니다.
등록한 목록을 탐색하면서 기사 URL을 찾고 발행 시각과 본문을 추출합니다.

```bash
uv run crawlctl add https://news.example.com/economy
uv run crawlctl targets
```

`--publisher`는 선택 사항이며 수집 대상의 언론사명을 저장합니다. 등록 후에는
`crawlctl update 42 --publisher "예시신문"`으로 바꾸고 `--clear-publisher`로 비울 수 있습니다.

여러 섹션은 UTF-8 텍스트 파일에 한 줄에 URL 하나씩 적고 한 번에 등록할 수 있습니다.
빈 줄과 `#`로 시작하는 줄은 건너뜁니다. 가져오기를 반복하면 URL이 같은 대상은 기존
설정과 실행 상태를 그대로 사용합니다. 파일은 등록할 때만 읽고, 수집 명령은
PostgreSQL에 등록된 대상을 조회합니다.

```text
https://news.example.com/politics
https://news.example.com/economy
https://news.example.com/world
```

```bash
uv run crawlctl import sections.txt
uv run crawlctl update 42 --no-enabled
uv run crawlctl update 42 --enabled
uv run crawlctl run 42
uv run crawlctl status --target-id 42
uv run crawlctl article 'https://example.com/news/view?idxno=42'
```

`42`에는 `add` 또는 `targets`가 반환한 정수 ID를 넣습니다. `article`에는 기사의 canonical URL을 전달합니다.
`status`는 활성화 여부와 마지막 수집 시도 시각을 포함한 대상 정보를 반환합니다.
전체 본문은 `article`에서 조회합니다.
명령 결과는 stdout의 JSON으로, 실행 로그는 stderr로 출력합니다.

`crawlctl run-all`은 시작 시 PostgreSQL에서 활성 대상 ID를 조회해 순서대로 한 번씩 처리합니다.
다른 실행이 잠갔거나 그사이 비활성화된 대상은 건너뜁니다. JSON 결과의 `completed`, `failed`,
`skipped_target_ids`에 처리 결과가 들어갑니다. 대상이 실패해도 나머지를 처리한 뒤 종료 코드 1을 반환합니다.

### 누락 구간 재확인

```bash
uv run crawlctl run 42 --since 2026-08-10T00:00:00Z --until 2026-08-10T01:00:00Z
```

두 옵션은 반드시 시간대가 포함된 ISO 8601 값으로 함께 전달합니다. 시작 시각은 포함하고
종료 시각은 제외합니다. 대상 잠금을 획득한 뒤 현재 목록에서 해당 구간에 발행된 기사만
다시 확인합니다. 이미 목록에서 사라진 기사는 찾지 못할 수 있습니다. 이 명령은 정기 실행의
`last_crawled_at`과 기존 기사 본문을 유지합니다. 저장된 오추출 본문을 교정할 때는 원본과
수집 시각을 확인하고 별도 테이블에 검증한 뒤 전환합니다.

## 동작 과정

1. 수집 명령이 `FOR UPDATE SKIP LOCKED`로 실행할 대상 한 건을 잠급니다. 그 시도가 끝나거나 연결이 끊기면 잠금이 해제됩니다.
2. 직전 시도 시각과 현재 시각으로 이번 `CollectionWindow`를 계산합니다.
3. Playwright Chromium으로 목록과 기사를 엽니다. 같은 사이트에서 기사 상세 URL 패턴을
   일반 링크와 메뉴보다 먼저 탐색하고 같은 우선순위 안에서는 페이지 순서를 유지합니다.
   기본 한도는 시작 페이지를 포함한 20페이지입니다. 기사 본문이 비어 있으면 같은 탭에서 요청 제한 시간
   안에 최대 5초 동안 본문 텍스트를 기다립니다. 그 뒤에도 비어 있으면 페이지 실패로 기록합니다.
4. 렌더링 확인과 추출에 같은 본문 판별 규칙을 사용합니다. JSON-LD와 본문 전용 영역,
   매체별 영역을 확인하고 후보가 부적합하면 보조 선택자와 `article`을 확인합니다.
   메뉴·광고 등을 제거하고 문단 수, 길이, 링크 비율을 평가합니다. 단신도 수집합니다.
5. 발행 시각이 없거나 시간대를 알 수 없거나 수집 구간 밖이면 건너뜁니다.
   기사에서 언론사명을 찾지 못하면 수집 대상의 `publisher`를 사용합니다. 양쪽 모두 없으면
   해당 기사를 저장하지 않고 대상 실행을 추출 실패로 기록합니다.
6. 대상별로 최대 20건씩 묶어 canonical URL 순서로 잠금을 획득합니다. 기존 키를 한 번에
   조회하고 신규 기사만 Iceberg에 저장합니다. 일부 페이지가 실패해도 확보한 후보는 적재를 시도합니다.
7. 시도가 끝나면 `last_crawled_at`을 기록합니다. 실패한 대상이 활성 상태이면 다음 CronJob 실행에서 다시 시도합니다.

완료·실패 로그의 `quality`에는 후보 수(`candidates`), 후보가 없는 페이지 수
(`pages_without_candidate`), 후보에서 누락된 선택 필드 수(`missing_필드명`),
구간 내 언론사명 누락 수(`missing_publisher`), 서로 다른 URL 사이의 동일 본문 재관측 수
(`repeated_body`)가 기록됩니다. 발생하지 않은 항목은 생략합니다. 목록 페이지도 후보가 없는
페이지 수에 포함됩니다. 같은 본문은 집계만 하고 URL이 다르면 각각 보존합니다.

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
미리 생성합니다. 기존 테이블의 위치와 설정이 다르면 저장을 중단합니다. 테이블과 `article` JSON은 다음 필드를 사용합니다.

| 컬럼 | Iceberg 타입 | 필수 | 의미 |
| --- | --- | --- | --- |
| `canonical_url` | string | 예 | 대표 URL과 논리적 식별 키 |
| `ar_title` | string | 예 | 기사 제목 |
| `ar_content` | string | 예 | 기사 본문 |
| `reporter` | list<string> | 아니요 | 작성자가 한 명이어도 배열 |
| `publisher` | string | 예 | 언론사명 |
| `published_at` | timestamptz | 아니요 | 최초 발행 시각 |
| `category` | string | 아니요 | 대분류 |
| `subcategory` | string | 아니요 | 소분류 |
| `collected_at` | timestamptz | 예 | 기사 후보를 추출한 시각 |
| `ingested_at` | timestamptz | 예 | 신규 행을 쓰기 직전에 생성한 시각 |

시각은 UTC로 저장하며 선택값을 얻지 못하면 NULL을 사용합니다. HTML의 `rel="canonical"`을
최종 페이지 URL 기준으로 해석하고, 없거나 유효하지 않으면 리디렉션 이후 URL을 사용합니다.
기존 추적 키와 프래그먼트를 제거하고 기사 번호 등 식별용 쿼리와 같은 키의 값 순서는 유지합니다.

**기존 테이블 전환** — UUID와 문자열 기자명을 사용한 이전 스키마는 자동 변환하지 않습니다.
배포 전에 새 테이블과 별도 저장 경로를 준비하거나 기존 데이터를 변환하고 검증한 뒤 전환합니다.
기존 행에 없는 수집 시각이나 언론사명은 확인 가능한 원본에서 확보해야 합니다.
스키마가 다르면 조회와 적재를 중단합니다. 모든 수집 인스턴스가 같은 PostgreSQL에서
대표 URL별 트랜잭션 잠금을 사용해야 합니다. 다른 쓰기 경로에는 Iceberg가 유일성을 보장하지 않습니다.

Iceberg에 저장한 뒤 대상 상태 갱신에 실패하면, 재처리 시 canonical URL을 기준으로 기존 기사 행을 재사용합니다.

### 기존 기사 교정 및 이관

[stage_articles](src/article_crawler/repositories/article_migration.py)는 운영 수집과 분리한
일회성 이관 함수입니다. 수집 작업을 중지하고 원본 스냅샷을 보존한 뒤 쓰기 대상이
새 테이블인지 확인합니다. 아래 예시는 이관용 PyIceberg 카탈로그 객체를 사용합니다.

```python
from article_crawler.repositories.article_migration import stage_articles

changes = {
    "https://example.com/article/42": {
        "collected_at": "2026-08-10T00:45:00Z",
        "ar_content": "검토가 끝난 예시 본문입니다.",
    }
}
count = stage_articles(catalog, "news.legacy", "news.reviewed", changes)
```

전체 원본을 읽어 이전 제목·본문·기자명 형식을 변환하고, 검토된 수정값을 URL별로 적용합니다.
원래 수집 시각이 없는 모든 행에는 근거가 있는 `collected_at`을 제공해야 합니다.
새 적재 시각은 이관 과정에서 생성합니다. 기존 목적지, 중복 키, 누락된 필수값,
원본에 없는 수정 키가 있으면 새 테이블을 게시하지 않습니다. 원본은 변경하지 않습니다.
카탈로그가 정한 새 위치와 건수, 대표 URL, 원문을 확인한 뒤 테이블 설정과 위치를 함께
전환하고 수집을 재개합니다. 전환 이전까지 자동으로 새 테이블을 사용하지 않습니다.

## PostgreSQL 접속 설정

호스트에서 `crawlctl`을 실행할 때는 프로젝트 루트의 `.env`에 다음과 같이 설정합니다.

```dotenv
ARTICLE_CRAWLING_REPOSITORY=postgres
ARTICLE_CRAWLING_POSTGRES_DSN=postgresql+asyncpg://crawler:crawler@127.0.0.1:54329/crawling
ARTICLE_CRAWLING_POSTGRES_TABLE=public.crawl_target
```

DSN의 `/crawling`은 데이터베이스 이름입니다. `ARTICLE_CRAWLING_POSTGRES_TABLE`은 그 DB 안의
수집 대상 테이블을 지정합니다. 기본값은 `crawl_target`이며, `news_targets`처럼 테이블명만 쓰거나
`public.news_targets`처럼 `스키마.테이블명`을 쓸 수 있습니다. 이름에는 소문자, 숫자, 밑줄을
사용할 수 있고 첫 글자는 소문자 또는 밑줄이어야 합니다.

기본 Docker Compose의 `crawler-job`은 `postgres:5432/crawling`으로 접속하고 테이블명은 같은 `.env`에서
읽습니다. Iceberg의 기사 테이블은 `ARTICLE_CRAWLING_ICEBERG_TABLE`로 별도로 지정합니다.

## PostgreSQL 스키마 관리

PostgreSQL은 수집 대상 테이블 하나에 `id`, `url`, `publisher`, `enabled`, `last_crawled_at`을 저장합니다.
수집 대상 ID는 PostgreSQL의 `BIGINT GENERATED ALWAYS AS IDENTITY`가 발급합니다.

새 DB에는 [초기 스키마 SQL](sql/postgres/schema.sql)을 한 번 적용합니다. 지정한 테이블은
수집 명령을 실행하기 전에 준비합니다.

예를 들어 초기 SQL로 만든 `public.crawl_target`의 이름을 바꿔서 사용할 수 있습니다.

```sql
ALTER TABLE public.crawl_target RENAME TO news_targets;
```

```dotenv
ARTICLE_CRAWLING_POSTGRES_TABLE=public.news_targets
```

운영 DB의 스키마를 변경할 때는 배포 전에 해당 DB에 변경 SQL을 직접 적용합니다. 새 설치에
반영하려면 초기 스키마 SQL과 Python의 [테이블 정의](src/article_crawler/repositories/postgres/schema.py)도 갱신합니다.

### 기존 수집 대상 테이블 전환

수집 실행과 CronJob 예약을 중지하고 대상 테이블을 백업합니다. 기존 ID가 UUID라면 먼저
[ID 전환 SQL](sql/postgres/migrate_crawl_target_identity.sql)을 한 번 실행합니다. 기존 URL과 수집
상태를 유지하고, UUID와 새 정수 ID의 매핑을 CSV로 기록합니다. 대상별 수집 주기,
브라우저 모드, 로그인 프로필, 크롤링 옵션은 이 단계에서 제거됩니다.

```bash
psql -X -h 127.0.0.1 -p 54329 -U crawler -d crawling -v ON_ERROR_STOP=1 -q --csv \
  -f sql/postgres/migrate_crawl_target_identity.sql > crawl-target-id-map.csv
```

예전 재시도 컬럼이 있는 테이블에는 [수집 상태 전환 SQL](sql/postgres/migrate_crawl_target_attempts.sql)을
한 번 실행합니다. 마지막 실패 시각이 마지막 성공보다 최신이면 `last_crawled_at`으로 옮긴 뒤,
이전 일정·재시도·잠금·기사 탐색 컬럼을 제거합니다.

```bash
psql -X -h 127.0.0.1 -p 54329 -U crawler -d crawling -v ON_ERROR_STOP=1 \
  -f sql/postgres/migrate_crawl_target_attempts.sql
```

기존 대상 테이블에 `publisher`가 없으면 [언론사명 추가 SQL](sql/postgres/migrate_crawl_target_publisher.sql)을
실행합니다. 기존 행의 언론사명은 `NULL`로 시작합니다.

```bash
psql -X -h 127.0.0.1 -p 54329 -U crawler -d crawling -v ON_ERROR_STOP=1 \
  -f sql/postgres/migrate_crawl_target_publisher.sql
```

`crawl_target` 외의 이름을 쓰는 경우 각 명령의 `psql` 앞에
`PGOPTIONS='-c article_crawling.target_table=public.news_targets'`를 붙입니다. 전환에 성공하면
수집을 다시 시작합니다. ID를 전환했다면 기존 스크립트의 대상 ID를 CSV에 나온 정수 ID로 바꿉니다.

기존 ID를 참조하는 외래 키가 있으면 전환 트랜잭션이 실패합니다. 이전 `crawl_run` 또는
`article_discovery`가 남아 있다면 보관할 내용을 백업한 뒤 [정리 SQL](sql/postgres/drop_legacy_tables.sql)로
해당 테이블을 삭제할 수 있습니다.

`crawl_target`에 watermark, lag, overlap 컬럼이 없는 이전 DB는 전환 SQL을 실행하기 전에
현재 스키마를 확인하고 해당 버전에 맞는 전환 SQL을 준비합니다.
기존 PostgreSQL 기사 본문은 별도 데이터 이관을 통해 Iceberg에서 조회할 수 있습니다.

## Docker 전체 실행

```bash
cp .env.example .env
docker compose up -d --wait postgres
docker compose exec -T postgres psql -U crawler -d crawling -v ON_ERROR_STOP=1 < sql/postgres/schema.sql
docker compose run --build --rm crawler-job
```

위 SQL 명령은 새 DB를 준비할 때 한 번 실행합니다. `crawler-job`은 `crawlctl run-all`을 한 번 실행합니다.
Iceberg REST 카탈로그와 Garage는 별도로 준비하고, 컨테이너에서 접속 가능한 주소를 `.env`에 설정합니다.

개발용 인증 test site는 명시적인 test profile에서만 시작합니다.

```bash
docker compose -f docker-compose.yml -f docker-compose.test.yml \
  --profile test up -d test-site
```

## Kubernetes CronJob

PostgreSQL 스키마를 준비하고 클러스터에서 접근할 수 있는 PostgreSQL, Iceberg REST 카탈로그,
Garage 주소와 인증 정보를 `article-crawling-env` Secret에 준비합니다. 설정 키는
[.env.example](.env.example)을 참고합니다. 아래 예시의 이미지와 실행 주기를 배포 환경에 맞게 지정합니다.

```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: article-crawling
spec:
  schedule: "*/5 * * * *"
  concurrencyPolicy: Forbid
  jobTemplate:
    spec:
      backoffLimit: 0
      template:
        spec:
          restartPolicy: Never
          containers:
            - name: crawler
              image: registry.example.com/article-crawling:tag
              args: ["run-all"]
              envFrom:
                - secretRef:
                    name: article-crawling-env
```

예시는 5분마다 수집을 실행합니다. 같은 CronJob의 이전 Job이 실행 중이면 겹치는 실행을
건너뜁니다. 일부 대상이 실패한 Job의 전체 재실행도 비활성화합니다.
기존 상시 수집 프로세스가 있다면 종료한 뒤 CronJob으로 전환합니다.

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

프로필은 `crawlctl validate-session PROFILE`에서 점검할 수 있습니다. 등록된 수집 대상은 공개 페이지로
처리합니다. storage state는 지정된 auth root
아래 JSON만 허용하며 path traversal을 거부합니다.

## 새 사이트 Adapter 추가

기사 추출 규칙이 사이트마다 다르면
`extractors/articles/`에 `ArticleExtractor` 구현을 추가하고
`composition.py`의 registry에 exact domain으로 등록합니다. 로그인 사이트라면
`auth/`에 `AuthenticationAdapter`도 추가합니다.

수집 파이프라인이나 CLI에 사이트별 selector를 넣지 않습니다.

## 테스트와 품질 검사

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src/article_crawler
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
