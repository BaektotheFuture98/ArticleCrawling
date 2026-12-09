# Application 작업 지침

- CLI의 수동·배치 실행과 Worker의 예약 실행은 같은 `ArticleCollectionService`를 사용한다. 서비스는 `ports/`를 통해 I/O를 호출하고, 구현체는 `bootstrap/composition.py`에서 주입한다.
- 기사 수집 기준은 타임존을 포함한 발행 시각이다. `domain/collection/policies.py`가 계산한 시작 시각은 포함하고 종료 시각은 제외한다. 직전 수집 시도에서 5분 겹치는 구간을 확인한다.
- 대상 잠금을 보유한 실행만 기사를 저장하고 대상의 실행 상태를 갱신할 수 있다. 성공과 실패 모두 시도가 끝난 시각을 잠금 트랜잭션에 반영한다.
- `get_crawl_status`는 대상의 현재 상태를 읽고, `get_article`은 Iceberg에서 기사와 본문을 조회한다.
- 수집 구간·대상 잠금·정기 실행 변경은 `tests/unit/test_article_collection_service.py`, 대상 설정과 조회 변경은 `tests/unit/test_collection_queries.py`에서 확인한다.
