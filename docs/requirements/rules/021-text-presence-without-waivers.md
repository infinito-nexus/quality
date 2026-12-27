# 021 - Text-presence Without Waivers

## User Story

As a maintainer of any repository that quality checks, I want `test.text-presence` and `test.value-pinning` to accept no waiver and to leave repository-wide absence lints alone, so that a presence-only or value-pinning test can only be deleted or rewritten, and a real lint never needs a waiver in the first place.

## Decisions (operator-confirmed 2026-12-02; do not re-litigate)

1. **No waiver** (decision 41a19aa4a4dc6db7, re-confirmed by 99ab28147fd8acae with the counts: 298 `# nocheck: test.text-presence` lines on the IAM line at `f0fc812f6a`, 19 `# nocheck: test.value-pinning` lines in quality, 0 on core `main`): `test.text-presence` and `test.value-pinning` get the catalogue flag `waivable: false` that requirement 020 introduces; a nocheck or `.qualityignore.yml` entry naming either rule is refused and reported. Rejected: a waiver the gate lists and counts; a waiver kept for policy guards and absence-scan lints; the quiet waiver of today, which Stage 2.0 relayed as allowed and the operator overruled.
2. **Absence scans are lints, not presence tests** (HA Database, after the operator denied card 5f1bc8a059aa1d61 at 10:56): an assertion that no file of an enumerated repository file set (a walk, a glob or `git ls-files`, not a named path) holds a pattern is not reported. Reference: core `tests/lint/repository/test_no_inline_multiline_python.py:126` on the DB-HA line at `6eb601ee87`, reported today. A positive check over the same set ("every file holds X") stays a finding. Rejected: exempting every test under a `tests/lint` folder, since a folder name says nothing about the assertion.
3. **Offenders comprehension stays a finding**: the shape `offenders = [p for p in files if X not in read_text(p)]` followed by `assertEqual(offenders, [])` collects the files that lack `X`, so it asserts that every file holds `X`: the positive check decision 2 keeps as a finding. It is already reported on quality `main` at `56b951a` (core `tests/lint/ansible/swarm/test_db_instance_model.py:40` on `6eb601ee87`); this requirement pins it with a regression test only. HA Database's miss came from an older release.
4. **Quality's own waivers**: each of the 19 `test.value-pinning` nochecks in quality (security and licence policy guards in `tests/workflows`, `tests/integration`, `tests/service`, `tests/skills`) is rewritten into a check of logic or a catalogue rule, or deleted; none stays.
5. **Order**: 021 builds on 020's `waivable` flag and lands after it. The absence-scan exemption and the flag land in one release, so no absence lint turns red without a way out.
6. **Staged rollout** (decision 99ab28147fd8acae): the release ships only after the hit lists, counted after the absence-scan exemption, on core `origin/main`, the IAM line HEAD and the DB-HA line HEAD reached Main 2.0, Stage 2.0 and HA Database and each line confirmed. HA Database removes core's presence tests itself.
7. **Root-cause exemption** (operator decision 5644cda26113d740, 2026-12-03): an absence scan is exempt only by the root fix, under which exactly two kinds of bookkeeping carry no text: an `is None` test of a sentinel set to `None`, on an `if` without `else`, whose body only refills that sentinel, beside text labels and fresh helpers its nested `if` tests read, and below which the sentinel is read only against `None` or as the value `(end if end is not None else index) + 1` picks, and its labels only in a message f-string passed to a call (`if end is None and X: end, shape = close, "..."`); and an integer `+=` or `-=` step of a `while` cursor, a name the loop's test reads, its body indexes with and nothing after the loop reads, standing in the body of an `if` that ends in `continue` (`if 'python' not in line: index += 1; continue`). Any other use of a sentinel or counter keeps its text. Core's `:126` was reported because `end = None`, retested by `end is None`, and the `while` cursor `index += 1` carried presence tags into its finding condition. A lint whose finding pairs a pattern with an exception text stays a finding, since it cannot be told apart from a positive check. Rejected: a listed-file or line-piece heuristic, in which two review rounds found false negatives.
8. **The rollout is over** (operator, decision 5a6afc1065288890, 2026-12-25): the box on the hit lists of decision 6 and the two on an old state of the DB-HA line are dropped, since the rule has been in use for several releases. Rejected: asking again with new hit lists.

### Proposed by an agent on 2026-12-24, not decided by anyone yet

9. **Absence of a named file in the web languages and shell**: `test.text-presence` also reports a JavaScript, TypeScript, TSX or shell test whose only check is that a file it names lacks a text, as Python does since decision 2. The exceptions are the ones Python has: a scan over an enumerated file set, a file the test wrote or a temporary one, text the test planted, text of one file looked for in another, and a test that parses, renders or runs what it reads. Four go further than in Python: a file the repository does not hold, such as the bundle a build writes or `/etc/ssh/sshd_config`, since such a test checks what something made; a path or function of another module; a test file that runs, writes or builds something before its tests, at file level or in a hook, where a call the patterns do not know counts as such, unless it only loads a module or asks for files, and so does an import that names nothing, or a build or a snapshot in any of its tests, since only what something made is compared with a snapshot; and a shell test in a folder below the one of the repository or of the test. Rejected: Go, Rust, Java, PHP and Ruby in the same step, since no repository checked today has such a test in them.
10. **Narrow where nothing can be traced**: the web languages and shell have no taint analysis as Python has. ast-grep patterns mark the tests whose every call and check they know, a second run over those files collects facts (what each name is bound to, what is read, searched and searched for), and the adapter resolves each name once. They report a test only where each text it searches is that of a file the repository holds, seen from the folder of the test or one above it, and each path and word is spelled out in the test file; of a list of paths one held file is enough. An import, a computed path, a list filled at run time, a file the repository does not hold, an unknown call and a file that runs, writes or builds something before its tests leave it clean. So does a file with a line of some 10,000 characters or with brackets nested more than 1,000 deep. The rule rather misses a test than reports a good one.
11. **Only the missing text is new**: the facts report a test only where at least one of its checks wants a text missing. A test that only wants texts there is left to the older patterns, which stay as they are and also decide a test with an unknown call; so a scan whose every file must hold a text stays a finding, as decision 2 keeps it. Only checks whose direction they did not see are now left to the facts, since the exceptions of decision 9 hold for them: `!text.includes('x')`, `text.includes('x') === false` and `equal(text.includes('x'), false)` on a constant, `! cat FILE | grep x`, `grep --files-without-match` and `grep --invert-match`. Rejected: judging texts that must be there with the facts too; on 60 public repositories 11 of the 13 findings this added were tests of pages a build writes over their source. Rejected: patterns that look names up themselves; they reported a scan whose path went through a local name.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 021"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔍 A · Rule"]
        A1["🧩 Absence scan over an enumerated file set exempt"] --> A2["🚫 waivable: false on text-presence and value-pinning"]
        A2 --> A3["🧹 Quality's 19 guards rewritten or deleted"]
        A3 --> A4{"🧪 Unit, integration and self-check green?"}
        A4 -- "🔴 no: fix" --> A1
    end
    A4 -- "🟢 yes" --> B1
    subgraph B["📡 B · Hit lists"]
        B1["🗂️ Count hits on core main, IAM and DB-HA lines"] --> B2["📨 Lists to Main 2.0, Stage 2.0, HA Database"]
        B2 --> B3{"✅ Every line confirmed?"}
        B3 -- "⏳ not yet" --> B2
        B3 -- "👍 yes" --> BF{"💬 Operator feedback?"}
        BF -- "✏️ false positive" --> A1
    end
    BF -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, hand-over"]
```

## Acceptance Criteria

### Absence scans

- [x] A test that walks the repository, collects the lines matching a pattern into a list and fails when the list is not empty is not reported, also where a `None` sentinel or an integer cursor tracks the scan; one whose finding pairs the pattern with an exception text is reported.
- [x] The same test asserting that every walked file holds the pattern is reported.
- [x] A test asserting that one named file lacks a text is reported, as today.
- [x] The same holds in JavaScript, TypeScript and TSX: `test_a_web_test_is_flagged_only_where_a_named_file_lacks_a_text`.
- [x] The same holds in shell: `test_a_shell_test_is_flagged_only_where_a_named_file_lacks_a_text`.
- [x] What stands around a test counts too, in both: `test_what_surrounds_a_test_decides_whether_it_reads_a_named_file`.
- [x] A check the older patterns report stays reported, also beside an unknown call, except the forms decision 11 leaves to the facts: `test_what_the_rule_reported_before_stays_a_finding`.
- [x] Of the findings these languages add on four repositories of the project, at most one in twenty is a false alarm, each read by hand: 3 on 2026-12-24, no false alarm, none of the earlier findings gone.
- [x] A small file that folds, chains or nests its names and calls is judged: `test_folded_chained_and_nested_code_is_judged`, and what ast-grep prints for it grows with the file: `test_the_facts_grow_with_the_file_not_with_its_square`.
- [x] A check inside thousands of brackets and negations is judged: `test_a_check_inside_thousands_of_brackets_and_negations_is_judged`.

### Waiver

- [x] `rules/test.yml` marks `test.text-presence` and `test.value-pinning` `waivable: false`.
- [x] A def-line `# nocheck: test.text-presence -- <reason>` above a presence-only test leaves its finding in place and adds a finding naming the refused comment.
- [x] A `.qualityignore.yml` entry for either rule is refused the same way.
- [x] `git grep -nE '^\s*# nocheck: *test\.(text-presence|value-pinning)'` over quality's `tests/` and `src/` prints nothing.

### Tests

- Unit: one synthetic test module per Absence-scan and Waiver criterion, each with its negative control (the walked set swapped for one named path; the waiver removed).
- Integration: `quality check --all --rule test.text-presence --rule test.value-pinning` on a repository holding one absence lint, one waived presence test and one offenders comprehension reports exactly the waived test, its refused waiver and the comprehension; the self-check tests `test_all_on_this_repository` and `..._reports_what_it_cannot_claim` stay green on quality itself.
- E2E: n/a: the rules have no service or UI surface; the per-line hit lists are their end-to-end proof.
