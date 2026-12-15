# SEO Audit

A free desktop application for Windows that crawls a website and finds technical SEO problems, all on your own computer. No account, no cloud service, no page limit.

Built with **Tauri 2** (Rust), **React + TypeScript** for the interface, and a **Python** engine for crawling, analysis and reports.

## What it does

**Crawls the site**
- Follows internal links from the address you enter, level by level
- Respects `robots.txt` and reads the sitemaps it finds
- Records status codes, redirect chains, response headers, images, links and page metadata
- Saves everything in a local SQLite database, so large sites and past audits stay available

**Checks 71 SEO rules in 10 groups**

| Group | Examples |
|---|---|
| Indexability | noindex, X-Robots-Tag, missing or conflicting canonical, soft 404, URL format |
| Content | missing or duplicate titles, descriptions and H1, heading order, thin content, viewport, language |
| Images | missing alt text, missing dimensions, oversized images, favicon |
| Links | broken internal links, redirect chains, orphan pages, click depth, anchor text |
| HTTP | slow responses |
| Security | mixed content, missing security headers |
| Social | Open Graph and Twitter Card tags |
| Structured data | missing JSON-LD, syntax errors, missing required properties |
| International | invalid hreflang, missing x-default, missing return links |
| CMS and e-commerce | CMS detection, product offers, out-of-stock pages, faceted navigation |

**Gives you the results**
- A workspace to browse pages, issues and past audit runs
- PDF reports: a developer report with every finding, and a shorter client report
- Data export to CSV, TSV, JSON, HTML and Excel (XLSX)
- A health score for each audit

## Run it from source

You need:
- Windows 10 or 11
- [Python](https://www.python.org/) 3.12 or newer
- [Node.js](https://nodejs.org/) 20 or newer
- [Rust](https://www.rust-lang.org/tools/install) and the [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/) for Windows

1. Set up the Python engine, in the project folder:

   ```powershell
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install -e ".[dev]"
   ```

2. Install the interface:

   ```powershell
   cd app
   npm install
   ```

3. Start the application:

   ```powershell
   npx tauri dev
   ```

   The app finds the engine in the `.venv` folder of the project.

## Tests

```powershell
.venv\Scripts\python.exe -m pytest
cd app
npm test
```

## Project layout

```
engine/              Python engine
  crawler/           crawling, robots.txt, sitemaps
  analyzer/          the SEO rules
  reports/           PDF reports
  export/            CSV, TSV, JSON, HTML and XLSX export
  storage/           SQLite database
  desktop_bridge.py  link between the engine and the app
app/                 Tauri + React desktop interface
tests/               Python tests
```

## Status

The application works when run from source as shown above. A ready-to-install Windows installer is not available yet, because the Python engine is not bundled with the app.

Only audit websites you own or are allowed to audit.
