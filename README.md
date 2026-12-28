<p align="center">
  <img src="app/public/branding/seo-top-audit-logo.png" alt="SEO TOP AUDIT Logo" width="220" />
</p>

<h1 align="center">SEO TOP AUDIT</h1>

<p align="center">
  <strong>CRAWL · ANALYZE · OPTIMIZE</strong>
</p>

<p align="center">
  A free, open-source, local-first desktop SEO auditing application for <strong>Windows 10 / 11</strong>.<br />
  Built with <strong>Tauri 2</strong> (Rust), <strong>React + TypeScript + Vite</strong>, <strong>Python 3.12+</strong>, and <strong>SQLite</strong>.
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT" /></a>
  <a href="https://github.com/tamejjou-oty/seo-audit/releases"><img src="https://img.shields.io/badge/Version-v2.0.3-green.svg" alt="Version: v2.0.3" /></a>
  <img src="https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011%20x64-0078D4.svg" alt="Platform: Windows 10/11 x64" />
</p>

---

## Overview

**SEO TOP AUDIT** lets developers, students, agencies, freelancers, and site owners crawl websites they own or have permission to audit, detect technical SEO issues across **94 automated diagnostic rules**, inspect JavaScript-rendered pages locally, compare historical crawl runs, and export commercial-grade **Client** and **Developer** PDF reports (`EN` / `FR` / `AR` with RTL shaping).

Everything runs **100% locally** on your machine — no mandatory account, no cloud backend, and no subscription required.

> **Screenshots:** Application UI screenshots are not yet committed to the repository. Clean, anonymized screenshots (Dark & Light mode, Site Audit, PDF previews) are planned in the roadmap.

---

## Download & Install (Windows)

### Source Code (Recommended)

The complete **MIT-licensed source code** is available directly from this repository:

```powershell
git clone https://github.com/tamejjou-oty/seo-audit.git
cd seo-audit
```

Follow the **[Developer Setup](#developer-setup)** instructions below to install dependencies and run **SEO TOP AUDIT** (`v2.0.3`) locally from source.

### Prebuilt Windows Installer Status

> **Binary distribution notice:** A dedicated **`v2.0.3` GitHub Release** has not yet been published. A prebuilt Windows installer exists under the legacy `2.0.1` release tag, but its bundled PyInstaller sidecar includes optional `python-bidi` (`LGPL`), so public binary redistribution is **held pending LGPL compliance review** (see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) and [`OPEN_SOURCE_READINESS_REPORT.md`](OPEN_SOURCE_READINESS_REPORT.md)).
>
> For end users who want to inspect or verify the latest local `v2.0.3` Windows build checksum (`SEO.TOP.AUDIT_2.0.3_x64-setup.exe`, x64):
> ```text
> SHA-256: B12C4359FCBC94D6D60433DC1DE69988B3DF92C4D7ACB7E89223FF2855B2A98E
> ```

### System Requirements

- **OS:** Windows 10 or Windows 11 (`x86_64`)
- **JavaScript Rendering (optional):** Local Google Chrome or Microsoft Edge installed on your machine (automatically falls back to static HTTP HTML if unavailable or on timeout).

---

## Key Features & Audit Modules

### 1. Website Crawler & Optional JavaScript Rendering
- Crawls internal links level by level and parses `robots.txt` + XML sitemaps.
- Supports **Static HTTP** and **JavaScript-Rendered** crawling via local headless Chromium (or optional `playwright` when installed in Python).
- Captures HTTP status codes, redirect chains, headers, response times, canonical tags, `hreflang`, Open Graph / Twitter Cards, headings, images, links, and site artifacts (`robots.txt`, `sitemap.xml`, optional `llms.txt`).
- Stores crawl history locally in **SQLite** (schema `v1`–`v5`).
- Configurable crawl limits, depth, concurrency, delay, SSL verification, tracking-parameter stripping, URL-trap avoidance, pause/resume/cancel, and SSRF guards.

### 2. Automated Technical SEO Analysis (94 Rules)

Verified via `create_default_registry()` across modules under `engine/analyzer/rules/`:

| Module | What It Checks |
| --- | --- |
| **Crawl & Indexability** | `noindex`, `X-Robots-Tag`, missing/conflicting canonicals, canonical to redirect/error, sitemap mismatches, soft 404s, URL structure, robots-blocked subresources |
| **Content, Titles & Headings** | Missing/duplicate/short/long titles & meta descriptions, duplicate brand suffixes, missing/duplicate/multiple `<h1>`, skipped heading hierarchy, thin content, low text-to-HTML ratio, language & viewport |
| **Images & Assets** | Broken images (4xx/5xx), heavy images (`> 100 KB`), missing/empty `alt` text, missing explicit dimensions, favicon checks |
| **Internal Links** | Broken internal links, links to redirects, redirect chains, orphan pages, click depth, empty or generic anchor text |
| **HTTP & Response** | HTTP 4xx/5xx errors, network failures, slow responses, redirect loops |
| **Security & HTTPS** | Mixed content, HTTPS usage, security header diagnostics |
| **Social Metadata** | Open Graph & Twitter Card tags, `og:url` vs `canonical` mismatches |
| **Structured Data** | Missing JSON-LD on key pages, syntax errors, schema checks |
| **International & Hreflang** | Invalid `hreflang` values, missing `x-default`, non-reciprocal return links, non-indexable targets |
| **Accessibility** | Form inputs missing accessible labels, broken `aria-labelledby`/`aria-describedby`/`aria-controls` references, links without accessible names |
| **Performance / Delivery** | Excessive script/stylesheet resource counts, HTML size and delivery diagnostics |
| **CMS & E-Commerce** | Platform detection, product/offer schema checks, category canonicals, faceted navigation & stock observations |
| **AI Search / GEO (Optional)** | Optional `/llms.txt` check, AI crawler directives in `robots.txt`, JS-rendering dependency notices *(informational only — never lowers Health Score)* |

### 3. Deterministic Health Score
Consistent across Dashboard, Client PDF, Developer PDF, and Excel exports:

```text
Health Score = clamp(100 - sum(weight * (unique_canonical_pages / max(1, total_pages))), 0, 100)
```
- **Critical:** `24.0` | **Warning:** `8.0` | **Info / Notice / AI Search:** `0.0`

### 4. Multilingual PDF Reports (`EN` / `FR` / `AR`)
- **Client Report (Executive PDF):** KPI cards, severity distribution, scorecard, verified strengths, landing page snapshot, categorized findings, prioritized action plan, and honest data provenance.
- **Developer Report (Technical PDF):** Crawl matrix, module scorecard, raw vs. unique canonical issue inventory, P0–P3 action plan, social metadata, severity-sorted detailed findings with evidence and remediation guidance, and technical appendices.
- Live animated green progress bar with percentage, elapsed timer, and stage feedback.
- Arabic RTL shaping via optional `arabic-reshaper` + `python-bidi` and Windows system fonts.

### 5. Crawl Comparison, Pro Suite, CLI & MCP
- **Crawl Comparison:** Side-by-side comparison of historical runs to track fixed, new, and recurring issues.
- **Intelligence Suite:** Local keyword extraction & clustering (`EN`, `FR`, `AR`), near-duplicate detection, segmentation, and **CSV/JSON imports** for external metrics.
- **Optional Integrations & Automation:** Optional local **Ollama** adapter (`http://localhost:11434`), scheduling/notification helpers, and settings store (no keys hardcoded or required).
- **Multi-Format Exports:** **CSV**, **TSV**, **JSON**, **HTML**, **Excel (`.xlsx`)**, and **PDF**.
- **CLI & MCP Server:** Programmatic entrypoints in `engine/cli.py` and `engine/mcp_server.py`.

---

## Honest Limitations

- **No built-in paid SEO data:** Live Search Volume, CPC, Keyword Difficulty, Google SERP rankings, competitor gaps, and external backlink profiles are **not** fabricated. They show `Unavailable` unless you import real CSV/JSON datasets.
- **No built-in Google Search Console / Analytics / Core Web Vitals API data:** Real-user CrUX field metrics (`LCP`, `INP`, `CLS`), Lighthouse lab throttling traces, and computed-style WCAG color contrast (`4.5:1`) are not measured by the local crawler. Optional connector code in `engine/integrations/google_connectors.py` requires user-supplied credentials and is not enabled by default.
- **JavaScript rendering overhead:** Local headless Chromium rendering runs with per-URL timeouts and falls back gracefully to static HTML on timeout or restricted environments.
- **Platform support:** The desktop shell and packaged installer target **Windows 10 / 11 (x64)**. macOS and Linux desktop builds are not currently packaged.

---

## Project Architecture

```text
engine/                 Python 3.12+ SEO engine
  analyzer/             94 diagnostic SEO rules & registry
  audit/                Audit coordinator & streaming SQLite persistence
  automation/           Scheduler & notification helpers
  comparison/           Run-to-run crawl comparison & export
  crawler/              HTTP crawler, JS renderer, robots.txt, sitemaps, diagnostics
  export/               CSV, TSV, JSON, HTML & XLSX exporters
  integrations/         Optional Google/AI connectors & settings store
  intelligence/         Keyword extraction, clustering, near-duplicate & imports
  reports/              Client & Developer PDF generators (EN/FR/AR + RTL)
  storage/              SQLite database manager, repositories & migrations (v1–v5)
  cli.py                Command-line interface
  desktop_bridge.py     NDJSON IPC bridge between Tauri (Rust) and Python
  mcp_server.py         MCP server entrypoint
app/                    Tauri 2 (Rust) + React 19 + TypeScript desktop UI
  src/                  React workspaces, hooks & typed IPC API clients
  src-tauri/            Tauri Rust backend & bundler config
tests/                  Python unit, integration & PDF regression tests
docs/                   Operations guide & open-source evaluation notes
```

---

## Developer Setup

### Prerequisites
- Windows 10 / 11 (`x86_64`) recommended for desktop builds
- [Python](https://www.python.org/) 3.12+
- [Node.js](https://nodejs.org/) 20+
- [Rust](https://www.rust-lang.org/tools/install) (`>= 1.90`) and [Tauri v2 Windows prerequisites](https://v2.tauri.app/start/prerequisites/)

```powershell
# 1. Python engine environment
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"

# 2. Frontend dependencies
npm --prefix app install

# 3. Start desktop development shell
cd app
npx tauri dev
```

*(If PowerShell blocks `npm.ps1`, use `npm.cmd` instead.)*

### Build the Windows Installer

1. Package the Python sidecar (`engine-desktop-x86_64-pc-windows-msvc.exe`) with PyInstaller (including `arabic_reshaper` data files and report/diagnostic hidden imports) and place it in `app/src-tauri/binaries/`.
2. Build the Tauri executable and NSIS installer:
   ```powershell
   cd app
   npx tauri build
   ```

### Run Tests & Checks

```powershell
# Python engine test suite (708 tests passing)
.venv\Scripts\python.exe -m pytest tests/ -q

# Python lint check (note: existing lint backlog — see CONTRIBUTING.md)
.venv\Scripts\python.exe -m ruff check engine tests

# Frontend unit tests (215 tests)
npm --prefix app test

# Frontend TypeScript check & production build
npm --prefix app run build

# Frontend lint check (note: existing lint backlog — see CONTRIBUTING.md)
npm --prefix app run lint

# Rust Tauri checks & tests (51 #[test] functions in engine_bridge.rs)
cargo test --manifest-path app\src-tauri\Cargo.toml
```

---

## Privacy & Responsible Use

- **Local-first storage:** All crawl databases, reports, and exports remain on your computer.
- **No hidden telemetry:** No analytics tracking or mandatory cloud uploads are built into the crawler.
- **Authorized crawling only:** Only audit websites that you **own or have explicit permission** to crawl.

---

## License

**SEO TOP AUDIT** source code is licensed under the **[MIT License](LICENSE)** — free to use, study, modify, redistribute, and build commercial products with, provided copyright and license notices are preserved.

Third-party components, build tools, and **important LGPL notes** for optionally bundled `python-bidi` in Windows installers are documented in **[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)**.

---

## Contributing & Community

- **Contributing guide:** [CONTRIBUTING.md](CONTRIBUTING.md)
- **Code of Conduct:** [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)
- **Security policy:** [SECURITY.md](SECURITY.md)
- **Changelog:** [CHANGELOG.md](CHANGELOG.md)
- **Citation metadata:** [CITATION.cff](CITATION.cff)
- **Support & bug reports:** [GitHub Issues](https://github.com/tamejjou-oty/seo-audit/issues)

---

## Roadmap

- Align version numbers across `pyproject.toml`, `app/package.json`, `app/src-tauri/Cargo.toml`, `app/src-tauri/tauri.conf.json`, and GitHub Releases.
- Replace hardcoded `D:\SEO-Audit` default path fallbacks for smoother cross-machine contributor setup.
- Clean up existing Ruff and ESLint warnings/errors so CI passes cleanly across all jobs.
- Add clean, anonymized application screenshots (Dark & Light modes, PDF report previews).
- Persistent browser session reuse for faster JavaScript-rendered crawls.
- Review LGPL-free alternatives for Arabic bidi ordering in bundled Windows installers.
