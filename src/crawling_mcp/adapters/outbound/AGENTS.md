# Outbound adapter 작업 지침

- 페이지 탐색은 Chromium에서 수행한다. 기사로 판별되고 본문이 비어 있으면 같은 페이지에서 요청 제한 시간 안에 최대 5초 동안 본문 텍스트를 기다린다. robots 정책, URL 검증, HTTP와 브라우저 egress 검증을 유지한다. 인증 세션은 프로필의 등록 도메인과 작업별 BrowserContext에 한정한다.
- `persistence/iceberg.py`는 Garage의 Iceberg 테이블에 기사를 저장한다. 같은 canonical URL은 여러 수집 대상이 공유하며, 수집 경로는 최초 저장된 본문을 유지한다. PostgreSQL은 수집 대상과 현재 실행 상태를 설정된 대상 테이블에 저장한다. 기본 테이블 이름은 `crawl_target`이다.
- 수집 경로는 PostgreSQL의 canonical URL별 잠금 아래 Iceberg에 쓴다. 대상 상태를 갱신하기 전에 실패하면 재시도 시 Iceberg에 저장된 기사를 재사용할 수 있어야 한다.
- 브라우저와 egress 변경은 로컬 HTTP fixture, Iceberg 테이블 동작은 SQLite 카탈로그 fixture, PostgreSQL 스키마·잠금은 전용 테스트 DB로 검증한다. 명령은 [README 검증 절차](../../../../README.md#테스트와-품질-검사)를 따른다.
