---
name: release
description: Prepare or review an explicitly requested ArticleCrawling release, including branch scope, verification, versioning, and deployment implications.
---

# ArticleCrawling 릴리스

1. `git status --short`, 현재 브랜치, 릴리스 대상, 원격과 `v*` 태그를 확인한다. 직전 릴리스가 있으면 해당 태그와 릴리스 대상 사이의 커밋과 변경 파일을 기준으로 범위를 확인한다. 작업 중인 변경을 섞지 않는다.
2. [변경 검증 스킬](../article-crawling-verify/SKILL.md)로 범위를 검증한다. CLI 응답·환경변수·워커 동작·PostgreSQL/Alembic·Iceberg 테이블 위치의 호환성과 운영 영향을 확인한다.
3. 버전이 필요한 릴리스에는 SemVer를 사용한다. 호환되지 않는 계약은 major, 호환되는 기능은 minor, 호환되는 수정은 patch 후보다. 개발 하네스만 바뀌었다면 배포 버전이 필요한지 릴리스 요청을 기준으로 판단한다. 승인된 버전 변경은 `pyproject.toml`과 `uv.lock`을 함께 검증한다. 릴리스 노트에는 적용할 마이그레이션, 필요한 환경 설정과 데이터 호환성을 기록한다.
4. 사용자 요청에 포함된 병합·버전 변경·태그·push를 수행한다. 대상이나 버전이 모호하면 확인한다. 태그를 만들 때는 `vX.Y.Z` 형식을 사용한다. push를 요청받았으면 원격 브랜치와 태그 중 실제로 반영된 ref를 확인한다.
5. 릴리스 커밋, 버전과 태그, 적용한 검사와 미검증 사항을 보고한다.
