# Open-Source Evaluation & Third-Party License Inventory

This document records the open-source research performed before implementing Phases 06–16 of **SEO TOP AUDIT**, keeping the desktop app **local-first**, **Windows-compatible**, **free of mandatory paid APIs**, and **commercial-license safe**.

## Candidate Evaluation Matrix

| Project | Repository | License | Latest Version | Offline Ready | Decision | Rationale |
|---|---|---|---|---|---|---|
| **YAKE!** | https://github.com/INESCTEC/yake | INESCTEC Open Source | `0.7.3` | Yes (zero weights) | **ADAPT (optional)** | Lightweight statistical keyword extraction with zero model downloads. Integrated as an optional boost inside `engine/intelligence/keywords.py`; built-in YAKE-inspired stdlib scorer runs when `yake` is not installed. |
| **KeyBERT** | https://github.com/MaartenGr/KeyBERT | MIT | `0.9.0` | Yes (with pre-downloaded model) | **ADAPT (optional)** | High semantic depth via `sentence-transformers`, but heavy RAM/disk footprint and first-run model download. Documented as optional future semantic upgrade; not mandatory for packaging. |
| **RapidFuzz** | https://github.com/rapidfuzz/RapidFuzz | MIT | `4.x` | Yes | **ADAPT (optional)** | Fast C++ fuzzy string matching for keyword clustering. Integrated as optional acceleration with stdlib Jaccard + `SequenceMatcher` fallback. |
| **Trafilatura** | https://github.com/adbar/trafilatura | Apache 2.0 (since `v1.8.0`; older versions were GPLv3+) | `2.4.0` | Yes | **ADAPT (optional)** | Strong boilerplate removal. Only `>=1.8.0` (Apache 2.0) should ever be installed to avoid GPLv3 copyleft exposure. Existing stdlib HTML parser remains the default. |
| **Textstat** | https://github.com/textstat/textstat | MIT | `0.7.7` | Yes | **ADAPT (optional)** | Readability metrics. Integrated as optional adapter in `optimize_page_content()` with stdlib Flesch Reading Ease fallback. |
| **Ollama** | https://github.com/ollama/ollama | MIT (runtime; individual models vary) | Current | Yes (local port `11434`) | **ADAPT (optional)** | Local LLM REST API via stdlib `urllib` (`check_ollama_status()`, `suggest_with_ollama()`). Zero extra Python deps; completely optional; never mandatory. |
| **ZensInk SEO Toolkit** | https://github.com/ZensInk/zens-ink-seo-package | MIT | — | Mixed | **REJECT** | JavaScript/Node package rather than a Python engine module; adopting it would duplicate existing crawler/analyzer logic and add cross-runtime complexity. |
| **ReportLab** | https://www.reportlab.com/ | BSD | `>=5.0.0` | Yes | **ADOPT (existing)** | Already installed and powering Client & Developer PDF reports + comparison PDF exports. |

## Core Runtime Dependency / SBOM Inventory

### Python Engine (`pyproject.toml`)
| Package | Constraint | License | Required? | Purpose |
|---|---|---|---|---|
| `reportlab` | `>=5.0.0` | BSD-3-Clause | Yes | PDF report generation |
| `pytest` | `>=9.2` | MIT | Dev only | Automated testing |
| `ruff` | `>=0.17` | MIT | Dev only | Python linting |
| `yake` | optional | INESCTEC Open Source | No | Optional statistical keyword boost |
| `rapidfuzz` | optional | MIT | No | Optional fast fuzzy clustering |
| `textstat` | optional | MIT | No | Optional readability scoring |
| `trafilatura` | `>=1.8.0` optional | Apache-2.0 | No | Optional boilerplate extraction |
| `playwright` | optional | Apache-2.0 | No | Optional headless JS rendering |

### Desktop Frontend (`app/package.json`)
| Package | Constraint | License | Required? | Purpose |
|---|---|---|---|---|
| `@tauri-apps/api` | `^2.12.5` | MIT / Apache-2.0 | Yes | Tauri 2 IPC bridge |
| `react` / `react-dom` | `^19.3.1` | MIT | Yes | Desktop UI framework |
| `typescript` | `~6.0.3` | Apache-2.0 | Dev | Type safety |
| `vite` | `^8.3.6` | MIT | Dev | Frontend bundler |
| `eslint` | `^10.14.0` | MIT | Dev | JS/TS linting |
| `@tauri-apps/cli` | `^2.12.6` | MIT / Apache-2.0 | Dev | Packaging & builds |
