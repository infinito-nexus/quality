# 019 - Value-pinning Tests

## User Story

As a maintainer of any repository that quality checks, I want a finding wherever a test only restates configuration it reads (a table of the values a role declares, a hardcoded list of the roles that opt in), so that the test suite proves logic and invariants instead of duplicating the configuration, and a configuration change never needs a matching test change that proves nothing.

## Decisions (operator-confirmed 2026-12-01; do not re-litigate)

1. **Forbidden pattern** (operator order 2026-12-01 11:27, relayed by Main 2.0 after card 7ab7065e was denied: "solche tests sind illegal ... haben keinerlei sinn aus logischer perspektive"): a test that reads the repository's real configuration and asserts that it equals values written into the test is forbidden. Reference: core's `tests/unit/python/roles/test-e2e-playwright/lookup_plugins/test_playwright_parallel.py` at `6c893c9d`, whose `test_wordpress_opts_in_its_first_row_only` repeats `roles/web-app-wordpress/meta/tests.yml` and whose `test_every_other_role_keeps_the_serial_runner` asserts `sorted(declared_caps()) == ["web-app-wordpress"]`.
2. **Generic rule in quality**: the lint lives in quality as `test.value-pinning` next to `test.text-presence`, so every repository quality checks gets it. Rejected: a lint in core's own tests, since the pattern is not specific to core.
3. **Allowed tests**: a test whose input is synthetic (a temporary directory, placeholder names such as `web-app-a`, values built in the test) and a structural invariant that compares two computed values (every cap list valid and as long as the variant list) stay allowed.
4. **Detection**: an assertion is a finding when one side is data read from a real repository path (not a temporary one, not a file the test wrote) and the other side is a literal, a constant or a collection of constants. The builtin reuses the taint analysis of `test.text-presence` (`src/quality/adapters/pychecks.py`), which already tells a real path from a temporary one. Rejected: matching literals against repository entity names alone, since a test of the code under test with a real role name as plain input would be flagged; ast-grep patterns, since they cannot see where an asserted value comes from.
5. **Languages**: Python first, the language of core's and quality's tests; another language follows once a repository quality checks has such tests in it. Rust followed on 2026-12-22: `the_role_pins_the_images_of_the_pulled_release` in `src/main.rs` of `infinito-nexus/security` compares the lines of a role's YAML file with text written into the test. An ast-grep document in `rules/ast-grep/native/rust.yml` reports a `#[test]` where one side of an `assert_eq!` is a literal and the other comes from `include_str!`, `include_bytes!`, `fs::read`, `fs::read_to_string` or `fs::read_dir` on a repository path. It follows the data through up to three `let` bindings and through a constant of the same file, not through a helper function. ast-grep fits here although decision 4 rejects it for Python: a Rust test names its file inside the macro or the call, so the origin of a value is a matter of names within one function.
6. **Waivers**: `# nocheck: test.value-pinning -- <reason>` on the line above the test, as for every rule (requirement 007).
7. **Rollout**: before core consumes the release carrying the rule, its hit list on the IAM line HEAD goes to Stage 2.0 and its hit list on core's `main` to Main 2.0, so no line turns red unannounced.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 019"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔍 A · Detection"]
        A1["🧩 Catalogue entry test.value-pinning"] --> A2["🧪 Builtin: real-path read against a literal"]
        A2 --> A3{"🧪 Unit and integration tests green?"}
        A3 -- "🔴 no: fix" --> A2
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["📡 B · Hit lists"]
        B1["🗂️ Run on core main and the IAM line"] --> B2["📨 Hit lists to Main 2.0 and Stage 2.0"]
        B2 --> BF{"💬 Operator feedback?"}
        BF -- "✏️ false positive" --> A2
    end
    BF -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, hand-over"]
```

## Acceptance Criteria

### Rule

- [x] `rules/test.yml` holds `test.value-pinning` with a Python builtin enforcer; `quality check --all --rule test.value-pinning` runs it.
- [x] A test asserting that data read from a real repository file equals a literal (scalar or collection of constants) is reported on its def line.
- [x] The same test reading a temporary directory, or a file the test wrote, is not reported.
- [x] An assertion comparing two computed values, such as two lengths, is not reported.
- [x] A test calling the code under test with literal inputs and no read of a real repository path is not reported.
- [x] A test comparing the exit status that `main()` of the code under test returns is not reported, also when `main()` got a repository path. Only a number is an exit status: a list or a text that `main()` returns, or an entry or the length of it, is reported.
- [ ] `# nocheck: test.value-pinning -- <reason>` above the test waives the finding. Open: requirement 021 decision 1 took the waiver away, so the nocheck is refused and the finding stays.

### Rust

- [x] A `#[test]` that compares data of an included or read repository file with a literal, on either side, or with a constant or local name holding one, is reported on its name's line.
- [x] The same test on a string written into it, a temporary file, an absolute path, a file beside the source or one in a `tests` or `fixtures` folder is not reported.
- [x] Not reported either: two computed values, an empty literal, a literal every entry of the file is held to in a loop, a value that code under test made of the data and a file it wrote. A function whose name starts with `parse` or `load` keeps the data, as a parser does in Python.
- [x] On `infinito-nexus/security` at `74ce6756` the rule reports `the_role_pins_the_images_of_the_pulled_release` alone. The other `#[test]` functions that read a repository file there state invariants or check code. `kevinveenbirkenbach/skills` at `9db7fd60` holds no Rust.

### Core

- [x] On core `6c893c9d` (the parent of #3237, which deleted the two tests on `main`), `test_playwright_parallel.py` reports `test_wordpress_opts_in_its_first_row_only` and `test_every_other_role_keeps_the_serial_runner`, and none of the `TestRowCap` tests or the tests on the temporary playbook directory.
- [x] On core `main` after #3237, the same file reports `test_a_multi_app_round_beyond_a_primary_variants_runs_serially`, which still asserts a literal against the real Nextcloud caps.
- [x] The hit lists for core `origin/main` and the IAM line HEAD reach Main 2.0 and Stage 2.0 before core consumes the release.

### Tests

- Unit: one synthetic test module per Rule criterion, each with its negative control (the same test on a temporary directory).
- Integration: `quality check --all --rule test.value-pinning` on a repository holding one value-pinning test and one invariant test reports exactly the first. For Rust, `tests/integration/rules/presence/rust_pins` holds one program whose tests all pin a value and one whose tests of the same names do not.
- E2E: n/a: the rule has no service or UI surface; the core hit list is its end-to-end proof.
