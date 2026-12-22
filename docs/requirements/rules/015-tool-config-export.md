# 015 - Tool Config Export

## User Story

As the maintainer of many repositories that also run Codacy, I want quality to generate each repository's tool configs (Codacy, Prospector, Bandit, Lizard, Ruff) from its own rule catalogue and to switch off the Codacy engines quality already covers, so that one source of truth sets the limits and no hand-written config contradicts it.

## Decisions (operator-confirmed 2026-11-28; do not re-litigate)

1. **Export from the catalogue** (decision 9a11fa1d, B1): `quality export <codacy|prospector|bandit|lizard|ruff>` writes the tool's config from `rules/*.yml`; `repo.tool-config-drift` fails when a repository's file differs from the export. Rejected: hand-written configs per repository (they drift from the rules).
2. **Codacy engines off where quality covers them** (decision 9a11fa1d, B3): the exported `.codacy.yml` disables every engine whose findings quality already produces. Codacy's Lizard thresholds live only in its UI (PKGMGR, 2026-11-28), so `quality export codacy` also lists the UI settings to change as operator steps.
3. **Limits come from the rules**: CCN 10 from `clean.complexity`, the line and parameter limits from `rules/limits.yml`; no exported file carries a number the catalogue does not hold.
4. **Tests exempt by rule**: `tests/**` is excluded from Bandit and Prospector, and Bandit's B404, B603 and B607 are off there, as in PKGMGR's configs.
5. **Docstring style as a rule setting**: a repository declares `docstring_style: args-returns` in `.quality/scanning.yml` (Args:/Returns: without a summary line, PKGMGR's style); the ruff and prospector exports then ignore the Google set (D203, D204, D213, D215, D400, D401, D404, D406 to D409, D413) plus D100 to D107, D200, D205, D212 and D415. Rejected: one docstring style for every repository (PKGMGR's style would fail everywhere).
6. **Opt-out**: `.quality/scanning.yml` of requirement 014 disables an export with a reason, like any other tool.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 015"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🧾 A · Exporters"]
        A1["⚙️ ruff, bandit, lizard, prospector from rules"] --> A2["📦 codacy with engines off and UI steps"]
        A2 --> A3["🔍 repo.tool-config-drift"]
        A3 --> A4{"🧪 Unit tests green?"}
        A4 -- "🔴 no: fix" --> A1
    end
    A4 -- "🟢 yes" --> B1
    subgraph B["🧪 B · First consumer"]
        B1["📥 Export into package-manager's Codacy branch"] --> B2{"🧾 Codacy on PKGMGR's PR shows no issue quality does not?"}
        B2 -- "🔴 no: fix" --> A1
        B2 -- "🟢 yes" --> BF{"💬 Operator feedback with a Codacy screenshot?"}
        BF -- "✏️ changes" --> A1
    end
    BF -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, hand-over to PKGMGR"]
```

## Acceptance Criteria

### Export

- [x] `quality export ruff`, `bandit`, `lizard` and `prospector` each write a config that the tool itself loads without error.
- [x] Every number in an exported file traces to a key in `rules/*.yml`; a unit test changes `clean.complexity`'s limit and sees the export follow.
- [x] `quality export codacy` disables every engine quality covers and prints the Codacy UI settings as operator steps.

### Drift

- [x] `repo.tool-config-drift` reports a config that differs from its export, and stays quiet for an opted-out tool with a reason.

### Docstring style

- [x] With `docstring_style: args-returns`, the ruff export ignores exactly the codes of decision 5, and a fixture docstring in PKGMGR's style passes.

### Tests

- Unit: every exporter, the limit tracing, the docstring style, the drift rule, the opt-out.
- Integration: each exported config loads in its tool on a fixture repository. Bandit and Prospector come from the flake's development shell, pinned by `flake.lock`; the package does not carry them.
- E2E: the exports replace PKGMGR's hand-written `.codacy.yml` and `.prospector.yaml` on its Codacy branch; Codacy on that pull request shows no issue quality does not report; operator checkpoint with a Codacy screenshot.
