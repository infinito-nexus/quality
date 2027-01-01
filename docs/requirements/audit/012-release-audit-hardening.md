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

Decisions 9 to 13 were proposed by an agent for release 1.8.1 and take effect with the merge. They hold for `security.py` of `kvb-quality-security`, which takes the MEDUSA report.

9. **A scan runs no program of the examined repository** (requirement 001, decision 10): git blanks every filter command its config names, whatever bytes the name of the driver holds, and never enters the work tree of a submodule. git and MEDUSA are looked up on the absolute entries of `PATH` and are refused when they lie inside that repository.
10. **git's file names stay as they are**: a name git lists that is no UTF-8 stops the scan with exit 2 and is told, for `exceptions.py` and `principles.py` too. Rejected: scanning such a file under a decoded name, because the ledger, the cache key and the report would then have to carry bytes that are no text.
11. **Every changed file is scanned or named**: a regular file that cannot be read is `not covered`, and a change of which nothing could be read has no score. Links and submodules, which nobody follows, are named as `not followed` and leave the score alone. Rejected: counting them as `not covered`, since a change of one link would then have no score.
12. **Every scanned file has a place of its own**: files MEDUSA's path exclusions drop move below a top folder no path of the change starts with, and a scan that would hold fewer files after the move is refused. A path `quality check` refuses, such as one with a `..` part, stops the scan with exit 2, as it stops the check.
13. **Linters by allow-list**: MEDUSA finds only the linters `bandit`, `gitleaks`, `hadolint`, `semgrep` and `shellcheck`, each outside the examined repository, with a canary test that proves it takes no configuration file from the change and runs nothing of it. They get an environment by allow-list as the tools of the check do, without metrics, so no variable of theirs counts either. Tools that run code their configuration names, such as `eslint` and `ansible-lint`, stay out, and so does `trivy`, which fetches the modules a scanned file names. A file that configures a linter is scanned under a neutral name or named as not covered. The run lies in a folder below `TMPDIR` that only the user may enter and that holds settings of its own which set nothing, and stderr names the linters MEDUSA could start. Rejected: a list of configuration files alone, because `package.json` can configure one too; the state folder of the user as place of the run, because MEDUSA drops findings by the words in the path, and that path holds the name of the home folder.

Decisions 14 and 15 are the operator's (decision e4ecb1e480a63ac3 of 2026-12-26). Refused with the same decision: a switch that keeps the findings of a repository out of GitHub code scanning.

14. **One verifier per line**: one verifier judges all MEDUSA findings on a line together, two past `quick` as before, and each finding keeps a record of its own. It replaces one verifier per finding: one release audit took 71 agents, and 22 of its 49 findings stood on the same lines as others.
15. **Judgements of unchanged files are carried over**: `--carry <tree>` takes the units and records of an earlier audit, whichever verdict it had, as long as every file they name is an unchanged regular file of the audited tree. A fresh hunter reads every changed file no carried judgement read as it is now, and the callers of every file changed since the carried audit; a file of the range that an earlier audit read and nobody changed since is not read again. A fresh critic judges the whole, and the attestation says which judgements came from the audit of which tree and names the sha256 of that audit's files, so one replaced between prepare and attest is refused and the code scanning upload keeps a carried hole open. `audit.py` carries, the agents never copy a run. Never carried: a `needs_validation` record, a unit left `blocked` or `deferred`, a judgement that rests on a link or a submodule, and a judgement a newer audit made anew. What is not carried is due: the plan lists it, and attest refuses until it has a new judgement; a unit that only says nobody has to read it is none, and a range of documents is not skipped while something is due or a carried hole blocks. Risk the operator took: an old mistake stays longer. No script can list the callers of a changed file for every language, so that part rests on the agents.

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
- [x] A budget that funds no hunter or no verifier per line with MEDUSA findings starts no audit and attests none: `test_a_budget_below_a_verifier_per_seed_starts_no_audit`, `test_a_run_whose_budget_never_funded_its_seeds_does_not_attest`.
- [x] The claimed invocations are at least the agents the run names and what its records take: `test_invocations_below_the_agents_the_run_names_are_refused`, `test_invocations_stay_between_what_the_records_take_and_the_budget`.
- [x] The record of a MEDUSA finding names its path and line, whatever its verdict: `test_a_confirmed_seed_has_to_name_its_place_too`.
- [x] A run its `run-metadata.json` does not call complete, or calls one of another tree, is refused, and a deferred unit gives `partial` with exit 1: `test_a_run_its_metadata_calls_incomplete_is_refused`, `test_a_deferred_unit_leaves_the_audit_partial`.
- [x] A rejected MEDUSA finding stays `partial` until its accept command ran and a fresh report no longer lists it: `test_a_rejected_seed_passes_only_once_its_accept_command_ran`.
- [x] A MEDUSA finding confirmed below the severity MEDUSA gave it stays `partial` like a rejected one: `test_a_finding_confirmed_below_what_medusa_gave_it_waits_for_the_operator`, `test_only_a_rating_below_the_one_of_medusa_waits`.
- [x] The attestation names under `medusa` the `scanners` that took part, MEDUSA and each linter of decision 13, and a scan that went without one of them is refused by prepare and by attest with the name of the missing one, since a clean report proves nothing about what that one looks for: `test_a_scan_that_went_without_one_of_its_scanners_is_refused_and_names_it`, `test_the_scanners_of_a_plan_are_those_the_scan_found_on_this_machine`, `test_a_range_no_scanner_has_a_file_of_names_none`.
- [x] The report comes from the medusa release `lock.json` names by version and sha256, started from a private copy of its package: `test_a_medusa_other_than_the_one_the_lock_names_is_refused`, `test_a_medusa_script_planted_first_on_path_hides_no_finding`.
- [x] The attestation holds the sha256 of every run file it judged, and a file changed since refuses its reuse: `test_the_attestation_binds_every_file_it_judged`, `test_a_file_changed_after_the_attestation_refuses_its_reuse`.
- [x] The plan and the accept commands name installed files only, and an install that differs from the running copy is refused: `test_every_path_handed_out_outlives_the_private_copy_the_audit_ran_from`, `test_an_install_that_differs_from_the_running_copy_is_refused`.

- [x] Findings on one line share a verifier in the budget and in the invocations, and each still needs its own record: `test_findings_on_one_line_share_a_verifier_and_another_line_takes_its_own`, `test_every_finding_on_one_line_keeps_a_record_of_its_own`.
- [x] With `--carry` a judgement that names only unchanged files holds without an agent, and the attestation names its tree, also over several audits: `test_a_judgement_of_unchanged_files_holds_and_names_its_tree`, `test_a_chain_of_audits_names_each_tree_and_the_newest_judgement_wins`, `test_a_carried_finding_needs_no_verifier_in_the_budget`.
- [x] A judgement that names a changed or deleted file, or that was left open, falls, and a changed file nobody read again is refused: `test_a_check_that_rests_on_a_changed_file_is_done_again`, `test_a_check_that_read_through_a_link_or_a_submodule_is_done_again`, `test_a_deleted_file_ends_every_check_that_names_it`, `test_what_an_audit_left_open_is_never_carried`, `test_a_changed_file_nobody_read_again_is_refused`, `test_an_audit_never_rests_on_carried_checks_alone`.
- [x] What falls or was left open needs a new judgement, and a candidate found again needs a record of this audit: `test_a_finding_that_is_not_carried_needs_a_new_record_and_a_new_check`, `test_a_check_an_audit_left_open_is_due_in_the_next`, `test_a_check_that_is_due_is_never_waved_through_unread`, `test_a_range_of_documents_is_skipped_only_when_nothing_carried_is_open`, `test_a_candidate_found_again_needs_a_record_of_this_audit`, `test_a_record_that_is_due_takes_a_verifier_in_the_budget`.
- [x] A damaged earlier run or attestation is a usage error: `test_a_damaged_file_an_attestation_names_is_a_usage_error`, `test_an_attestation_that_carried_from_no_tree_id_is_a_usage_error`.
- [x] A carried hole of high severity still blocks: `test_a_confirmed_hole_that_is_carried_still_blocks`, and stays in the code scanning upload: `test_a_finding_taken_over_from_an_earlier_run_is_exported_too`.
- [x] Only a full audit of another tree with the same upstream and profile, whose files its attestation still names, is carried, and its attestation answers no request without `--carry`: `test_only_a_full_audit_of_another_tree_with_the_same_profile_is_carried`, `test_a_run_changed_after_its_attestation_carries_nothing`, `test_an_attestation_that_carried_answers_no_request_that_does_not`.
- [x] An earlier audit that was replaced or left out after a plan or an audit rested on it carries nothing, and stops the code scanning upload when its `findings.json`, `coverage-ledger.json` or `run-metadata.json` changed, as does the audit the upload is for: `test_an_audit_replaced_after_the_plan_is_never_attested_from`, `test_an_audit_replaced_after_a_newer_one_rested_on_it_carries_nothing`, `test_an_audit_a_newer_one_rested_on_never_drops_out_of_the_chain`, `test_an_earlier_run_that_changed_or_is_gone_stops_the_export`, `test_findings_replaced_after_the_attestation_stop_the_export`.

A `needs_validation` record blocks even when its source is unchanged since an earlier audit confirmed it as low: decision 9 of requirement 011 holds, and no signed waiver passes one.

A range in which MEDUSA reads no file at all stays refused, as before.

This section departs from requirement 011 in five places. The report is taken without the scan cache of its decisions 4 and 7, since the audit agents can write that cache; it costs one MEDUSA run per prepare and per attest. The attestation of its decision 8 also holds `medusa` and `sha256` and knows the verdict `partial`. A link or submodule among documents ends the skip of its decision 3. With `--carry` the attestation of its decision 8 also holds `carry`, `sources` and `carried`.

### Scan copy (release 1.8.1)

- [x] A filter driver whose name is no UTF-8 and one of a submodule run no command: `test_a_filter_driver_whose_name_is_no_utf8_runs_no_command_either`, `test_the_added_lines_never_enter_the_work_tree_of_a_submodule`, `test_a_submodule_is_never_entered`.
- [x] git, MEDUSA and the interpreter of MEDUSA inside the examined repository or behind a relative or empty entry of `PATH` never run: `test_a_git_in_the_repository_never_runs_behind_an_empty_path_entry`, `test_a_git_that_lies_in_the_repository_is_refused`, `test_a_program_behind_an_empty_path_entry_never_runs`, `test_an_interpreter_inside_the_repository_never_runs`, `test_a_medusa_inside_the_repository_is_refused`.
- [x] A changed name that is no UTF-8 stops the scan, `exceptions.py` and `principles.py` with exit 2 and is told, also beside a file with U+FFFD in its place and under `core.quotepath=false`; a change that renames or deletes such a file is scanned: `test_a_changed_name_that_is_no_utf8_stops_the_scan_and_is_told`, `test_a_changed_name_that_is_no_utf8_is_told_and_never_becomes_another`, `test_a_changed_name_that_is_no_utf8_exits_2_and_is_told`, `test_a_change_that_renames_or_deletes_a_name_that_is_no_utf8_is_scanned`.
- [x] A path `quality check` refuses stops the scan with exit 2 and is told, and the folder for the linters is a new one: `test_a_path_the_check_refuses_stops_the_scan`.
- [x] A changed regular file that cannot be read or is not on disk is named as not covered and gives no score alone, while a change that only deletes files still scores: `test_a_changed_file_that_is_not_on_disk_is_named_and_gives_no_score_alone`, `test_a_changed_file_nobody_may_read_is_named_and_gives_no_score_alone`, `test_a_change_that_only_deletes_files_scores_and_names_nothing`, `test_a_full_disk_gives_no_score`, `test_a_changed_file_in_a_folder_nobody_may_enter_is_named`.
- [x] No flag of the index, no setting of the repository and no index that dropped a file still on disk hides a changed file, and a repository whose work tree lies elsewhere is refused: `test_no_flag_and_no_setting_of_git_hides_a_changed_file`, `test_a_changed_file_the_index_no_longer_holds_is_scanned_while_it_is_on_disk`, `test_a_work_tree_beside_the_folder_asked_for_is_a_usage_error`, `test_a_file_changed_under_an_old_date_is_scanned`.
- [x] What lies behind a link or gave way to a folder is no changed file, and the added lines keep the settings of the caller, the index a hook names and what a partial clone fetches: `test_a_file_behind_a_link_or_replaced_by_a_folder_is_no_changed_file`, `test_no_variable_of_the_caller_moves_an_added_line_or_a_name`, `test_the_added_lines_keep_the_settings_of_the_caller`, `test_the_added_lines_read_the_index_a_hook_names`, `test_the_added_lines_of_a_partial_clone_fetch_what_it_left_out`.
- [x] A changed link, submodule or nested repository is named as not followed: `test_links_and_submodules_are_named_and_leave_the_score_alone`.
- [x] A file moved out of an excluded folder and a changed file at the path it would move to are both scanned and reported, and a move that would lose a file stops the scan: `test_a_moved_file_never_takes_the_place_of_another_changed_one`, `test_a_moved_mjs_file_keeps_apart_from_a_folder_named_like_its_place`, `test_a_move_that_would_lose_a_file_stops_the_scan`.
- [x] No configuration file in the change or in a folder above the scan and no variable of a linter switches a rule off or runs a command, with MEDUSA's own search and with each allowed linter: `test_no_configuration_in_or_above_the_change_switches_a_rule_off`, `test_bandit_takes_no_configuration_of_the_change`, `test_gitleaks_takes_no_configuration_of_the_change`, `test_hadolint_takes_no_configuration_of_the_change`, `test_semgrep_takes_no_configuration_of_the_change`, `test_shellcheck_takes_no_configuration_of_the_change`, `test_every_linter_of_the_allow_list_has_a_canary`, `test_medusa_and_its_linters_get_an_allow_listed_environment`.
- [x] MEDUSA finds the allowed linters outside the repository and no other program: `test_medusa_finds_the_linters_of_the_allow_list_only`, `test_a_linter_inside_the_repository_never_runs_and_hides_no_other`, `test_a_linter_keeps_its_interpreter_its_own_path_and_the_folders_outside_the_repository`, `test_a_linter_gets_no_device_as_the_path_of_its_report`, `test_a_linter_whose_interpreter_does_not_start_hides_no_other`, `test_a_linter_on_a_file_system_that_starts_no_program_is_not_named`, `test_a_linter_of_the_main_checkout_never_runs_for_a_linked_work_tree`.
- [x] A linter takes part once it reports a small file with a known fault, started as MEDUSA starts it; one that does not counts as missing: `test_a_linter_that_reports_no_known_fault_counts_as_missing_and_never_scans`.
- [x] A file that configures a linter is scanned under a neutral name or named, and the scan runs in a private folder it removes: `test_a_file_that_configures_a_linter_is_scanned_under_a_neutral_name_or_named`, `test_a_scan_runs_in_a_private_folder_below_tmpdir_and_leaves_none`.

### Repositories handed over with their git directory (release 1.10.2)

- [x] The audit reads what the ids of the range stand for: an object of either end, or of the tree `--carry` names, that holds other bytes than its id stands for ends it with exit 2, and a commit graph never gives a commit another tree: `test_an_object_with_other_bytes_than_its_id_stands_for_ends_the_audit`, `test_a_commit_graph_never_gives_a_commit_another_tree`, `test_a_range_from_the_empty_tree_is_checked_too`, `test_the_tree_an_audit_carries_from_is_checked_too`.
- [x] That check never waits on what git complains of, and its refusal empties the accept commands of an earlier run: `test_a_streamed_git_that_complains_at_length_never_blocks`, `test_an_object_with_other_bytes_leaves_no_accept_command_of_an_earlier_run`.
- [x] The diff an audit agent sees shows the commits and every changed submodule, never a file of the work tree: `test_the_diff_of_the_plan_shows_the_commit_and_never_the_work_tree`.
- [x] A repository whose work tree lies elsewhere is refused by the audit, `exceptions.py` and `principles.py` too, as the scan does: `test_another_work_tree_than_the_folder_asked_for_is_never_audited`, `test_a_work_tree_beside_the_folder_asked_for_is_never_read`.
- [x] Neither the refresh of the vulnerability database nor the review starts a program of the repository it reads: `test_check_never_updates_with_a_trivy_of_the_checked_repository`, `test_a_medusa_of_the_reviewed_repository_never_starts`, `test_an_interpreter_of_the_reviewed_repository_never_starts_medusa`, `test_the_medusa_asked_for_its_version_gets_no_folder_of_the_reviewed_repository`.
- [x] A choice such as `{md,txt}` in a glob reaches each document it names, and braces that choose no file name leave a document a document: `test_a_document_a_folder_or_glob_reference_reaches_is_never_docs`, `test_braces_that_choose_no_file_name_leave_a_document_a_document`.

### One place each audit reads from (release 1.10.3)

- [x] The audit and the calls of its plan read the range from a store of their own, where git made each id from the bytes, so neither a second copy of an object nor a later change of the repository shows other files; the store goes with the verdict and lies in the checked `--out` directory, whatever its name: `test_a_second_copy_of_an_object_never_shows_other_bytes`, `test_the_calls_of_the_plan_read_what_the_audit_read`, `test_the_object_store_ends_with_its_audit`, `test_an_out_dir_swapped_for_a_link_after_its_check_never_gets_or_loses_a_store`, `test_a_store_replaced_while_git_fills_it_ends_the_audit`, `test_medusa_reads_the_range_whatever_the_name_of_the_out_directory`.
- [x] A glob binds its document however a shell or a program spells it, in a file git takes for binary and under a path with a line break too, and a line that names no document binds none: `test_a_glob_reaches_its_document_however_it_is_spelled`, `test_a_file_git_takes_for_binary_or_splits_still_binds_its_documents`, `test_a_glob_only_the_start_of_the_range_holds_still_binds_its_document`, `test_a_line_that_names_no_document_reaches_none`, `test_a_translation_catalogue_binds_no_document`, `test_the_pathspecs_the_caller_reads_never_change_what_binds_a_document`.
- [x] A line is searched for globs in time linear in its length: `test_a_long_hostile_line_is_read_in_linear_time`.
- [x] A repository whose config names another work tree is refused by `quality check` too, and no program or module of the repository starts behind a second name of its folder: `test_a_repository_whose_config_names_another_work_tree_is_refused`, `test_every_honest_way_into_a_work_tree_is_taken`, `test_the_work_tree_the_caller_names_is_taken`, `test_no_interpreter_of_the_target_starts_a_tool_from_outside`, `test_a_script_of_the_review_imports_nothing_of_the_reviewed_repository`.

### More ways to a document (release 1.11.0)

- [x] A glob binds its document from the folder of the file that holds it too, whatever the case, with a variable as its suffix, a backslash or a nested extended glob, and in a script an attribute calls binary: `test_a_glob_reaches_a_document_from_the_folder_of_its_own_file`, `test_a_glob_reaches_its_document_however_it_is_spelled`, `test_a_file_git_takes_for_binary_or_splits_still_binds_its_documents`, `test_two_paths_that_end_alike_after_a_line_break_hide_no_glob`. Left out and named in `SKILL.md`: a suffix put together in another way than `*.$EXT`, a glob a continued line breaks apart, one on a line that is no plain UTF-8 in a file with a NUL, and an unquoted glob of wildcards alone.
- [x] The search takes time linear in the lines of the repository: `test_many_lines_with_a_bracket_are_searched_in_linear_time`.
- [x] git fills the object store through the descriptor the audit checked, so a store swapped for a moment gets nothing: `test_a_store_swapped_and_put_back_while_git_fills_it_gets_every_object`.
- [x] The git of a check, a review and an audit gets no folder of the repository on its `PATH`, a link out of the repository counts as inside, and `kvb-quality-python` drops `PYTHONPATH`: `test_a_git_gets_no_folder_of_the_repository_on_its_path`, `test_a_link_out_of_the_repository_on_path_counts_as_inside`, `test_the_python_step_installs_the_package_behind_kvb_quality_python`.
- [x] A name that is no UTF-8 ends the audit with exit 2 and a reason: `test_a_name_that_is_no_utf8_ends_the_audit_as_a_usage_error`.

### Audit run

- [ ] `coverage-ledger.json` of the E2E run holds no unit with status `deferred`, and each of the six units of decision 7 has a verdict. Open: no attestation passes while a unit is `deferred` (`test_a_deferred_unit_leaves_the_audit_partial`), but whether that run judged the six units stands only in its `coverage-ledger.json`, and this repository does not hold it. To be seen by the person who has that file: no unit in it is `deferred`, and each of the six is named with its verdict.

### Tests

- Unit: the docs-only exclusions, the tag glob, the anchor owner rule, the leaf swap, the coverage-wave limit; each with a negative control that fails on v1.3.0.
- Integration: prepare and attest on a temp repository with an unowned file, one coverage wave, attestation pass.
- E2E: audit of `v1.3.0..HEAD` on quality with the quick profile, attestation `pass`, no deferred units, REPORT.md at the operator checkpoint.
