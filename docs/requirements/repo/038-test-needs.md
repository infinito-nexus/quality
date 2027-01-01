# 038 - Test Needs

## User Story

As a developer and as an agent on a machine of my own, I want a test that needs a tool this machine lacks to be skipped with that tool as the reason, and the same test to fail in CI, so that a local run is green or really broken and CI never skips a test in silence.

## Decisions (from the task, 2026-12-24)

1. **One helper checks that a need works**: "One small helper says what a test needs and checks that it works, not only that it is on PATH: nix must reach its daemon and may write its lock, gpg must be able to make a key in a temporary home. The answer is worked out once per run."
2. **A missing need is a skip that names it**: "A test whose need is missing is skipped with the reason `needs <what>: <why it does not work here>`. Replace the scattered skipif marks with the helper."
3. **One option makes it a failure in CI**: "One pytest option, set by the workflow tests.yml, turns such a skip into a failure. So CI is red when a tool gets lost."
4. **What CI cannot run on purpose stays skipped**: "Tests that CI cannot run on purpose (live stack, egress, benchmark) name that and stay skipped".
5. **CI runs the distribution tests**: "Let CI run it, or the part of it that fits, and say what it costs in minutes."
6. **Nothing is faked and nothing is lost**: out of scope are "Making a test run without its tool by faking the tool. Deleting tests. A new test framework or plugin."

## Decisions of the agent (not confirmed)

7. **Every need is checked by its use**: nix has to write a file into its store, which takes the daemon or the lock of the store, gpg and ssh-keygen have to make a key in a temporary folder, docker has to reach its daemon, any other tool has to print its version in the environment `quality` gives its tools, so that none of them asks its server or stores a token of the caller. The helper loads without `quality`, since every suite loads it and the virtual environment of the service lacks a package `quality` needs. Only a probe that needs a folder takes the marked and locked one of `quality`, which needs no package: what a killed run left goes with the next probe, and the folder of a running one stays. The homes of gpg are the exception: they lie right below the temporary folder, since the path of the socket of the agent may hold 107 characters, and what a killed run left of them stays. Rejected: `shutil.which` alone, since a nix without its daemon and a gpg without an agent are on `PATH` too, and their tests turn red although nothing is wrong.
8. **One helper, two ways in**: `tests/unit/needs.py` holds every check. `@pytest.mark.needs("nix")` names what is known before the test runs, `demand("nix")` what a fixture or a helper finds out while it runs. Rejected: a mark per tool, since that is more parts for the same answer.
9. **The first test that asks pays for the answer**: every other test and every xdist worker of the run reads it, and a run that asks for nothing pays nothing. Rejected: checking every need at the start, since semgrep and scancode take two seconds to say their version.
10. **The tools of the bundle are found out by the run that misses them**: when `quality` ends with exit 2 and names a tool, the test helper asks for that tool, and only a tool that really does not work skips the test. So 1500 integration tests need no mark that somebody would have to keep true. Rejected: one mark for the whole folder, since a machine without one tool would skip every integration test.
11. **A skip may hide no fault of the repository**: a need judges the machine only. A `flake.nix` that does not evaluate, a tool that is there and answers wrongly and a download that arrives broken stay failures.
12. **The option is `--missing-need skip|fail`, and `skip` is the default**: the make targets pass it on as `TEST_NEEDS`. `update.yml` sets it to `fail` as `tests.yml` does, since the weekly update tests new pins, and a tool they break must stop it. `make test-bench`, `test-distribution`, `test-e2e`, `test-egress`, `test-live` and `test-rendered` take `fail` by default, since whoever names their parameters or lets them build the flake wants them to run. Rejected: the variable `CI` of the runner, since a local run could not be judged as CI does, and `PYTEST_ADDOPTS`, since it reaches the pytest that a test starts itself.
13. **`OUTSIDE_CI` of the helper is the list of what CI goes without**, each with one sentence why: the live stack, the egress runtimes, the core checkout, a quiet machine, MEDUSA and the like. The reason of the skip repeats that sentence.
14. **No other way to skip**: a test of the suite reports pytest's and unittest's own ways to skip, `skip`, `skipif`, `importorskip`, `skipTest`, `SkipTest` and their like, anywhere below `tests/` outside the helper, so no new skip gets past the option.
15. **git, bash and coreutils are no need**: nearly every test builds a repository with them, so a machine without them has nothing left to test.
16. **CI runs the whole of `make test-distribution`**, as a job of its own beside the other suites on every pull request, so the run takes no longer than its slowest job. Rejected: only its nix evaluations, since the size, the user and the notices of the image would stay unchecked until a release.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 038"] --> P2["🔢 Test ids and results before the change"]
    end
    P2 --> A1
    subgraph A["🧰 A · Helper"]
        A1["🔍 tests/unit/needs.py checks each need by its use"] --> A2["🏷️ mark needs, demand() and --missing-need"]
        A2 --> A3{"🧪 Own tests green?"}
        A3 -- "🔴 no: fix" --> A1
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["🧹 B · Tests"]
        B1["♻️ Every scattered skip goes through the helper"] --> B2["🚫 A test reports any other skip"]
        B2 --> B3{"🧪 Run without the tools: no failure, same ids?"}
        B3 -- "🔴 no: fix" --> B1
    end
    B3 -- "🟢 yes" --> C1
    subgraph C["🚦 C · CI"]
        C1["⚙️ tests.yml sets TEST_NEEDS=fail"] --> C2["📦 tests.yml runs make test-distribution"]
        C2 --> C3{"🧪 Suites green with the option?"}
        C3 -- "🔴 no: fix" --> A1
    end
    C3 -- "🟢 yes" --> E1["🏁 Review of the pull request"]
```

## Acceptance Criteria

### Helper

- [x] A need whose program is on `PATH` but does not work counts as missing, and the reason quotes what the program said: nix without its daemon, gpg that cannot make a key, a tool that ends with an error. For docker it names no address, since that of the daemon may be private.
  Evidence: `test_a_need_is_met_only_by_a_program_that_does_its_work`, `test_nix_has_to_write_into_its_store_and_gpg_into_a_home_of_its_own` and `test_docker_without_its_daemon_is_named_without_the_address_of_the_daemon` in `tests/unit/test_needs.py`.
- [x] A test that keeps git from running a hook its config names needs a git that runs one. Git 2.43 of Ubuntu 24.04 runs none, 2.56 does, and the skip says so.
  Evidence: `test_a_git_that_runs_no_hook_of_its_config_is_named` in `tests/unit/test_needs.py`.
- [x] Each need is worked out once per run, also when several xdist workers ask for it.
  Evidence: `test_a_missing_need_is_worked_out_once_and_skips_every_test_that_has_it` in `tests/unit/test_needs.py`, in one process and with two workers.
- [x] A need the helper does not know stops the test with its name; it never counts as met or as missing.
  Evidence: `test_a_need_nobody_checks_stops_the_test_with_its_name` in `tests/unit/test_needs.py`.

### Local run

- [x] Without nix, gpg and node on `PATH`, `make test-unit` and `make test-integration` report no failure, and each skip that comes from a missing need reads `needs <what>: <why it does not work here>`.
  Evidence: both parts on a `PATH` without nix, gpg, node, docker and ansible-playbook: 17040 passed, 96 skipped, 0 failed, each skip with a reason of this form.
- [x] Without the tools of the bundle, the same run reports no failure either, and each skip names the tool.
  Evidence: both parts on a `PATH` with none of these tools: 15724 passed, 1412 skipped, 0 failed, each skip with the tool in its reason.
- [x] `quality` ending with exit 2 over a tool that works here stays a failure.
  Evidence: `test_a_stopped_run_is_skipped_only_for_a_tool_this_machine_lacks` and `test_a_tool_quality_has_to_do_without_is_not_blamed` in `tests/unit/test_needs.py`.
- [x] `python3 -m pytest` in the flake's dev shell collects every folder below `tests/` but `tests/service`, which has its own virtual environment, without an error.
  Evidence: `python3 -m pytest --collect-only tests --ignore=tests/service` ends without an error; before the change the three files of `tests/egress` stopped it.

### CI

- [x] With `--missing-need fail` each of these skips is a failure with the same text.
  Evidence: of the 96 skips above 95 fail with the same text, the one over MEDUSA stays skipped.
- [x] What CI does without on purpose stays skipped with `--missing-need fail`, and the skip gives the reason.
  Evidence: `test_the_option_turns_a_missing_need_into_a_failure_but_not_what_ci_goes_without` in `tests/unit/test_needs.py`; `tests/egress`, `tests/e2e/test_live.py` and `tests/e2e/test_host_vs_image.py` under the option: skipped, each with its sentence.
- [x] `tests.yml` runs every suite with `TEST_NEEDS=fail`, `make test-distribution` among them, and `update.yml` runs its suites with it too.
  Evidence: `test_pull_requests_and_main_run_the_suite` in `tests/workflows/test_workflows.py`, `test_a_tool_that_an_update_breaks_stops_it` in `tests/workflows/test_update.py`.

### Tests kept

- [x] No test is lost: every test id collected before the change is collected after it.
  Evidence: the lists of `--collect-only` before and after: 17210 ids before, all of them after it, 56 new; `tests/service` 339 before and after.
- [x] A skip below `tests/` that does not go through the helper fails `make test-unit`.
  Evidence: `test_no_test_skips_past_the_helper` and `test_every_way_to_skip_past_the_helper_is_seen` in `tests/unit/test_needs.py`.

### Tests

- Unit: every criterion of the helper on fake programs, the option on a small suite of its own, the guard against other skips.
- Integration: `make test-integration` without the tools and with them.
- E2E: `make test-distribution` with a working nix.
