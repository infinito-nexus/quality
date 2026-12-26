# 024 - Presence Assertion per Line

## User Story

As a maintainer of any repository that quality checks, I want every single assertion that only finds text in a repository file reported on its own line, so that a behaviour test can no longer carry source-presence lines that break on a refactor without any change in behaviour.

## Decisions (operator-confirmed 2026-12-12; do not re-litigate)

1. **New rule `test.presence-assertion`** (Skills test-value gap 3, pick f6e6ee18): severity low, `waivable: false` like 021, line-level: one finding per assertion, anchored on the assertion's line. Rejected: widening `test.text-presence` to judge each assertion (parked draft of 2026-12-03, decision a38828c5), because that rule reports a whole test on its def line, so the finding would not name the line to delete, and its hit counts in core would change under a running release.
2. **Presence assertion**: `assertIn`, `assertRegex`, `assertTrue(x in y)`, `assert x in y`, `re.search(...)`/`re.match(...)` used as a condition, and an equality with a value a regex extracted, whose haystack is text read from a named repository path (`read_text`, `open`, `Path.read_text`, also through an attribute set in `setUp`/`setUpClass`) or a string leaf of a repository YAML/JSON/TOML file. An f-string needle counts like a literal one.
3. **Not a presence haystack**: text under a temporary directory, a file the test wrote itself, and the output of a run (subprocess stdout or stderr, a rendered template, the return value of a called function of the code under test).
4. **Precondition guard stays clean**: an `assertIn(x, source)` immediately followed by `source.replace(x, ...)` whose result is used, assigned or passed on (the mutation-control idiom), is not reported; a discarded `replace` result changes nothing, so that guard stays a finding.
5. **Absence stays clean**: `assertNotIn`, `assertNotRegex` and other purely negative checks are not reported by `test.presence-assertion`, also when the haystack is one named file. This is broader than 021, which exempts only absence scans over an enumerated file set (021 decisions 2 and 7). Reporting a test that asserts one named file lacks a text is 021's open criterion for `test.text-presence`, which today reports only tests with at least one positive check; that coverage arrives with 021, not with this rule, and 021 stays unchanged.
6. **Coexistence**: `test.text-presence` keeps reporting presence-only tests on their def line; a line inside such a test is not reported twice, so `test.presence-assertion` reports only tests the older rule does not.
7. **Out of scope**: an `assertEqual` of a loaded config field against a literal inside a mixed test (parked draft decision 5) belongs to `test.value-pinning` and gets its own requirement if wanted.
8. **Order and hit lists**: lands after 021; before the release the hit lists for core `origin/main`, the IAM line HEAD and the skills main (19 REWRITE rows in Skills' `classification.tsv`) go to Main 2.0, Stage 2.0 and Skills.
9. **The rollout is over** (operator, decision 5a6afc1065288890, 2026-12-25): the box on the hit lists of decision 8 is dropped, since the rule has been in use for several releases. Rejected: asking again with new hit lists.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 024"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔍 A · Rule"]
        A1["🧩 Find each presence assertion"] --> A2["🛡️ Drop guards, absence, run output, temp files"]
        A2 --> A3["🔗 Skip tests text-presence already reports"]
        A3 --> A4{"🧪 Unit, integration and self-check green?"}
        A4 -- "🔴 no: fix" --> A1
    end
    A4 -- "🟢 yes" --> B1
    subgraph B["📡 B · Hit lists"]
        B1["🗂️ Count hits on core main, IAM line, skills main"] --> B2["📨 Lists to Main 2.0, Stage 2.0, Skills"]
        B2 --> BF{"💬 Operator feedback?"}
        BF -- "✏️ false positive" --> A1
    end
    BF -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, hand-over"]
```

## Acceptance Criteria

### Rule

- [x] `rules/test.yml` holds `test.presence-assertion` with severity low and `waivable: false`; a `# nocheck: test.presence-assertion` comment and a `.qualityignore.yml` entry are refused as in 021.
- [x] A test that asserts behaviour and then `assertIn('if (entry.held)', (HUB / "page-tree.js").read_text())` gets one finding on the `assertIn` line, none on the behaviour line.
- [x] A test that runs a subprocess and asserts `assertIn(f'release {dir}\n', Path('Dockerfile').read_text())` is reported on that line.
- [x] `assert RE.search(Path('Dockerfile').read_text()).group(1) == value` is reported.
- [x] A haystack read in `setUp` into `self.text` and asserted in the test is reported on the assertion line.
- [x] `assertIn(x, source)` directly followed by `source.replace(x, ...)` whose result is used (assigned or passed on) is not reported.
- [x] `assertIn(x, source)` followed by a `source.replace(x, ...)` whose result is discarded is reported, since `source` does not change.
- [x] A test file in a language other than Python, such as a JavaScript `assert.match` on a repository file, is not checked: decision 2 lists Python forms only, and another language needs its own requirement.
- [x] `assertIn('ok', result.stdout)`, an assertion on a rendered template and one on a file under `tmp_path` are not reported.
- [x] `assertNotIn('python -c', text)` on read file text is not reported.
- [x] A presence-only test reported by `test.text-presence` gets no `test.presence-assertion` finding.

### Tests

- Unit: one synthetic test module per criterion of Rule, each with its negative control (the haystack swapped for run output, the guard's `replace` removed).
- Integration: `quality check --all --rule test.presence-assertion` on a repository holding one mixed test, one guard, one run-output test and one absence lint reports exactly the mixed test's presence line; the self-check stays green on quality itself.
- E2E: n/a: the rule has no service or UI surface; the per-line hit lists are its end-to-end proof.
