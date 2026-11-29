---
name: crawl-mcp-release
description: Use when explicitly invoked to prepare a Crawl_MCP release or review a requested branch, version, or tag for release.
---

# Crawl_MCP 릴리스

1. `git status --short`, 현재 브랜치, 대상 브랜치와 기존 태그를 확인한다. 작업 중인 변경이 릴리스 범위에 섞이지 않도록 확인한다.
2. 대상 브랜치나 직전 릴리스 태그와 변경 범위를 비교하고 [변경 검증 스킬](../crawl-mcp-verify/SKILL.md)로 검증한다.
3. `pyproject.toml`과 변경 내용을 기준으로 버전을 검토한다. MCP 도구 계약, 설정, 이미지, PostgreSQL 마이그레이션에 영향이 있으면 릴리스 요약에 포함한다.
4. 검증 결과와 대상 브랜치, 버전, 태그를 보고한다. 사용자 요청에서 승인한 병합, 버전 변경, 태그, push만 수행한다. 누락된 대상이나 운영 확인이 필요한 항목이 있으면 실행 전에 확인한다.
