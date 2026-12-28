# Third-Party Notices

**SEO TOP AUDIT** itself is licensed under the [MIT License](LICENSE). This file documents third-party open-source packages, build tools, assets, and fonts used by or optionally integrated with the project. SEO TOP AUDIT does **not** claim ownership of any third-party code, fonts, icons, or assets.

Inventory verified against the local workspace on **2026-12-28**.

---

## 1. Python Engine Dependencies

### Required Runtime (`pyproject.toml`)

| Package | Installed Version | License | Notes |
| --- | --- | --- | --- |
| `reportlab` | `5.1.0` (`>=5.0.0`) | BSD-3-Clause | PDF generation (`Client` & `Developer` reports, comparison exports) |
| `pillow` | `13.0.0` | MIT-CMU | Image handling (dependency of `reportlab`) |
| `charset-normalizer` | `3.5.2` | MIT | Character encoding detection |

### Optional Runtime Imports (Not Required in `pyproject.toml`)

| Package | Installed Version | License | Usage & Licensing Notes |
| --- | --- | --- | --- |
| `arabic-reshaper` | `3.1.0` | MIT | Optional Arabic glyph shaping in `engine/reports/bidi.py` |
| `python-bidi` | `0.6.12` | **LGPL** (GNU Library/Lesser General Public License) | Optional bidirectional text ordering in `engine/reports/bidi.py`. **Important:** Not included in the Git repository. See [LGPL Notice for Bundled Installers](#lgpl-notice-for-bundled-installers) below. |
| `playwright` | `1.66.1` | Apache-2.0 | Optional headless Chromium rendering backend |
| `yake` | optional | INESCTEC Open Source | Optional statistical keyword extraction boost |
| `rapidfuzz` | optional | MIT | Optional fast fuzzy string clustering |
| `textstat` | optional | MIT | Optional readability scoring |
| `trafilatura` | optional (`>=1.8.0` only) | Apache-2.0 (`>=1.8.0`) | Optional boilerplate extraction. Versions `<1.8.0` were GPLv3+ and must **not** be used. |

### Development & Packaging Tools

| Package | Installed Version | License | Notes |
| --- | --- | --- | --- |
| `pytest` | `9.2.0` | MIT | Automated test runner |
| `ruff` | `0.17.6` | MIT | Python linter & formatter |
| `pyinstaller` | `6.22.3` | GPLv2-or-later **with special exception** | Build tool only; PyInstaller's bootloader exception permits distributing frozen output executables under your own license. |
| `pyinstaller-hooks-contrib` | `2026.11` | Apache-2.0 / GPLv2 | Build-time hook definitions for PyInstaller |
| `altgraph`, `pefile`, `pluggy`, `iniconfig`, `setuptools`, `pip` | various | MIT | Build/test tooling |
| `packaging` | `26.3` | Apache-2.0 OR BSD-2-Clause | Packaging utilities |
| `colorama`, `Pygments`, `pywin32-ctypes` | various | BSD-2/3-Clause | CLI/test/PyInstaller utilities |
| `greenlet` | `3.5.6` | MIT AND PSF-2.0 | Dependency of `playwright` |

---

## 2. JavaScript / TypeScript Dependencies (`app/package.json` & `app/package-lock.json`)

Direct dependencies:

| Package | Version Constraint | License | Role |
| --- | --- | --- | --- |
| `@tauri-apps/api` | `^2.12.5` | MIT OR Apache-2.0 | Tauri 2 IPC bridge |
| `react` / `react-dom` | `^19.3.1` | MIT | Desktop UI framework |
| `typescript` | `~6.0.3` | Apache-2.0 | TypeScript compiler (dev) |
| `vite` | `^8.3.6` | MIT | Frontend bundler (dev) |
| `@vitejs/plugin-react` | `^6.1.2` | MIT | React Vite plugin (dev) |
| `@tauri-apps/cli` | `^2.12.6` | MIT OR Apache-2.0 | Desktop CLI & NSIS bundler (dev) |
| `eslint` & plugins | various | MIT | Linting (dev) |

Transitive lockfile license breakdown (`app/package-lock.json`):
- Permissive: `MIT` (144), `Apache-2.0` (15), `Apache-2.0 OR MIT` (13), `ISC` (10), `BSD-2-Clause` (6), `BSD-3-Clause` (2), `BlueOak-1.0.0` (2), `0BSD` (1).
- Attribution data (build-time): `caniuse-lite` (`CC-BY-4.0`, used by browserslist/Vite tooling).
- File-level copyleft (build-time, unmodified): `lightningcss` and platform sub-packages (`1.33.0`, `MPL-2.0`, CSS minifier used by Vite during build). Not distributed as source code inside the app.

---

## 3. Rust / Tauri Backend (`app/src-tauri/Cargo.toml`)

Direct dependencies:

| Crate | Version | License | Role |
| --- | --- | --- | --- |
| `tauri` | `2.12.7` | MIT OR Apache-2.0 | Desktop application framework |
| `tauri-build` | `2.7.6` | MIT OR Apache-2.0 | Build-time script |
| `tauri-plugin-log` | `2` | MIT OR Apache-2.0 | Logging plugin (debug builds) |
| `serde` / `serde_json` | `1.0` | MIT OR Apache-2.0 | Serialization / IPC payloads |
| `log` | `0.4` | MIT OR Apache-2.0 | Logging facade |

*Full Windows transitive crate audit (`cargo metadata --offline --filter-platform x86_64-pc-windows-msvc`):*
- **Total resolved crates:** `248` (`0` GPL, `0` AGPL, `0` LGPL, `0` unknown, `0` proprietary).
- Permissive licenses: `MIT OR Apache-2.0` (118), `MIT` (44), `Apache-2.0 OR MIT` (28), `Unicode-3.0` (18), `Unlicense OR MIT` (12), `MIT/Apache-2.0` (4), `BSD-3-Clause` (2), `Zlib` (2), `MIT OR Zlib OR Apache-2.0` (2), `MIT OR Apache-2.0 OR Zlib` (2), `Unlicense/MIT` (2), plus single crates under `0BSD`/`BSD-3-Clause`/`CC0-1.0`/`Apache-2.0` variants.
- File-level weak copyleft (`MPL-2.0`, unmodified transitive dependencies): `cssparser` (`0.37.0`), `cssparser-macros` (`0.7.1`), `dtoa-short` (`0.3.5`), `option-ext` (`0.2.0`), `selectors` (`0.38.0`).

---

## 4. Fonts & Visual Assets

- **Fonts:** No third-party font files (`.ttf`, `.otf`, `.woff`, `.woff2`) are committed in this repository. For Arabic/Unicode PDF rendering, `engine/reports/bidi.py` resolves installed system fonts at runtime on the user's machine.
- **Template icons:** `app/src/assets/react.svg` and `app/src/assets/vite.svg` originate from the official Vite + React template (MIT).
- **SEO TOP AUDIT branding:** Logos and icons under `app/public/branding/`, `app/src/assets/seo-top-audit-*.png`, and `app/src-tauri/icons/` are SEO TOP AUDIT project assets.

---

## LGPL Notice for Bundled Installers

The **source code** of SEO TOP AUDIT is distributed under the MIT License and does **not** include `python-bidi`.

**Verified in local `v2.0.3` sidecar binary (`app/src-tauri/binaries/engine-desktop-x86_64-pc-windows-msvc.exe`):**
- **Exact source usage:** `engine/reports/bidi.py:61` — calls a single function, `from bidi.algorithm import get_display`, inside `_reshape_and_bidi_segment()` after `arabic_reshaper.reshape()` (MIT).
- **Binary presence confirmed** via PyInstaller `CArchiveReader`:
  - `CArchive` entry: `bidi\bidi.cp312-win_amd64.pyd`
  - `PYZ.pyz` entries: `bidi`, `bidi.algorithm`, `bidi.mirror`, `bidi.wrapper`
- **Alternative evaluation:**
  - *Keep `python-bidi` + fulfill LGPL obligations* — **Safest technically right now.** Full UAX #9 BiDi support preserves mixed Arabic + English + numbers + punctuation ordering in PDF reports.
  - *Pure Python stdlib (`unicodedata.bidirectional()`)* — **Not recommended as a drop-in.** Stdlib exposes character classes only, not a full UAX #9 reordering/mirroring engine; naive reversal breaks embedded Latin words, numbers (`404`, `95.4%`), and parentheses.
  - *Replace with an MIT/Apache-2.0 UAX #9 library or native shaping renderer* — **Recommended long-term option** in a dedicated PR with full Arabic PDF visual QA before removing `python-bidi`.

Therefore, when redistributing the **Windows installer / frozen binary** built with `python-bidi`, you must comply with the **LGPL** obligations for `python-bidi`, including:
1. Providing clear notice that `python-bidi` is used under the LGPL.
2. Providing access to the corresponding `python-bidi` license text and source code (https://github.com/MeirKriheli/python-bidi).
3. Allowing users to replace or relink the LGPL component (or alternatively replacing it with a permissively licensed bidi implementation / shipping it separately).

Do not assume a single-file frozen executable automatically satisfies LGPL relinking obligations without review.
