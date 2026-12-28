## Summary

<!-- Briefly describe what this PR changes and why. -->

## Related Issue

<!-- Link issue if applicable, e.g., Fixes #123 -->

## Type of Change

- [ ] Bug fix
- [ ] New feature / SEO diagnostic rule
- [ ] Documentation update
- [ ] Test addition or fix
- [ ] Refactor / maintenance

## Verification Performed

<!-- Check only what you actually ran, and paste key results. -->

- [ ] Python tests: `.venv\Scripts\python.exe -m pytest tests/ -q`
- [ ] Python lint: `.venv\Scripts\python.exe -m ruff check engine tests`
- [ ] Frontend tests: `npm --prefix app test`
- [ ] Frontend build & type check: `npm --prefix app run build`
- [ ] Frontend lint: `npm --prefix app run lint`
- [ ] Rust checks/tests: `cargo check --manifest-path app\src-tauri\Cargo.toml` / `cargo test --manifest-path app\src-tauri\Cargo.toml`

## Checklist

- [ ] Changes stay focused and preserve existing behavior unless intended.
- [ ] Added or updated automated tests for behavioral changes.
- [ ] Updated documentation where relevant (`README.md`, `CHANGELOG.md`, etc.).
- [ ] Confirmed no secrets, API keys, local databases (`.db`), absolute personal paths, or private client data are included.
- [ ] Confirmed any new third-party dependencies are license-compatible (see `THIRD_PARTY_NOTICES.md`).
