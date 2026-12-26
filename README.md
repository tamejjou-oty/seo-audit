# SEO TOP AUDIT

**CRAWL · ANALYZE · OPTIMIZE**

A free, local-first desktop SEO auditing application for **Windows 10 / 11**. Crawl any website you own or are authorized to audit, detect technical SEO issues across **94 automated diagnostic rules**, inspect JavaScript-rendered pages locally, compare crawl runs, and generate commercial-grade **Client** and **Developer** PDF reports — all on your own computer with **no account, no cloud service, and no subscription**.

Built with **Tauri 2** (Rust), **React + TypeScript + Vite** for the desktop UI, and a bundled **Python 3.12** engine (PyInstaller sidecar) for crawling, analysis, SQLite storage, intelligence, exports, and PDF generation.

---

## Download & Install (Windows)

End users **do not need** Python, Node.js, or Rust installed. The Python engine is bundled inside the Windows installer.

1. Go to the **Releases** page on GitHub:
   `https://github.com/tamejjou-oty/seo-audit/releases`
2. Download **`SEO-TOP-AUDIT-Setup.exe`** (`v0.1.0`, Windows 10/11 64-bit).
3. Run the installer (installs for the current user — no administrator rights required).
   - For a silent install/upgrade:
     ```powershell
     .\SEO-TOP-AUDIT-Setup.exe /S
     ```
4. Launch **SEO TOP AUDIT** from the Start Menu or Desktop shortcut.
5. Enter your target website URL, choose **Static HTTP** or **JavaScript Rendering**, and click **Analyze Website**.

> **Optional Integrity Check:** Verify your downloaded installer against the release `SHA256SUMS.txt`:
> ```powershell
> Get-FileHash -Algorithm SHA256 .\SEO-TOP-AUDIT-Setup.exe
> ```
> **Requirements:** Windows 10/11 (`x86_64`). For JavaScript Rendering mode, a local Chromium browser (Google Chrome or Microsoft Edge) is used automatically when present; otherwise the crawler falls back cleanly to static HTTP HTML.

---

## Key Features

### 1. Website Crawler & Optional JavaScript Rendering
- Discovers pages by following internal links level by level and reading `robots.txt` + XML sitemaps.
- Supports **Standard Static HTTP** and **JavaScript-Rendered** crawling using local headless Chromium (`chrome.exe`) with automatic static-HTML fallback on timeout.
- Captures HTTP status codes, redirect chains, response headers, response times, canonical tags, `hreflang` annotations, Open Graph / Twitter Cards, headings, images, internal/external links, and site artifacts (`robots.txt`, `sitemap.xml`, optional `llms.txt`).
- Stores every crawl and historical run in a local **SQLite** database on your machine.
- Supports configurable page limits, crawl depth, concurrency, request delay, SSL verification, tracking-parameter stripping, URL-trap avoidance, and crawl cancellation.

### 2. Automated SEO Analysis (94 Rules Across 13 Modules)

| Module | What It Checks |
| --- | --- |
| **Crawl & Indexability** | `noindex`, `X-Robots-Tag`, missing/conflicting canonicals, canonical pointing to redirect/error, sitemap mismatches, soft 404s, URL structure, robots-blocked subresources |
| **Content, Titles & Headings** | Missing/duplicate/short/long titles & meta descriptions, duplicate brand suffixes (`\| Brand \| Brand`), missing/duplicate/multiple `<h1>`, skipped heading hierarchy, thin content, low text-to-HTML ratio, language & viewport |
| **Images & Assets** | Broken images (HTTP 4xx/5xx), heavy images (`> 100 KB`), missing/empty `alt` text, missing explicit dimensions (`width`/`height`), favicon checks |
| **Internal Links** | Broken internal links, internal links to redirects, redirect chains, orphan pages, click depth, empty or generic anchor text |
| **HTTP & Response** | HTTP 4xx/5xx errors, network failures, slow responses, redirect loop detection |
| **Security & HTTPS** | Mixed content, HTTPS usage, security header diagnostics |
| **Social Metadata** | Open Graph (`og:title`, `og:description`, `og:url`, `og:image`, etc.), Twitter Cards, `og:url` vs `canonical` mismatch detection |
| **Structured Data** | Missing JSON-LD on key pages, syntax errors, schema checks |
| **International & Hreflang** | Invalid `hreflang` values, missing `x-default`, non-reciprocal return links, non-indexable targets |
| **Accessibility** | Form inputs missing accessible labels (WCAG 4.1.2 / 1.3.1), broken `aria-labelledby`/`aria-describedby`/`aria-controls` ID references, links without accessible names |
| **Speed & Delivery** | Excessive script/stylesheet resource counts, HTML size and delivery diagnostics |
| **CMS & E-Commerce** | CMS detection, product/offer metadata checks, faceted navigation & stock observations |
| **AI Search / GEO (Optional)** | Optional `/llms.txt` check, AI crawler directives in `robots.txt`, JS-rendering dependency notices *(informational only — never lowers Health Score)* |

### 3. Deterministic Health Score
Every audit computes a transparent, de-duplicated coverage score used identically across the **Dashboard**, **Client PDF**, **Developer PDF**, and **XLSX** workbook:

```text
Health Score = clamp(100 - sum(weight * (unique_canonical_pages / max(1, total_pages))), 0, 100)
```
- **Critical weight:** `24.0`
- **Warning weight:** `8.0`
- **Info / Notice / AI Search weight:** `0.0` *(informational notices never reduce the score)*
- Module scores and overall scores use consistent 1-decimal precision (`:.1f%`).

### 4. Commercial-Grade Multilingual PDF Reports (`EN` / `FR` / `AR`)
- **Client Report (Executive PDF):** Plain-language overview, KPI cards, severity distribution bar, area-by-area scorecard, module grades, verified strengths, scope & limitations, landing page snapshot with simulated search result preview, categorized findings, prioritized action plan, implementation roadmap, and honest data provenance matrix.
- **Developer Report (Technical PDF):** Audit identification matrix, compact single-page crawl matrix & module scorecard, full diagnostic issue inventory (raw vs. unique canonical counts), P0–P3 engineering action plan, social metadata table, **severity-and-priority-sorted** detailed technical findings (`CRITICAL` → `WARNING` → `INFO`) with exact measured vs. expected evidence, domain-neutral step-by-step repair instructions, Technical Appendices A–H (HTTP matrix, non-indexable/canonical audit, internal link integrity, broken & heavy image assets, `robots.txt`/sitemap/`llms.txt`, accessibility findings, JS rendering coverage, limitations), and validation guidance.
- Full **Arabic RTL** shaping and Unicode font support via `arabic_reshaper`, `python-bidi`, and system TTF fonts.

### 5. Crawl Comparison & History
- Browse past projects and historical audit runs stored locally in SQLite.
- Compare two crawl runs side-by-side to track fixed, new, and recurring issues and export comparison results.

### 6. SEO Intelligence Suite (No Fabricated Metrics)
- **Local Keyword Extraction & Clustering:** Extracts recurring topics from crawled HTML with language-aware support (`EN`, `FR`, `AR`), intent tagging, frequency, and seed-page keyword usage matrix.
- **External Data Imports (`CSV` / `JSON`):** Import real Search Volume, CPC, Keyword Difficulty, SERP Rankings, Competitors, and Backlinks exports. When external data is not imported, the app explicitly displays `Unavailable` instead of inventing numbers.

### 7. Multi-Format Data Exports
Export crawled **Pages**, **Links**, **Issues**, or full multi-sheet **Workbooks** to:
- **CSV**
- **TSV**
- **JSON**
- **HTML**
- **Excel (`.xlsx`)**

---

## Honest Limitations

- **No fabricated external SEO data:** Live Search Volume, CPC, Keyword Difficulty, Google SERP rankings, competitor gaps, and external backlink authority require importing CSV/JSON datasets.
- **No paid/cloud Core Web Vitals API:** Real-user CrUX field metrics (`LCP`, `INP`, `CLS`), Lighthouse lab throttling traces, and computed-style WCAG color contrast (`4.5:1`) are not measured by the local crawler.
- **JavaScript Rendering speed:** Local headless `chrome.exe` rendering runs per URL with a timeout and falls back gracefully to static HTML if a page times out. Persistent browser-session reuse is planned for a future release.

---

## Project Layout

```text
engine/                 Python SEO engine
  analyzer/             94 diagnostic SEO rules & analysis engine
  audit/                Audit coordinator & streaming SQLite persistence
  comparison/           Run-to-run crawl comparison & export
  crawler/              HTTP crawler, JS renderer, robots.txt, sitemaps, diagnostics
  export/               CSV, TSV, JSON, HTML & XLSX exporters
  intelligence/         Keyword extraction, clustering & CSV/JSON imports
  reports/              Client & Developer PDF generators (EN/FR/AR + RTL)
  storage/              SQLite database manager, repositories & migrations (v1–v5)
  desktop_bridge.py     NDJSON IPC bridge between Tauri (Rust) and Python
app/                    Tauri 2 (Rust) + React + TypeScript desktop interface
  src/                  React UI components, hooks & typed IPC API clients
  src-tauri/            Tauri Rust backend & bundler config
tests/                  Python unit, integration & PDF regression tests
```

---

## Run From Source (Developers)

**Prerequisites:**
- Windows 10 or 11 (`x86_64`)
- [Python](https://www.python.org/) 3.12+
- [Node.js](https://nodejs.org/) 20+
- [Rust](https://www.rust-lang.org/tools/install) and [Tauri v2 Windows prerequisites](https://v2.tauri.app/start/prerequisites/)

```powershell
# 1. Python engine environment
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"

# 2. Frontend dependencies
cd app
npm install

# 3. Run in development mode
npx tauri dev
```

---

## Build the Windows Installer

1. Build the frozen Python sidecar (`engine-desktop-x86_64-pc-windows-msvc.exe`) with PyInstaller using the project spec (including `arabic_reshaper` data files and report/diagnostic hidden imports) and place it in `app/src-tauri/binaries/`.
2. Build the Tauri desktop executable and NSIS installer:
   ```powershell
   cd app
   npx tauri build
   ```
   Outputs:
   - Executable: `app/src-tauri/target/release/app.exe`
   - Installer: `app/src-tauri/target/release/bundle/nsis/SEO TOP AUDIT_0.1.0_x64-setup.exe`

---

## Automated Tests

```powershell
# Python tests (679 passing: 673 existing + 6 PDF quality regression)
.venv\Scripts\python.exe -m pytest tests/ -q

# Frontend tests (215 passing) & TypeScript check
cd app
npm test -- --run
npx tsc --noEmit

# Rust Tauri tests (51 passing)
cargo test --manifest-path app\src-tauri\Cargo.toml
```

---

## Privacy & Responsible Use

All crawl data, reports, and exports stay **100% locally** on your computer in SQLite and your chosen output folders.

Only audit websites you own or have explicit permission to crawl.
