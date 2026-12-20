# 012 - Release Audit Hardening

## User Story

As the maintainer who releases through kvb-release-cut, I want the release audit to close the four defects audit run 3 confirmed and to leave no unit unreviewed, so that a `pass` attestation means every changed file of the range was in scope, under a trusted output path, and looked at.

## Decisions (operator-confirmed 2026-11-29; do not re-litigate)

1. **Scope from validation** (pick "Validate first"): the four findings of run 3 that a read-only validation on v1.3.0 confirmed; the trivy finding was rejected (`rules/tools.yml` parse markers and `image/scan.py` hold) and stays out.
2. **Coverage wave** (pick "Allow coverage wave"): the quick profile keeps one hunt wave plus one extra wave limited to files no reviewer owned; the reviewed-path gate stays strict. Rejected: pre-assigning every file (more planning tokens), relaxing the gate on quick (unowned files would pass).
3. **Docs-only means docs**: dependency manifests (`requirements*.txt`, `constraints*.txt`, any lockfile) and agent-instruction files (`AGENTS.md`, `AGENT.md`, `CLAUDE*.md`, `.github/copilot-instructions.md`, `.cursor/**`, `docs/agents/**`) never count as documentation, since they change what gets installed or what agents do. The skip is fail-closed: a docs file counts only while no non-documentation file of either range end reaches it by path, base name, the name of a folder above it, or a glob, so a folder an agent instruction binds (`docs/contributing/`) or a glob a script reads (`docs/*.txt`) plans the full audit (amended 2026-12-17 after the v1.6.0 audit). A chain of documentation files counts as a reach too: an instruction that names `CONTRIBUTING.md`, which names `documentation/style/` or holds a glob such as `banner*.png`, reaches every file there or every match (operator pick 48c8fda6, 2026-12-18).
4. **Release tags are plain**: the default range starts only at a tag matching `^v[0-9]+\.[0-9]+\.[0-9]+$`; prerelease, nightly and four-part tags are skipped. Rejected: name-order changes (validation showed they only widen the range).
5. **Trusted output anchors** (revised by the operator 2026-11-29): in a user namespace that maps no root, an `--out` ancestor owned by the overflow uid counts only when nobody but its owner can write it, sticky bit or not; every other ancestor must belong to the effective uid or root and be sticky or writable by no one else. Rejected: never trusting the overflow uid (in the agent sandbox `/` and `/home` show up as 65534, so every `--out` would fail); trusting it like root (a sticky shared directory of another user turns trusted).
6. **No path reuse after resolve**: the audit writes below `--out` through a directory file descriptor opened with `O_NOFOLLOW`, never through the resolved path again.
7. **No deferred units**: the E2E run gives each of run 3's six deferred units a verdict (reviewed, finding, or `not_covered` with its reason): audit-skill dependencies, attestation-to-tree binding, attestation naming by tree alone, rejection-to-waiver tracing, deleted paths outside the reviewed-path gate, `packed()` of `quality image` without byte cap or timeout.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 012"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔧 A · Fixes"]
        A1["📄 Docs-only exclusions, plain tag glob"] --> A2["🔒 Anchor trust, O_NOFOLLOW writes"]
        A2 --> A3["🌊 Coverage wave on quick"]
        A3 --> A4{"🧪 Unit tests with negative controls green?"}
        A4 -- "🔴 no: fix" --> A1
    end
    A4 -- "🟢 yes" --> B1
    subgraph B["🛡️ B · Audit run"]
        B1["🔎 Audit v1.3.0..HEAD, quick profile"] --> B2{"🧾 Six deferred units have verdicts, attestation pass?"}
        B2 -- "🔴 no: fix" --> A1
        B2 -- "🟢 yes" --> BF{"💬 Operator feedback on REPORT.md?"}
        BF -- "✏️ changes" --> A1
    end
    BF -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, hand-over to Skills"]
```

## Acceptance Criteria

### Scope

- [x] `docs_only()` is false for a range that changes only `requirements/base.txt`, `constraints/prod.txt`, `.github/copilot-instructions.md`, `.cursor/rules/a.md`, `docs/agents/a.md`, `AGENT.md` or `CLAUDE.local.md`: `test_build_inputs_and_agent_instructions_are_never_docs`.
- [x] `docs_only()` is false for a range that changes only `docs/contributing/new.md` while `AGENTS.md` binds `docs/contributing/`, or only `docs/other.txt` while a script globs `**/*.txt`; it stays true for a docs file nothing reaches: `test_a_document_a_folder_or_glob_reference_reaches_is_never_docs`, `test_a_document_nothing_reaches_stays_docs_only`.
- [x] With tags `v1.0.0` and `v1.0.1-rc1` on later commits, the default range starts at `v1.0.0`.

### Output path

- [x] In a namespace without root, an `--out` under a sticky shared directory owned by the overflow uid exits 2 naming the directory, while one under directories its owner alone can write is accepted: `test_an_out_under_a_sticky_shared_overflow_directory_is_refused_naming_it`, `test_an_out_under_overflow_directories_only_their_owner_writes_is_accepted`.
- [x] A test that swaps the `--out` leaf for a symlink after `resolve()` finds every write inside the original directory: `test_a_leaf_swapped_for_a_link_right_after_resolve_never_receives_a_write`.

### Waves

- [x] With an unowned file after wave 1, the quick profile runs one coverage wave whose units list only unowned files, and attest passes the reviewed-path gate; a second hunt wave is refused.

### Audit run

- [ ] `coverage-ledger.json` of the E2E run holds no unit with status `deferred`, and each of the six units of decision 7 has a verdict.

### Tests

- Unit: the docs-only exclusions, the tag glob, the anchor owner rule, the leaf swap, the coverage-wave limit; each with a negative control that fails on v1.3.0.
- Integration: prepare and attest on a temp repository with an unowned file, one coverage wave, attestation pass.
- E2E: audit of `v1.3.0..HEAD` on quality with the quick profile, attestation `pass`, no deferred units, REPORT.md at the operator checkpoint.
