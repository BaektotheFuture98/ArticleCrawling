# Outbound adapter 작업 지침

- `auto`는 HTTP에서 시작한다. 기사 본문이 필요하지만 HTTP HTML에서 추출되지 않으면 같은 URL을 Chromium으로 한 번 다시 읽는다. 모드 전환 후에도 robots 정책, URL 검증과 브라우저 egress 검증을 유지한다. 인증 세션은 프로필의 등록 도메인과 작업별 BrowserContext에 한정한다.
- `persistence/iceberg.py`는 Garage의 Iceberg 테이블에 기사를 저장한다. 같은 canonical URL은 여러 수집 대상이 공유하며, 수집 경로는 최초 저장된 본문을 유지한다. PostgreSQL은 발견 관계, 실행 이력, 대상 상태를 관리한다.
- 수집 경로는 PostgreSQL의 canonical URL별 잠금 아래 Iceberg 저장을 마친 뒤 PostgreSQL 발견 기록을 커밋한다. 두 저장소 사이에서 실패해 재시도할 때 기존 기사를 재사용할 수 있어야 한다.
- 브라우저와 egress 변경은 로컬 HTTP fixture, Iceberg 테이블 동작은 SQLite 카탈로그 fixture, PostgreSQL 스키마·잠금은 전용 테스트 DB로 검증한다. 명령은 [README 검증 절차](../../../../README.md#테스트와-품질-검사)를 따른다.
