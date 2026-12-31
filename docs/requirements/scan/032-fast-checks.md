# 032 - Fast Checks

## User Story

Quality is the checker that every repository of the project runs before a commit and in CI. A check of 36 changed files kept a person waiting for 18 seconds, and every pull request of this repository waited half an hour for its tests. With this requirement the check answers in a few seconds and CI in about ten minutes, with the same findings.

As a developer or agent who commits many times a day, I want the check to do each piece of work once and only the work whose result can change its answer, so that I run it before every commit instead of around it.

## Decisions

1. **Same findings**: no rule, finding, test, exit code, output order, timeout or pin goes for speed. Rejected: a cache of findings on disk, because it is one more thing that can be stale or forged.
2. **Measure, then change**: a change stays only when its gain is larger than the spread of the 5 runs before it, taken in turns with 5 runs after it on one machine. A test keeps a gain by counting work, such as git requests or digests, never by a clock. Rejected by that rule: one syntax tree per Python content for all rules, builtin rules beside the external tools, and fewer lookups in the presence rules.
3. **The old side answers only what is asked**: the gate compares a finding only with findings of the same rule, so a parent commit runs only the rules with a finding on the new side. An external tool that enforces one of them keeps all of its rules there, so its command and its gaps stay those of a full run. The note that a base side failed therefore names only tools whose findings are compared. A finding of an unused nocheck needs the verdict of every rule, so then every rule runs. One result differs from decision 1 on purpose: a builtin rule that has nothing to compare and fails only on the old side no longer discards the old findings of the other rules, so those no longer count as new. Rejected: leaving out files, because a finding that moved between files is not new.
4. **One fetch for many files**: the image pin rules look at every Dockerfile, compose file and workflow of the repository. They fetch them from git in one request instead of one process per file. Rejected: reading only the files of the run, because a file outside it that nests too deep to parse stops the check today and must go on doing so.
5. **The database stays verified**: a check that opens the vulnerability bundle still hashes every file under its `trivy`, `osv` and `licenses` directories and refuses any change, every time; the files are hashed on several cores. `manifest.json`, which holds their digest, is not hashed; its format and values are checked instead. Rejected: hashing only the files a tool reads, or remembering a verified bundle, because a changed bundle must always be refused.
6. **Licences need no database**: `--staged` reads only the licence index, verified against its own digest. A bundle an older release left in the cache directory serves it in place, under the same refusals; copying that bundle is left to a command that opens the databases.
7. **A process pool only where it pays**: scancode loads its licence index once per process, so it gets one worker per eight files and scans in-process below two workers.
8. **CI side by side**: `tests.yml` runs unit, integration and service tests as jobs of one matrix, the integration tests in shards. A shard keeps every n-th collected test, so a new test cannot fall between the shards. A deep test may name the tools it judges; then the deep rules that none of them enforces stay off. Tests of the whole tier name none.
9. **scancode reads a file once** (proposed by an agent on 2026-12-26 for issue 210, not confirmed yet): its report on a file is kept in `$XDG_CACHE_HOME/quality/scancode` and used again as long as everything it hangs on is the same. Decision 1 rejects a cache of findings, since it can be stale or forged; this is none, and both dangers are met one by one:
   - **Kept is only what scancode said** about the bytes. The licence of the project, its holders, waivers and the rules are applied anew in every run.
   - **The key names all it hangs on**: the bytes, the name scancode sees, its packages with their versions, its rule data, its options, and the year, since scancode takes a number for the year of a copyright line only below the current one. Within a day of New Year nothing is kept or used, as the time zone then decides the year.
   - **Only a whole answer is kept**: none with an error, none that kept one of its scanners busy for `file_timeout` divided by 2.5 or longer, which may be incomplete, and none with a match from another file. What a possibly incomplete answer does hold is reported, and the file is named as unchecked: `test_a_file_past_the_soft_limit_keeps_its_findings_and_is_named_unchecked`.
   - **A stopped scan keeps what it finished** (issue 234): scancode reads the files without an answer in parts of `part_files` per worker, and the answers of a part are kept before the next one starts. Each part loads the licence index again, which takes about 12 seconds with four workers, against about 130 for the 2000 files of a part. Only files without an answer fill a part, so a check of a few changed files stays one start. The time limit of the tool counts for each part.
   - **Nobody else fills it**: the folder is the user's own and closed to others, the environment of the user alone names it, and one inside the checked repository, or reached through it, is not used. An entry carries a digest of its name and text; one that is damaged, cut off, linked, of another shape or of another user counts as absent. The digest is no signature: a program that runs as the same user could forge an entry, as it could replace quality itself.
   - **It may be missing**: without a folder to write, or with `--no-scan-store`, as in the hosted scan, scancode reads every file.

   Rejected: leaving out the files that can hold no licence or copyright, because by scancode's own rules hardly any can be left out: of its 37542 rules 21154 are licence texts or notices, and only 75 of the 1049 files of this repository lack the words of every one of them, 73 of them empty, which takes 0.03 of 262 seconds; the state directory of the databases, because a lost answer costs one scan and belongs where cleanups may wipe it.

## Approach

```mermaid
flowchart TD
    subgraph M["📏 0 · Measure"]
        M1["⏱️ Checks of 5, 36 and 150 files, --all, test durations"] --> M2["🥇 Rank by saved time times how often people hit it"]
    end
    M2 --> A1
    subgraph A["⚡ A · Check"]
        A1["🧩 Change one place"] --> A2{"📊 Gain larger than the spread of 5 runs?"}
        A2 -- "🔴 no: take it out" --> A1
        A2 -- "🟢 yes" --> A3{"🔎 Same findings on real commits?"}
        A3 -- "🔴 no: fix" --> A1
        A3 -- "🟢 yes" --> A4["🧪 Counting test"]
    end
    A4 --> B1
    subgraph B["🌐 B · CI"]
        B1["🧵 Jobs and shards side by side"] --> B2["✂️ Deep tests start only their tools"]
        B2 --> B3{"⏳ About ten minutes?"}
        B3 -- "🔴 no" --> B2
    end
    B3 -- "🟢 yes" --> C1["🏁 Audit, draft pull request, operator decides"]
```

## Acceptance Criteria

### Check

- [x] A parent commit starts only the tools of the rules that have a finding to compare, and every tool when an unused nocheck is among them (`tests/integration/test_modes.py`, `tests/unit/speed/test_baseside.py`).
- [x] The pin rules take the same number of git requests for 2 and for 20 services, and a file outside the run that nests too deep still stops the check (`tests/unit/speed/test_pins.py`).
- [x] Opening a bundle hashes each file under `trivy`, `osv` and `licenses` once, side by side, and refuses a change of any of them (`tests/unit/speed/test_digest.py`).
- [x] A licence lookup hashes no database, and a changed licence index is refused at the old and the new place (`tests/unit/deep/test_db.py`).
- [x] scancode starts a pool only where two workers get enough files (`tests/unit/test_threads.py`, `tests/unit/deep/test_scancode.py`).
- [x] The old and the new code report the same on real commits of this repository, under `--staged`, `--base` and `--all`.

### Licence scan

- [x] A second check over the same files starts no scancode and finds the same as the first and as one without the store (`test_a_second_run_finds_the_same_and_starts_no_scanner`, `test_the_licence_scan_finds_the_same_with_and_without_its_store`).
- [x] Only a changed file is scanned again; a changed licence file is too and judges the kept answers anew (`test_only_a_changed_file_is_scanned_again`, `test_a_changed_licence_file_is_scanned_again_and_judges_the_kept_answers_anew`).
- [x] Another version, another installation, other rule data, another option and another year each scan every file again (`test_another_scanner_or_option_scans_every_file_again`, `test_a_new_year_scans_every_file_again`).
- [x] A file scancode gave up on, may have left early or matched in another file is never kept (`test_a_file_the_scanner_gave_up_on_stays_unchecked_in_every_run`, `test_an_answer_that_may_lack_or_borrow_something_is_never_kept`), nor is any file of a run quality refuses (`test_a_run_quality_refuses_leaves_no_answer`, `test_a_report_the_adapter_refuses_leaves_no_answer`).
- [x] A first scan that is stopped keeps the answers of the parts it finished, and the next one scans only the rest (`test_the_check_after_a_stopped_first_scan_reads_only_the_rest`, `test_a_scan_that_fails_halfway_keeps_the_answers_of_its_finished_parts`); in parts it finds the same as in one (`test_a_scan_in_parts_finds_the_same_as_one`).
- [x] A damaged, cut off, moved, linked or foreign entry counts as absent (`tests/unit/legal/test_answers.py`).
- [x] A repository that brings a store has no part in the check, and `--no-scan-store` leaves none behind, as in the hosted scan (`test_a_repository_cannot_bring_a_store_of_its_own`, `test_the_switch_goes_without_the_store`, `test_hosted_scan_command_reads_the_bundle_it_names`).
- [x] Runs side by side leave only whole entries, and the entries nobody used for the longest time go first at the size bound (`tests/unit/legal/test_answers.py`), to which every check that runs the licence scan cuts the store back, also one that adds no answer (`test_each_run_cuts_the_store_back_to_its_bound`, `test_a_check_that_keeps_no_new_answer_cuts_the_store_back_too`).

### CI

- [x] Every test of the integration suite is in exactly one shard (`tests/unit/speed/test_sharding.py`), and `tests.yml` starts every shard and suite (`tests/workflows/test_workflows.py`).
- [x] The tests of a pull request finish in about ten minutes.

### Docs

- [x] `docs/setup/database.md` says when a bundle of an older release is copied and how `--staged` reads its licence index.
- [x] `docs/setup/database.md` says which answers of scancode are kept, where, for how long and how to go without them.
