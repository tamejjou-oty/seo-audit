# Changelog

All notable changes to **SEO TOP AUDIT** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project aims to follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

> **Version metadata note:** Repository manifests (`pyproject.toml`, `app/package.json`, `app/src-tauri/Cargo.toml`, and `app/src-tauri/tauri.conf.json`) are now aligned to `2.0.3` locally (see `OPEN_SOURCE_READINESS_REPORT.md`). GitHub Release tag `2.0.1` still hosts `SEO.TOP.AUDIT_2.0.3_x64-setup.exe` until a dedicated `v2.0.3` release is published.

## [Unreleased]

### Added
- Open-source community documentation: `LICENSE` (MIT), `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `CHANGELOG.md`, `THIRD_PARTY_NOTICES.md`, `CITATION.cff`.
- GitHub issue templates, pull request template, and CI workflow under `.github/`.
- Redesigned `README.md` with accurate version, architecture, feature inventory, privacy notes, and verified developer commands.

## [2.0.3] - 2026-12-26

### Added
- Live animated green PDF generation progress bar with percentage, elapsed timer, current stage, and estimated duration (Dark and Light modes).
- Automated regression test covering 250+ long e-commerce URLs under a single issue code.

### Fixed
- Resolved ReportLab `LayoutError` (`tallest cell too large on page`) when generating Developer PDF reports for large e-commerce audits (Appendix N chunks long URL lists into page-safe rows and splits large tables cleanly).

*(Commit: `4d442ba`; Git tag: `v2.0.3`. Note: installer `SEO.TOP.AUDIT_2.0.3_x64-setup.exe` is currently attached to GitHub Release tag `2.0.1`.)*

## [2.0.1] - 2026-12-26

### Added
- Pro Suite v2, Sitebulb parity modules, integrations framework, automation scheduler/notifications, v2 PDF report sections, CLI (`engine/cli.py`), MCP server (`engine/mcp_server.py`), and expanded tests.
- Schema v5, multilingual (`EN` / `FR` / `AR`) NLP/clustering, country/language targeting, and CSV/JSON external metric imports.

*(Commit: `3a88dc6`; GitHub Release tag `2.0.1` was later pointed at `4d442ba`.)*

## [0.1.0] - 2026-12-25

### Added
- Initial public release commit with Tauri 2 + React + Python desktop architecture, SQLite storage, automated SEO analyzer, Client and Developer PDF reports (EN/FR/AR with RTL support), crawl comparison, and multi-format exports.

*(Commit: `2543305`; Git tag: `v0.1.0`.)*
