# Contributing to SEO TOP AUDIT

Thank you for considering contributing to **SEO TOP AUDIT**! Contributions of all kinds — bug reports, documentation improvements, new SEO diagnostic rules, test coverage, UI refinements, and translations (`EN` / `FR` / `AR`) — are welcome.

By participating in this project, you agree to abide by the [Code of Conduct](CODE_OF_CONDUCT.md).

---

## Development Environment Setup

### Prerequisites

- **OS:** Windows 10 / 11 (`x86_64`) recommended for full desktop / Tauri builds (Python engine tests can run on any platform with Python 3.12+).
- **Python:** 3.12 or higher
- **Node.js:** 20 or higher (with `npm`)
- **Rust:** Stable toolchain (`rust-version = "1.90"` in `app/src-tauri/Cargo.toml`) and [Tauri v2 Windows prerequisites](https://v2.tauri.app/start/prerequisites/) (WebView2, MSVC C++ Build Tools)

### 1. Fork and Clone

```powershell
git clone https://github.com/YOUR_USERNAME/seo-audit.git
cd seo-audit
```

### 2. Python Engine Setup

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Optional packages used for extra capabilities (see `THIRD_PARTY_NOTICES.md` for licenses):
- `arabic-reshaper` & `python-bidi` — Arabic RTL shaping in PDF reports *(note LGPL notice for `python-bidi` before bundling installers)*
- `playwright` — alternative headless Chromium backend for JavaScript rendering
- `yake`, `rapidfuzz`, `textstat`, `trafilatura>=1.8.0` — optional keyword/content intelligence accelerators

> **Note:** On machines without a `D:\SEO-Audit` directory, set environment overrides if needed (e.g., `SEO_AUDIT_DATA_DIR`, `SEO_AUDIT_DB_PATH`, `SEO_AUDIT_REPORTS_DIR`, `SEO_AUDIT_EXPORTS_DIR`, `SEO_AUDIT_LOGS_DIR`, `SEO_AUDIT_CACHE_DIR`).

### 3. React / TypeScript Frontend Setup

```powershell
npm --prefix app install
```

On Windows PowerShell, if `npm.ps1` is blocked by execution policy, use `npm.cmd --prefix app install`.

### 4. Rust / Tauri Desktop Setup

```powershell
cd app
npx tauri dev
```

For packaging a full Windows installer, a PyInstaller-frozen sidecar executable (`engine-desktop-x86_64-pc-windows-msvc.exe`) is expected in `app/src-tauri/binaries/` (git-ignored).

---

## Running Tests

Always run the relevant test suites before opening a pull request:

```powershell
# Python engine test suite
.venv\Scripts\python.exe -m pytest tests/ -q

# Frontend unit tests (Node built-in test runner)
npm --prefix app test

# TypeScript type checking & production frontend build
npm --prefix app run build

# Rust Tauri tests
cargo test --manifest-path app\src-tauri\Cargo.toml
```

---

## Code Formatting & Quality Checks

```powershell
# Python linter (configured in pyproject.toml: E, F, I; line-length = 100)
.venv\Scripts\python.exe -m ruff check engine tests

# Frontend ESLint
npm --prefix app run lint

# Rust formatting & compiler checks
cargo fmt --manifest-path app\src-tauri\Cargo.toml -- --check
cargo check --manifest-path app\src-tauri\Cargo.toml
```

> **Current status note:** The repository currently has pre-existing lint backlog in Ruff and ESLint. Please ensure your new or modified code does not introduce additional lint errors, and avoid unrelated mass reformatting in feature PRs.

---

## Reporting Bugs

Use the [Bug Report](.github/ISSUE_TEMPLATE/bug_report.yml) issue template and include:

- SEO TOP AUDIT version and OS version.
- Crawl mode (`Static HTTP` or `JavaScript Rendering`).
- Clear steps to reproduce and expected vs. actual behavior.
- Relevant error logs or stack traces.

**Privacy & Safety:** Never post passwords, API keys, OAuth tokens, private client URLs, local database files (`.db`), or exported client reports in public issues.

---

## Pull Request Workflow

### Branch Naming

Create a focused branch from `main`:

- `feat/<short-description>` — new feature or SEO rule
- `fix/<short-description>` — bug fix
- `docs/<short-description>` — documentation changes
- `test/<short-description>` — test additions or fixes
- `refactor/<short-description>` — internal refactoring without behavior change

### Commit Conventions

Prefer concise [Conventional Commits](https://www.conventionalcommits.org/):

- `feat(analyzer): add canonical chain detection rule`
- `fix(reports): split oversized URL list rows in developer PDF`
- `docs: clarify Windows installer verification steps`
- `test(crawler): cover redirect loop edge case`

### Submitting a Pull Request

1. Keep PRs focused on a single logical change.
2. Add or update automated tests for behavioral changes.
3. Verify your changes do not include secrets, local databases, absolute personal paths, or client data.
4. Fill out the [Pull Request Template](.github/PULL_REQUEST_TEMPLATE.md).
5. Note any platform-specific testing limitations honestly (e.g., if you could not run a Windows Tauri build).
