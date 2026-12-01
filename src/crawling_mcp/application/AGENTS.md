# Application 작업 지침

- CLI의 수동·배치 실행과 Worker의 예약 실행은 같은 `ArticleCollectionService`를 사용한다. 서비스는 `ports/`를 통해 I/O를 호출하고, 구현체는 `bootstrap/composition.py`에서 주입한다.
- 기사 수집 기준은 타임존을 포함한 발행 시각이다. `domain/collection/policies.py`가 계산한 시작 시각은 포함하고 종료 시각은 제외한다. 정상 완료한 실행만 watermark를 전진시킨다. 일부 페이지나 추출이 실패하면 watermark를 유지해 재시도할 수 있게 한다.
- 수집 대상의 현재 lease 소유자만 발견 기록을 쓰고 실행을 완료할 수 있다. 기사 쓰기 전 소유권을 확인하고, 완료 시 실행 이력과 watermark를 같은 PostgreSQL 트랜잭션에 반영한다.
- `get_recent_articles`에는 기사 메타데이터만 포함한다. 본문은 `get_article`에서 조회한다.
- 수집 구간·lease·재시도 변경은 `tests/unit/test_article_collection_service.py`, 대상 설정과 조회 변경은 `tests/unit/test_collection_queries.py`에서 확인한다.
