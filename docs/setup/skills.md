# Agent skills

The `kvb-quality-*` analysis skills ([requirement 003](../requirements/audit/003-analysis-skills-in-quality.md)) install from a checkout:

```sh
make install
```

It mirrors `skills/kvb-quality-*` into `~/.claude/skills`, `~/.agents/skills` and, when `~/.codex` exists, `~/.codex/skills`; installs the checkout into `~/.local/share/kvb-quality/venv`; and writes `~/.local/bin/kvb-quality-python`, the interpreter every skill script starts with.

`kvb-quality-audit` ([requirement 011](../requirements/audit/011-release-security-audit.md)) audits the code a release changes and writes one attestation per tree; skills' `kvb-release-cut` runs it before every release. Its `upstream/` folder is Cloudflare's [security-audit-skill](https://github.com/cloudflare/security-audit-skill), MIT, vendored unchanged at a pinned commit with its licence; see `skills/kvb-quality-audit/README.md`.

Two skills serve people without the code ([requirement 044](../requirements/audit/044-skills-without-the-code.md)): `kvb-quality-explain` explains a finding or a report, `kvb-quality-report` drafts the text for a customer. A report of the [hosted scan](../service/hosted.md) is all they need, and they send, publish and accept nothing. What each rule wants and how a finding is ended stands in `rules/explained/`, and `make explanations` writes it as `rules.md` into both skills. A rule without its two sentences there stops that command and `make test-unit`.
