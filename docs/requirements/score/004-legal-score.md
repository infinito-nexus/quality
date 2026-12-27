# 004 - Legal Score

## User Story

As the operator, I want each commit to show a ⚖️ legal score from licence and data-flow checks plus the legal review, so that an incompatible licence, a missing attribution or a new external request is caught before it is distributed.

## Decisions (operator-confirmed 2026-11-18; do not re-litigate)

1. **Stage B: rule family `legal.*`**: `legal.license-declared` (a LICENSE exists; manifest licence fields and SPDX headers agree with it), `legal.vendored-license` (every vendored or third-party folder named in `.quality/legal.yml` holds a licence file), `legal.dependency-license` (an added or changed dependency in a manifest or lockfile carries an allowlisted licence), `legal.external-request` (a new CDN, web font, analytics, embed or third-party API URL in code or templates), `legal.reuse` (`reuse lint`, only for repositories that opt into REUSE). Tools: `reuse`, `rg` and lockfile metadata; own code stays rule data (001 decision 2).
2. **Stage C**: `scancode-toolkit` detects licence texts and foreign copyright lines in changed files (`legal.foreign-origin`); OSS Review Toolkit evaluates the full dependency tree in CI on the default branch. Rejected for per-commit runs: ORT (minutes per run). Operator pick 2026-11-23: scancode never receives gettext catalogues (`*.po`, `*.pot`), whose text the source files it comes from carry, since each 4 MB catalogue of core cost 135 s and `--all` on core ran 35 min; a file scancode times out on stays `unchecked`, a note naming it, instead of aborting the run, while any other scan error still aborts. Rejected: scanning every catalogue with a longer timeout (the 360 s deep-tier budget is out of reach), and a timeout that keeps aborting the run.
3. **Allowlist is SPOT, keyed by the project licence**: `rules/legal.yml` holds one default allowlist per project licence that `legal.license-declared` reads (for an MIT project: MIT, MIT-0, BSD-2-Clause, BSD-3-Clause, Apache-2.0, ISC, MPL-2.0, 0BSD, CC0-1.0; a GPL-3.0 project also allows LGPL and GPL-3.0); a repository narrows or widens its default in `.quality/legal.yml`. An undeclared or unknown project licence leaves every dependency `unchecked` (decision 8). A build- or test-only dependency that is never distributed is exempt, and ORT reads the same exempt paths as path excludes. Operator pick 2026-11-20: MIT-0 joins the permissive group, since the first ORT run on main found cffi 2.1.1 under it; it is MIT without the attribution condition.
4. **Weights like security**: blocker 50 (an incompatible distributed licence, a vendored file without licence, foreign code under an incompatible licence), finding 25 (missing attribution, NOTICE or header; a new external request; missing REUSE data in an opted-in repository), note 0. ⚖️ = 100 minus the sum, at least 0.
5. **Review on top**: `kvb-quality-legal` runs `quality --staged --json` for `legal.*` first, then its `checks.md` review only for what no tool sees (origin of a pasted block, personal data, trademarks); a value that includes review findings carries the `~` mark.
6. **Accepted false positives**: as for security: `accept` with rule, path, sha1, line and reason, only after an independent review judged the hit a false positive or by design (in skills: `kvb-think-criticize`; Quality's own texts name no skills skill, 003 decision 8); the commit message names each.
7. **Gate like security**: a blocker forbids the commit (exit 4); ⚖️ below 100 asks the operator (exit 3).
8. **Licence source**: most lockfiles carry no licence field and the scan runs offline, so `quality db update` stores registry licence metadata (PyPI, npm and the other ecosystems Quality bundles) in the offline bundle. A dependency without licence data there is `unchecked`: a note naming it, and the ⚖️ value carries the `~` mark; it never counts as clean. Rejected: installing packages for trivy licence scanning per commit (slow, needs network). Operator pick 2026-11-19: `quality db update --licenses <repo>` (repeatable) rebuilds the licence index from the exact pins of each named repository's HEAD and staging index (a newly staged dependency gets its licence before the commit), looked up in deps.dev (PyPI, npm, crates.io, Go, Maven, NuGet), Packagist (a licence list is a choice: OR) and RubyGems, any other licence list needing every licence (AND); a pin no registry answers for, or answers with no SPDX licence (`non-standard`, `NOASSERTION`, `unknown`, a malformed id), gets no entry and stays `unchecked`, never a blocker; `quality db update` without `--licenses` carries the previous index and its digest over unchanged, since licence data never ages; URLs, timeout, response size, package count and the non-SPDX values are rule data.
9. **Every declared licence is judged** (proposed by an agent on 2026-12-24, not confirmed yet): `legal.license-declared` judges each SPDX header of a file, not only the first of its top, and the whole expression.
   - **The file's own licence**, the first header of its top or a manifest field: it names an id of the project licence, and one choice it offers needs nothing the allowlist of decision 3 leaves out. So `MIT AND GPL-3.0-only` is a finding in an MIT project and `MIT OR GPL-3.0-only` is not.
   - **Stays a finding**: an own licence that names an allowed one alone, such as Apache-2.0 in an MIT project, since it still names another licence than the project's. Rejected: letting it pass, which would leave a copied file without a word about its origin.
   - **Each further header** names the licence of a part, so the allowlist alone judges it: Apache-2.0 below the own MIT header passes and GPL-3.0-only is a finding. Rejected: judging it like the own one, which would report every bundle that keeps the headers of its parts.
   - **`unchecked`**, never clean: a declared licence in a project whose licence is unknown, one that needs another licence where the project licence has no allowlist (Apache-2.0, LGPL-3.0, AGPL-3.0, MPL-2.0), and an expression that does not parse. One note stands for every place with the same expression.
   - **No header**: behind the own one, a tag in text the file only stores, such as a string, a code span or a code block of Markdown, one without a licence id, and any further tag of a file that lists the licences of others, such as a notice or a patch. Rejected: every tag wherever it stands, since a test of such a header would be a finding.
   - **Read as text of the file**, so a header in one still counts: a heredoc, a block of YAML or TOML, a code block of reStructuredText or HTML, and a string over several lines of another language than Python, JavaScript, TypeScript, Go, Java, Kotlin, C# and Rust. A template literal inside another one ends that one at its first backtick.

## Approach

```mermaid
flowchart TD
    subgraph B["⚖️ B · Rules"]
        B1["📜 legal.* rules and allowlist"] --> B2{"🧪 Fixture per rule, negative controls green?"}
        B2 -- "🔴 no: fix" --> B1
        B2 -- "🟢 yes" --> B3["🔢 Score and gate in kvb-quality-score"]
        B3 --> BF{"💬 Operator feedback?"}
        BF -- "✏️ changes" --> B1
    end
    BF -- "👍 fits" --> C1
    subgraph C["🔬 C · Deep scans"]
        C1["🧬 scancode per commit, ORT in CI"] --> C2{"🧪 Foreign-origin fixture caught?"}
        C2 -- "🔴 no: fix" --> C1
        C2 -- "🟢 yes" --> CF{"💬 Operator feedback?"}
        CF -- "✏️ changes" --> C1
    end
    CF -- "👍 fits" --> D1["🏁 Release, skills 022 raises the pin"]
```

## Acceptance Criteria

### Rules

- [x] `rules/legal.yml` defines the five stage-B ids of decision 1 with tool and severity.
- [x] A fixture adding an Apache-2.0 runtime dependency to an MIT project gives no hit; one adding a GPL-3.0 runtime dependency gives one `legal.dependency-license` blocker; the same GPL-3.0 dependency in a GPL-3.0 project gives no hit.
- [x] A fixture dependency without licence data in the bundle gives one `unchecked` note, `legal_unchecked` 1 and a ⚖️ value with `~`; it is never reported clean.
- [x] `quality db update --licenses <fixture repo>` against stubbed registries stores the registry licence of each exact pin at HEAD or only staged, so a GPL-3.0 pin staged in an MIT fixture gives one `legal.dependency-license` blocker, while a pin the registries do not answer for or answer `non-standard` stays `unchecked`; a later `quality db update` without `--licenses` keeps the index and its digest, so the blocker stays; a first update without `--licenses` writes no index; a non-https registry URL is refused before any request.
- [x] A fixture adding a web-font URL to a template gives one `legal.external-request` finding.
- [x] A fixture vendor folder without a licence file gives one `legal.vendored-license` blocker.
- [x] Hits on unchanged lines never count under `--staged` or `--base`.
- [x] `test_every_spdx_header_agrees_with_the_project_licence`: a foreign SPDX header below the project's own one, one beyond the top of a file and one that needs a foreign licence too give one `legal.license-declared` finding each, an allowed one below the own one gives none; one in a project of unknown licence gives an `unchecked` note.
- [x] `test_a_header_of_an_unknown_project_licence_is_named_in_a_note`: files that declare the same licence share one note.
- [x] `test_a_manifest_field_that_needs_a_foreign_licence_is_a_finding`: a manifest field is compared like an own header.
- [x] `test_a_header_below_the_top_counts_unless_the_file_only_stores_it`, `test_a_text_the_file_stores_licenses_nothing` and `test_a_notice_may_name_the_licences_of_others`: a stored tag and the further tags of a notice are no headers.

### Score

- [x] `quality --staged --json` reports `legal` (number), `legal_blockers` and `legal_unchecked` (counts).
- [x] `kvb-quality-score` takes `--legal <n|~n>` and `--legal-blockers <count>`; one blocker exits 4.

### Stage C

- [x] A GPL header pasted into a fixture MIT project gives one `legal.foreign-origin` blocker.
- [x] The CI workflow runs ORT on the default branch only and uploads its report.
- [x] `test_scancode_never_receives_a_gettext_catalogue`: neither scancode rule binds a `*.po` or `*.pot` file.
- [x] `test_a_scancode_timeout_leaves_the_file_unchecked`: a file scancode timed out on gives one `unchecked` note and no finding. One it may have left early keeps its findings beside the note, and an early end on a licence file leaves the holders of its files unchecked: `test_a_file_past_the_soft_limit_keeps_its_findings_and_is_named_unchecked`, `test_a_licence_file_past_the_soft_limit_leaves_the_holders_of_its_files_unchecked`.
- [x] `test_a_timed_out_licence_file_leaves_the_holders_of_its_files_unchecked`: a file whose nearest licence file timed out gives an unchecked `legal.foreign-copyright` finding, never a holder finding.
- [x] `test_any_scancode_error_but_a_timeout_aborts_the_run` and `test_a_scancode_run_without_a_report_aborts_the_run_naming_its_last_error`: any other scan error, a header error beyond the timed-out files, and a missing report abort the run.

### Tests

- **Unit**: one fixture per rule id, each with a negative control (the fixture without its trigger gives no hit).
- **Integration**: `kvb-quality-legal` on a fixture repository prints the ⚖️ line and exits 4 on a blocker.
- **E2E**: n/a: no page; skills 022 runs it through a real commit.
