# Security Policy

## Supported Versions

| Version | Supported |
| --- | --- |
| `v2.0.3` (current `main`) | Yes |
| Earlier releases (`2.0.1`, `v0.1.0`) | No (please upgrade to the latest release) |

---

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues, pull requests, or discussions.**

If you discover a security issue in **SEO TOP AUDIT**, please report it privately using **GitHub Private Vulnerability Reporting** (if enabled on the repository):

1. Open the repository **Security** tab: `https://github.com/tamejjou-oty/seo-audit/security/advisories`
2. Click **"Report a vulnerability"** to submit a private advisory.

If Private Vulnerability Reporting is not yet enabled on the repository, open a minimal GitHub Issue titled `"Security contact request"` **without** including vulnerability details, proof-of-concept exploits, or sensitive data, and ask the maintainer for a private reporting channel.

### What to Include in a Private Report

- A clear description of the vulnerability and potential impact.
- Affected version / commit hash.
- Step-by-step reproduction instructions or minimal proof of concept.
- Any suggested fix or mitigation (optional).

---

## Responsible Disclosure Guidelines

- Give the maintainer reasonable time to investigate and address the issue before public disclosure.
- Do not access, modify, or exfiltrate other users' data or test against websites you do not own or have explicit permission to audit.
- Avoid submitting automated scanner dumps without verified impact.

---

## Security Design Notes

- **Local-first architecture:** Crawls, SQLite databases, exports, and PDF reports are stored locally on the user's machine.
- **No hardcoded credentials:** Optional external provider API keys and OAuth tokens are never bundled in the source code.
- **SSRF protections:** The crawler includes SSRF / private-network guards (covered by `tests/test_ssrf_and_ua.py`).
- **Responsible crawling:** Users must only crawl websites they own or are explicitly authorized to audit.
- **Bundled binaries:** Verify downloaded Windows installers against the release `SHA256SUMS.txt`.

> **Note:** No dedicated security email address is published for this repository at this time. Do not rely on third-party email addresses claiming to represent SEO TOP AUDIT.
