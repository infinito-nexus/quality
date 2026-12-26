# 020 - Fixture Copies of Static Files

## User Story

As a maintainer of any repository that quality checks, I want a finding wherever a test-data file holds a verbatim copy of a static repository file, so that a snapshot never pins a file the code ships unchanged, and an edit to that file never needs a matching fixture edit that proves nothing.

## Decisions (operator-confirmed 2026-12-02; do not re-litigate)

1. **Forbidden pattern** (operator 2026-12-02 09:01, denying the runner buildx commit: "Tests dürfen niemals nur auf das Vorhandensein von Text testen"; relayed by Stage 2.0 at 11:17, kvb-orchestrator msg 29f6ab2c07386264): a fixture or snapshot that holds a raw copy of a static file is forbidden. A rendered template may stay in a snapshot, since rendering is logic under test.
2. **Generic rule in quality**: the lint lives in quality as `test.fixture-copy` next to `test.text-presence` and `test.value-pinning`, so every repository quality checks gets it. Rejected: a lint in core's own tests, since the pattern is not specific to core.
3. **Match** (decision df93755997787f06): a finding when a test-data file, whole or as one string value of its JSON or YAML, equals a tracked static file outside the test directories, compared after trimming whitespace at both ends, and the static file has at least 3 lines. Rejected: a static file contained inside a larger value, since a short file matches by chance; any shared block of 10 or more lines, since it has the most false positives.
4. **Test data and static files**: a test-data file is a tracked file below a `tests`, `test` or `__tests__` path segment whose kind is not source code of a language quality checks. A static file is a tracked file outside those segments whose suffix `rules/kinds.yml` does not list as a template suffix.
5. **Language-agnostic**: the builtin compares file contents and parsed JSON or YAML values, never test code, so it covers every repository regardless of its test language.
6. **No waiver** (decision 41a19aa4a4dc6db7, re-confirmed by 99ab28147fd8acae with the waiver counts): neither a `# nocheck: test.fixture-copy` line nor a `.qualityignore.yml` entry silences the rule; the gate reports such a waiver as a finding of its own. The catalogue marks the rule `waivable: false`; requirement 021 applies the same flag to `test.text-presence` and `test.value-pinning`. Rejected: a waiver the gate lists and counts, and a waiver kept for policy guards and absence-scan lints.
7. **Staged rollout** (decision 99ab28147fd8acae): the release carrying the rule ships only after its hit lists on core `origin/main`, the IAM line HEAD and the DB-HA line HEAD reached Main 2.0, Stage 2.0 and HA Database and each line confirmed; then the rule id and release go to Stage 2.0 and HA Database. Rejected: releasing once green and letting each line fix its red on consumption.
8. **The rollout is over** (operator, decision 5a6afc1065288890, 2026-12-25): the two boxes that asked other lines to confirm their hit lists before the release and to hear of it afterwards are dropped, since the rule has been in use for several releases. Rejected: asking again with new hit lists.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 020"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔍 A · Detection"]
        A1["🧩 Catalogue entry test.fixture-copy, waivable: false"] --> A2["🧪 Builtin: fixture value equals a static file"]
        A2 --> A3["🚫 Waiver of a non-waivable rule is a finding"]
        A3 --> A4{"🧪 Unit, integration and self-check green?"}
        A4 -- "🔴 no: fix" --> A2
    end
    A4 -- "🟢 yes" --> B1
    subgraph B["📡 B · Hit lists"]
        B1["🗂️ Run on core main, IAM and DB-HA lines"] --> B2["📨 Hit lists to Main 2.0, Stage 2.0, HA Database"]
        B2 --> B3{"✅ Every line confirmed?"}
        B3 -- "⏳ not yet" --> B2
        B3 -- "👍 yes" --> BF{"💬 Operator feedback?"}
        BF -- "✏️ false positive" --> A2
    end
    BF -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, rule id to Stage 2.0 and HA Database"]
```

## Acceptance Criteria

### Rule

- [x] `rules/test.yml` holds `test.fixture-copy` with `waivable: false` and a builtin enforcer; `quality check --all --rule test.fixture-copy` runs it.
- [x] A JSON file under `tests/` whose string value equals a tracked static file outside `tests/` of at least 3 lines is reported at the line of that value, naming the copied file.
- [x] The same holds for a YAML value and for a raw test-data file equal to the static file.
- [x] A copy that differs only in leading or trailing whitespace, such as a missing final newline, is reported.
- [x] A value equal to a file whose suffix `rules/kinds.yml` lists as a template suffix (such as `.j2`) is not reported.
- [x] A value equal to a static file of 2 lines is not reported.
- [x] A value holding a static file plus further text is not reported.
- [x] A test-data file equal to another file below `tests/` is not reported.

### Waiver

- [x] The rule loader in `src/quality/ruledata.py` reads `waivable` as a boolean and refuses any other value; an entry without it stays waivable, so no other rule changes behaviour.
- [x] A `.qualityignore.yml` entry for `test.fixture-copy` leaves the finding in place and adds a finding naming the refused entry.
- [x] A `# nocheck: test.fixture-copy` comment in a YAML test-data file leaves the finding in place and adds a finding naming the refused comment.

### Core

- [x] On the IAM line at `f0fc812f6a`, the rule reports the `entrypoint` key of `tests/unit/python/roles/svc-runner/fixtures/github.json` as a copy of `roles/svc-runner/files/shell/entrypoint.sh`, and no other key of that file.

### Tests

- Unit: one synthetic repository per Rule and Waiver criterion, each with its negative control (the same fixture holding a rendered template or a changed byte).
- Integration: `quality check --all --rule test.fixture-copy` on a repository holding one copied static file and one rendered-template snapshot reports exactly the copy; the self-check tests `test_all_on_this_repository` and `..._reports_what_it_cannot_claim` stay green on quality itself.
- E2E: n/a: the rule has no service or UI surface; the IAM line hit list is its end-to-end proof.
