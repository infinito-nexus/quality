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
8. **No second user account** (operator decision 83cefdc4796d76ec of 2026-12-24): the audit agents run as the user who starts the audit. The digests of the section "Evidence" say that a file changed, not who wrote it. Rejected: an account of their own that can write neither the output nor the ledger, MEDUSA or the installed skills, since the operator would have to create and keep it on every machine for that one fact.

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

### Evidence (issue 65)

Each refusal has its clean case in the same test or beside it.

- [x] prepare and attest take the MEDUSA report themselves, of a private raw checkout of the range end and without the scan cache, and take none handed in; its sha256, seed count and waived count stand in the attestation: `test_the_report_is_taken_of_the_range_end_and_never_of_the_work_tree`, `test_an_attribute_of_the_range_never_rewrites_what_medusa_reads`, `test_a_scan_cache_the_agents_can_write_never_answers`, `test_the_attestation_binds_the_report_and_holds_only_for_it`.
- [x] A changed regular file MEDUSA never reads is a seed whose record must name it, unless the range only moved it, and it alone keeps no documentation range from being skipped: `test_a_file_the_range_only_moved_is_no_seed`, `test_a_picture_among_documents_keeps_the_range_documentation`, `test_a_changed_file_medusa_never_reads_is_a_seed_and_an_unchanged_one_is_none`, `test_a_file_medusa_never_reads_needs_a_record_that_names_it_and_no_accept_row`.
- [x] A changed or moved symbolic link and a changed submodule are seeds whose record must name them, and either one makes a documentation range a full audit: `test_a_changed_link_or_submodule_needs_a_record_that_names_it`, `test_a_moved_link_is_a_seed_since_it_may_point_elsewhere_and_a_deleted_one_is_none`, `test_a_link_or_submodule_among_documents_is_no_documentation`.
- [x] A budget that funds no hunter or no verifier per MEDUSA finding starts no audit and attests none: `test_a_budget_below_a_verifier_per_seed_starts_no_audit`, `test_a_run_whose_budget_never_funded_its_seeds_does_not_attest`.
- [x] The claimed invocations are at least the agents the run names and what its records take: `test_invocations_below_the_agents_the_run_names_are_refused`, `test_invocations_stay_between_what_the_records_take_and_the_budget`.
- [x] The record of a MEDUSA finding names its path and line, whatever its verdict: `test_a_confirmed_seed_has_to_name_its_place_too`.
- [x] A run its `run-metadata.json` does not call complete, or calls one of another tree, is refused, and a deferred unit gives `partial` with exit 1: `test_a_run_its_metadata_calls_incomplete_is_refused`, `test_a_deferred_unit_leaves_the_audit_partial`.
- [x] A rejected MEDUSA finding stays `partial` until its accept command ran and a fresh report no longer lists it: `test_a_rejected_seed_passes_only_once_its_accept_command_ran`.
- [x] A MEDUSA finding confirmed below the severity MEDUSA gave it stays `partial` like a rejected one: `test_a_finding_confirmed_below_what_medusa_gave_it_waits_for_the_operator`, `test_only_a_rating_below_the_one_of_medusa_waits`.
- [x] The report comes from the medusa release `lock.json` names by version and sha256, started from a private copy of its package: `test_a_medusa_other_than_the_one_the_lock_names_is_refused`, `test_a_medusa_script_planted_first_on_path_hides_no_finding`.
- [x] The attestation holds the sha256 of every run file it judged, and a file changed since refuses its reuse: `test_the_attestation_binds_every_file_it_judged`, `test_a_file_changed_after_the_attestation_refuses_its_reuse`.
- [x] The plan and the accept commands name installed files only, and an install that differs from the running copy is refused: `test_every_path_handed_out_outlives_the_private_copy_the_audit_ran_from`, `test_an_install_that_differs_from_the_running_copy_is_refused`.

A `needs_validation` record blocks even when its source is unchanged since an earlier audit confirmed it as low: decision 9 of requirement 011 holds, and no signed waiver passes one.

A range in which MEDUSA reads no file at all stays refused, as before.

This section departs from requirement 011 in four places. The report is taken without the scan cache of its decisions 4 and 7, since the audit agents can write that cache; it costs one MEDUSA run per prepare and per attest. The attestation of its decision 8 also holds `medusa` and `sha256` and knows the verdict `partial`. A link or submodule among documents ends the skip of its decision 3.

### Audit run

- [ ] `coverage-ledger.json` of the E2E run holds no unit with status `deferred`, and each of the six units of decision 7 has a verdict.

### Tests

- Unit: the docs-only exclusions, the tag glob, the anchor owner rule, the leaf swap, the coverage-wave limit; each with a negative control that fails on v1.3.0.
- Integration: prepare and attest on a temp repository with an unowned file, one coverage wave, attestation pass.
- E2E: audit of `v1.3.0..HEAD` on quality with the quick profile, attestation `pass`, no deferred units, REPORT.md at the operator checkpoint.
