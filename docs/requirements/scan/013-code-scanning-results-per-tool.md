# 013 - Code Scanning Results per Tool

## User Story

As the maintainer of many GitHub repositories, I want every tool quality bundles to upload its findings to GitHub code scanning as its own SARIF run, so that the ruleset "Require code scanning results" can require each tool by name and every pull request shows its alerts without a workflow per tool.

## Decisions (operator-confirmed 2026-11-28; do not re-litigate)

1. **One run per tool** (decision 8062347a): `quality check --all --sarif <file>` writes one SARIF run per bundled tool; `tool.driver.name` is the tool's key in `rules/tools.yml`, `automationDetails.id` is `quality/<tool>/`. Rejected: one combined run named `quality` (the ruleset could require only `quality` as a whole); one workflow per tool through `tool.yml` (15 jobs per repository, drift).
2. **Full scan only**: SARIF comes from `--all`, never from the differential gate. GitHub replaces earlier results of the same tool and category with a later upload, so a differential upload would close every alert outside the diff. Rejected: differential SARIF.
3. **Waived findings are left out** (operator decision 7d0e2366, 2026-12-16, replaces the earlier "waivers stay visible"): a finding a `.qualityignore.yml` entry or an inline `nocheck` waives is not in the SARIF. Rejected: an `external` suppression per waived result, because code scanning keeps a suppressed result open as an alert (GUI analysis 2419776289 carried the suppression, alert 12227 stayed open).
4. **GitHub limits enforced locally**: at most 20 runs per file, 25,000 results per run, 10 MB gzip, one run per tool and category per upload (GitHub since 2025-07-22); quality exits 2 naming the limit instead of uploading a file GitHub rejects.
5. **All repositories, opt-out in the repository** (decision 2d2aed85): every repository gets every bundled tool; `.quality/scanning.yml` of requirement 014 (decision 4 there) disables a tool with a reason; a disabled tool emits no run and prints as `not_covered`. Rejected: opt-in per repository (coverage drifts).
6. **Upload in the reusable workflow**: `quality.yml` runs the full SARIF scan on pushes to the default branch and on pull requests and uploads it with `github/codeql-action/upload-sarif` pinned by SHA, `security-events: write`. Where code scanning is not available (a private repository without GitHub Advanced Security), the step ends with a notice and keeps the SARIF as a workflow artifact; the job stays green.
7. **Audit seeds as their own run** (Skills proposal 2026-11-28 13:46, aligned as decision 2d2aed85 asked): kvb-quality-audit findings become the run `kvb-quality-audit`, its attestation sits in `run.properties`; kvb-release-cut keeps verifying the attestation file from the pinned install, never SARIF (alerts can be dismissed and lag the tree). Rejected: release-cut reading alerts.
8. **Ruleset order**: a tool becomes required in the ruleset only after its upload ran green on the default branch of every repository that enables it.
9. **Tool configs out of scope**: `quality export <codacy|prospector|bandit|lizard|ruff>` and switching off Codacy engines (decision 9a11fa1d) go to requirement 015.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 013"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🧾 A · SARIF writer"]
        A1["🗂️ One run per tool, severity map, waived findings left out"] --> A2["📏 Limits and diff-mode refusal"]
        A2 --> A3{"🧪 Unit and schema tests green?"}
        A3 -- "🔴 no: fix" --> A1
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["🌐 B · Workflow upload"]
        B1["⬆️ upload-sarif in quality.yml"] --> B2["🔒 Notice path without code scanning"]
        B2 --> B3{"🧪 Push to quality main uploads 15 runs?"}
        B3 -- "🔴 no: fix" --> B1
        B3 -- "🟢 yes" --> BF{"💬 Operator feedback with screenshots of the Security tab and the ruleset picker?"}
        BF -- "✏️ changes" --> B1
    end
    BF -- "👍 fits" --> C1
    subgraph C["🛡️ C · Audit run"]
        C1["🔎 kvb-quality-audit run with attestation properties"] --> C2{"🧪 Converter tests green?"}
        C2 -- "🔴 no: fix" --> C1
    end
    C2 -- "🟢 yes" --> D1["🏁 Review, commit with operator OK, release, hand-over to Skills"]
```

## Acceptance Criteria

### SARIF output

- [x] `quality check --all --sarif out.sarif` writes SARIF 2.1.0 that validates against the OASIS schema, with one run per enabled tool that ran.
- [x] Every run's `tool.driver.name` equals its `rules/tools.yml` key and `automationDetails.id` is `quality/<tool>/`; no two runs share tool and category.
- [x] Every result carries the quality rule id as `ruleId`, a level from its severity (critical and high: `error`, medium: `warning`, low: `note`) and a repository-relative path with line.
- [x] A finding waived in `.qualityignore.yml` is absent from the SARIF, while the same rule's unwaived finding stays (`test_a_waived_finding_is_left_out_of_the_upload`).
- [x] `--sarif` with `--staged` or `--base` exits 2.
- [x] Over 20 runs, over 25,000 results in a run or over 10 MB gzip exits 2 naming the limit.

### Opt-out

- [x] A tool disabled in `.quality/scanning.yml` with a reason emits no run and prints as `not_covered`; an entry without a reason exits 2.

### Workflow

- [x] `quality.yml` uploads with `github/codeql-action/upload-sarif@<sha>` under `security-events: write` on default-branch pushes and pull requests.
- [x] Without code scanning the step prints a notice, keeps the SARIF as an artifact and the job ends green.

### Audit

- [x] An audit run directory converts to a SARIF run `kvb-quality-audit` whose `run.properties` hold the attestation verdict, range and tree.

### Docs

- [x] `docs/ci/scanning.md` documents `--sarif`, the limits, the opt-out and the ruleset order of decision 8.

### Tests

- Unit: run grouping, severity map, each limit, diff-mode refusal, opt-out, audit conversion.
- Integration: `quality check --all --sarif` on a fixture repository with every bundled tool validates against the schema; a tool missing from the environment stops it with exit 2 and writes no SARIF file, so an upload never lacks the run of a tool that should have run.
- E2E: a push to quality main uploads one run per tool; the Security tab lists each tool by name and the ruleset "Require code scanning results" offers them; the operator checkpoint shows both screenshots.
