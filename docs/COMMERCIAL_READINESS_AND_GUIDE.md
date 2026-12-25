# SEO TOP AUDIT — Commercial Readiness & Operations Guide

## 1. Overview
**SEO TOP AUDIT** is a local-first Windows desktop SEO auditing and intelligence platform built with **Tauri 2 (Rust)**, **React 19 + TypeScript**, **Python >=3.12**, and **SQLite** (schema `v5`).

No Google Search Console, Google Analytics, Gmail, CMS, FTP, or paid API accounts are required.

## 2. Storage Architecture (All Data on `D:`)
By default, all writable data is stored under `D:\SEO-Audit\`:
- `data/seo_audit.db` — SQLite database (`v1`–`v5`, additive migrations preserve all history)
- `reports/` — Generated Client and Developer PDF reports
- `exports/` — CSV, TSV, JSON, XLSX, HTML, comparison, and keyword exports
- `backups/` — Timestamped database backups and `MANIFEST.json` SHA-256 records
- `logs/` — Engine runtime logs

Environment overrides: `SEO_AUDIT_DATA_DIR`, `SEO_AUDIT_DB_PATH`, `SEO_AUDIT_REPORTS_DIR`, `SEO_AUDIT_EXPORTS_DIR`, `SEO_AUDIT_LOGS_DIR`, `SEO_AUDIT_CACHE_DIR`.

## 3. Running From Source
1. Python engine: `.venv\Scripts\python.exe -m pip install -e ".[dev]"`
2. Frontend: `npm --prefix app install`
3. Run tests:
   - Python: `.venv\Scripts\python.exe -m pytest -q`
   - Frontend: `npm.cmd --prefix app test`
   - TypeScript: `node app/node_modules/typescript/bin/tsc --noEmit -p app/tsconfig.json`
4. Start desktop dev shell: `npx tauri dev` (inside `app/`)

## 4. Intelligence Modules & Provenance Rules (Phases 06–14)
- **Target Country & Language:** Optional ISO 3166-1 alpha-2 (`target_country`, e.g. `MA`, `FR`, `US`) and ISO 639-1 (`target_language`, e.g. `ar`, `fr`, `en`) on `CrawlConfig` and `audit_runs.config_json`.
- **Keyword Discovery (Phase 06):** Local extraction from titles, H1–H3, meta descriptions, URL slugs, internal anchor text, and main content. Optional YAKE!/RapidFuzz acceleration. Clearly marked `extracted_content`.
- **Keyword Metrics (Phase 07):** Search volume, KD, competition, CPC, and trends default to `unavailable` until imported via `import_keyword_metrics` or provided by an external adapter. **Never fabricated.**
- **SERP Intelligence (Phase 08):** Stores/analyzes lawful imported or provider-supplied SERP snapshots (`import_serp_snapshots`, `analyze_serp`). Returns `unavailable` when no snapshots exist.
- **Organic Visibility (Phase 09):** Transparent CTR curve applied **only** when both ranking position AND search volume exist (`local_estimate`); otherwise `unavailable`.
- **Competitor Intelligence & Keyword Gap (Phases 10–11):** Register competitor domains, compare crawled runs side by side, and detect missing, cannibalized, seed-missing, and weak-coverage opportunities.
- **Backlink Intelligence (Phase 12):** Imports external backlink datasets (`import_backlinks`). Internal links are **never** treated as backlinks.
- **SEO Strategy Engine (Phase 13):** Evidence-traceable short/medium/long-term action items linking real rule codes, keyword gaps, affected URLs, and verification steps.
- **Page & Content Optimization (Phase 14):** URL-specific checks (title, meta, H1, word count, readability, alt text, internal links, target keyword coverage) plus optional local **Ollama** suggestions (`http://localhost:11434`). Original crawled content is never modified.

## 5. Reporting & Scoring Consistency (Phase 15)
- **Authoritative Primary Score:** `compute_template_adjusted_score()` (exposed as `data.health_score`) is used across the dashboard, Client PDF, Developer PDF, and comparison views.
- Legacy `compute_health_score()` is retained solely for reference and must not override the primary score.
- Exports: PDF (Client & Developer), CSV, TSV, JSON, XLSX, HTML.

## 6. External Providers & Optional Local AI
- **No hardcoded keys, no mandatory cloud services.**
- Credentials are never committed or sent externally without explicit user configuration.
- Optional local AI via **Ollama**: install Ollama for Windows, pull a model (e.g. `ollama pull llama3.2`), and the engine detects `http://localhost:11434/api/tags` automatically.

## 7. Known Limitations
- Packaged Windows installer (`release/SEO-TOP-AUDIT-Setup.exe`) requires an interactive clean-Windows test and native save-dialog click verification.
- Headless Chrome JS rendering (`--headless=new --dump-dom`) requires a normal desktop session (restricted sandboxes return exit code `2147483651`, cleanly handled via static fallback).
- External search volumes, CPC, live SERPs, and complete backlink profiles require user-imported datasets or lawful external API providers.
- Frontend UI tabs specifically for the new Phases 06–14 intelligence handlers can be added progressively on top of the verified backend + bridge APIs without touching existing Site Audit / Compare workspaces.
