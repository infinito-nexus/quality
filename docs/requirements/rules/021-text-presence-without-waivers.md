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
- [ ] On the DB-HA line at `6eb601ee87`, `tests/lint/repository/test_no_inline_multiline_python.py:126` is not reported, and `tests/lint/ansible/swarm/test_db_instance_model.py:40` and `:80` still are.
- [ ] `tests/lint/ansible/swarm/test_primary_node_delegate_default.py:82` on `6eb601ee87` is reported (HA Database rewrites it).

### Waiver

- [x] `rules/test.yml` marks `test.text-presence` and `test.value-pinning` `waivable: false`.
- [x] A def-line `# nocheck: test.text-presence -- <reason>` above a presence-only test leaves its finding in place and adds a finding naming the refused comment.
- [ ] A `.qualityignore.yml` entry for either rule is refused the same way.
- [x] `git grep -nE '^\s*# nocheck: *test\.(text-presence|value-pinning)'` over quality's `tests/` and `src/` prints nothing.

### Core

- [ ] The hit lists for core `origin/main`, the IAM line HEAD and the DB-HA line HEAD, counted after the absence-scan exemption, reach Main 2.0, Stage 2.0 and HA Database, and each line confirms, before the release is cut.

### Tests

- Unit: one synthetic test module per Absence-scan and Waiver criterion, each with its negative control (the walked set swapped for one named path; the waiver removed).
- Integration: `quality check --all --rule test.text-presence --rule test.value-pinning` on a repository holding one absence lint, one waived presence test and one offenders comprehension reports exactly the waived test, its refused waiver and the comprehension; the self-check tests `test_all_on_this_repository` and `..._reports_what_it_cannot_claim` stay green on quality itself.
- E2E: n/a: the rules have no service or UI surface; the per-line hit lists are their end-to-end proof.
