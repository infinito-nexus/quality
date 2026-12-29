# 042 - One Time Limit for Every Check Run

## User Story

As a maintainer who checks a branch on a laptop, in CI or on the website, I want every check to end within a known time and to say what it was working on when it had to stop, so that no file can hold a machine and I know where to look.

## Decisions (operator, decision 5a6afc1065288890, 2026-12-25; do not re-litigate)

1. **Ten minutes**: a check run stops itself after 10 minutes, the limit the website already has. A repository can set more. Rejected: 30 minutes for everybody, since that is a long wait before anybody hears of a problem; no limit of its own, since a laptop then has none.
2. **The check ends red**: it names the file and the rule it was working on. Rejected: leaving the file out and going on, since a file could then switch a rule off by being slow.
3. **Only what an ordinary file can make slow is made faster afterwards**. Rejected: all slow rules before anything else is built, since the limit bounds the rest.

## Decisions of the agent (2026-12-25, not confirmed)

4. **The clock starts when the databases are there**: a first run may have to load them, and that has a limit of its own in `rules/tools.yml` (`update_timeout`). From then on everything counts: reading the files, the built-in rules and the external tools. `quality db update` and `quality image` are no check runs and keep their own limits. Rejected: a limit per rule or per file, since many slow steps in a row would still have no end.
5. **A tool gets the smaller of its own timeout and the time that is left**: under the default of 600 seconds scancode, which may take 1800, can only use what is left, so a repository that needs more for it sets more. The timeouts in `rules/tools.yml` stay as they are. The requests of `--online` have a bound per rule already; they end 30 seconds before the limit at the latest, and what they leave out is `not_covered` with the count, as at that bound, so slow hosts do not cost the findings of the check. Rejected: ending the run red there, since a slow host is no fault of the repository.
6. **A second process keeps the time**: the check runs in a child process that writes to memory it shares with its parent when a step begins and ends: which built-in rule at which file, and which tool with the number of its process group, since every tool and every git call runs in a session of its own. At the limit the parent ends all groups that are still open and then the child. When the parent itself is killed, the kernel sends the child a signal and it ends too. On macOS, which does not list the children of a process, a program started in the very moment of the stop can outlive it. Rejected: a signal handler in the same process, since Python runs it only between two steps of its own, and a single step can be the slow one.
7. **The message names all that was still open**: for a built-in rule the rule and the file, or the rule alone where it compares many files; for a tool the tool and how many files it was given, since a tool reads many files for many rules in one run and does not say where it stands. The rules on bots, which look at one repository together, are named as `repo.bots.*`. Several tools can be open at once. Between two steps, such as while waivers are compared, the message says that no rule and no tool was open.
8. **Exit 2**, as for every check that did not finish (requirement 001, decision 25). No finding is printed, and a SARIF file of an earlier run stays as it was, as after every exit 2 today. With `--json` the run prints one document, `{"stopped": {"seconds": 600, "open": [{"rule": "...", "file": "..."}]}}`, so that a program can read it.
9. **A repository sets its value as `check_seconds` in `.quality/limits.yml`**, a whole number from 600 to 3000. The job of `quality.yml` has 3600 seconds for everything, so a single check at 3000 still ends before GitHub ends the job. It runs two checks one after the other, `--all` and `--base`, and each has its own clock: a repository where both together need more than about 3000 seconds can be ended by GitHub first, without the message. Phase B measures whether one does. The file is read like the other files below `.quality` (requirement 036). `--base` takes the value from the base side and `--all --waivers-from REF` from REF, as they take the waivers of hard rules, so a pull request cannot raise its own limit; the file of the branch is read as well, and a faulty one stops the check before it reaches main. A faulty file on the base side counts as absent, so that a branch can repair it. The name is not `run_seconds`, since the launcher of the website has a setting of that name for something else.
10. **`--check-seconds N` only lowers the limit**, for one run. The website uses it to stop a check shortly before its own limit and shows the visitor what the document of decision 8 says. The tests use it too.
11. **This is no time limit on a finding**. Requirement 036, decision 9 rejects one, because the same file would pass on one machine and fail on another. Here no finding depends on the clock: a run ends with all its findings or with none and red. Only the answers of other hosts to `--online` depend on it, as they did before.
12. **An ordinary file** is a tracked file of a repository the project checks with quality. A built-in rule that takes more than 5 seconds on one of them, or more than 30 seconds on one whole repository where it compares many files, is made faster. The shapes of issue 144 that no such file has stay as they are, bounded by the limit. Rejected: a limit on the size of the file, since a small file can be slow and a large one fast.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 042"] --> P2["⏱️ Measure --all and --base of every repository that uses quality"]
    end
    P2 --> A1
    subgraph A["⏳ A · Limit"]
        A1["👀 A second process keeps the time and knows the open steps"] --> A2["🛑 At the limit: end every group, exit 2, name what was open"]
        A2 --> A3["⚙️ .quality/limits.yml and --check-seconds"]
        A3 --> A4{"🧪 Tests green, run not slower?"}
        A4 -- "🔴 no: fix" --> A1
    end
    A4 -- "🟢 yes" --> B1
    subgraph B["🌐 B · Website and CI"]
        B1["🖥️ The website stops the check before its own limit"] --> B2["📝 A repository that needs longer sets its value"]
    end
    B2 --> C1
    subgraph C["🏃 C · Slow rules"]
        C1["🔎 Rules that are slow on ordinary files"] --> C2["♻️ Read each file once instead of again and again"]
        C2 --> C3{"🧪 Twice the input, at most twice the work?"}
        C3 -- "🔴 no: fix" --> C2
    end
    C3 -- "🟢 yes" --> D1["🏁 Review, commit with operator OK, release"]
```

## Acceptance Criteria

### Limit

- [x] A check whose built-in rule never ends on one file stops at the limit with exit 2, and its message names that rule, that file and the limit in seconds (`test_a_rule_that_never_ends_is_named_with_its_file_in_every_mode` in `tests/integration/hardening/limit/test_stop.py`).
- [x] A check stopped while two external tools run names both, and one second after its end no process of it is left: neither a tool, nor a program a tool started in its group, nor a git call (`test_two_tools_that_never_end_are_named_and_leave_no_process`, `test_a_git_call_that_never_ends_is_named_and_ended` in `tests/integration/hardening/limit/test_stop.py`; `test_a_process_nobody_told_of_yet_is_ended_with_the_run` in `tests/unit/limit/test_guard.py`).
- [x] A check stopped inside a built-in rule while an external tool runs names both and leaves neither (`test_a_rule_and_a_tool_open_together_are_both_named_and_both_ended` in `tests/integration/hardening/limit/test_stop.py`).
- [x] A stopped run prints no finding, and a SARIF file that lay at its path before is unchanged (`test_a_stopped_scan_prints_no_finding_and_leaves_the_sarif_file_as_it_was` in `tests/integration/hardening/limit/test_stop.py`).
- [x] With `--json` a stopped run prints the document of decision 8 and nothing else on stdout (`test_two_tools_that_never_end_are_named_and_leave_no_process`, `test_a_file_name_nobody_can_see_is_escaped_in_the_message_and_the_document` in `tests/integration/hardening/limit/test_stop.py`).
- [x] A file name with U+2028, U+0085 or a right-to-left mark reaches message and document escaped, on one line (`test_a_file_name_nobody_can_see_is_escaped_in_the_message_and_the_document` in `tests/integration/hardening/limit/test_stop.py`).
- [x] `--staged`, `--base REF`, `--all` and `--online` have the limit; without any setting it is 600 seconds. The time a missing database takes to load does not count (`test_a_rule_that_never_ends_is_named_with_its_file_in_every_mode` in `tests/integration/hardening/limit/test_stop.py`; `test_the_clock_starts_once_the_databases_are_there` in `tests/unit/limit/test_board.py`; `test_the_time_before_the_clock_runs_does_not_count` in `tests/unit/limit/test_guard.py`).
- [x] Requests of `--online` for which no time is left are `not_covered`, and the check ends with its findings (`test_requests_without_time_left_are_not_covered_and_do_not_stop_the_check` in `tests/unit/online/test_flag.py`).
- [x] A check whose first process is killed ends within five seconds, also inside one endless step (`test_a_check_whose_first_process_is_killed_does_not_go_on_without_a_limit`, `test_a_check_interrupted_inside_one_endless_step_leaves_nothing` in `tests/integration/hardening/limit/test_ended.py`).
- [x] A tool whose own timeout is longer than the time left ends with the run, and the message names the limit of the run; one whose own timeout is shorter ends with the message it has today (`test_two_tools_that_never_end_are_named_and_leave_no_process`, `test_a_tool_past_its_own_shorter_timeout_ends_with_its_own_message` in `tests/integration/hardening/limit/test_stop.py`).
- [x] After Ctrl-C the exit code is the one of today, and five seconds later no process of the run is left (`test_an_interrupted_check_keeps_its_exit_code_and_leaves_nothing`, `test_a_check_interrupted_inside_one_endless_step_leaves_nothing` in `tests/integration/hardening/limit/test_ended.py`; `test_a_step_that_hears_no_signal_is_ended_with_an_interrupted_run` in `tests/unit/limit/test_guard.py`).
- [x] The process that checks is ended at the limit too when it has given its answer but cannot end, because nobody reads its output any more; how long the answer takes to be shown depends on its reader and does not count (`test_a_check_that_cannot_end_after_its_answer_is_ended_at_the_limit` in `tests/unit/limit/test_guard.py`).
- [ ] A check that ends in time gives the same findings, the same output and the same exit code as before: the integration tests pass unchanged (`tests/integration`, `test_an_answer_arrives_as_it_was_sent` in `tests/unit/limit/test_board.py`). Open: measured on 2026-12-28 with the tests of `26cb09ca` on the source of `2c115da4`, which brought the limit: 1675 pass and 4 fail, none of them for the time. Three cases of `tests/integration/rules/presence/test_languages.py` fail since that commit also passes over files a test has built, and one of `tests/integration/repository/test_bundle.py` since the launcher takes the seconds as one more argument. The tests of 2026-12-27 pass on the source of that day but for three, which need another user than root.
- [x] The median of five `--staged` runs with the second process exceeds the median of five without it by no more than the difference between the slowest and the fastest of those five, taken in turns on one machine (requirement 032, decision 2). Measured 2026-12-26 on this repository with 113 staged files: 7.06 s against 6.92 s, and the five without it lie 0.29 s apart.

### Settings

- [x] `check_seconds: 1800` in `.quality/limits.yml` gives the run 1800 seconds (`test_the_file_gives_the_run_its_seconds` in `tests/integration/hardening/limit/test_settings.py`).
- [x] That value holds before the files of the checked side are read, so reading them may take longer than 600 seconds too (`test_the_seconds_of_the_file_hold_while_the_checked_side_is_read` in `tests/integration/hardening/limit/test_settings.py`).
- [x] `check_seconds` with `3001`, `599`, `0`, `-1`, `true` or `"600"`, a second key and a file that is no mapping each stop the check with exit 2 and name the file and the reason (`test_a_faulty_file_stops_the_check_with_its_name_and_the_reason` in `tests/integration/hardening/limit/test_settings.py`).
- [x] With `--base` and with `--all --waivers-from REF` a branch that raises the value in its own commit still runs under the value of the other side, and a branch that repairs a faulty file there passes (`test_a_branch_runs_under_the_value_of_the_other_side` in `tests/integration/hardening/limit/test_settings.py`).
- [x] `--check-seconds 60` lowers the limit of a repository that sets 1800, and `--check-seconds 3000` leaves it at 1800 (`test_the_smaller_of_two_limits_counts` in `tests/unit/limit/test_board.py`).
- [x] README.md names the file, the key, its range and the option in the section on settings.

### Website and CI

- [x] A hosted scan that runs into the limit shows the visitor what was open, not only that the scan failed, and the slot is free afterwards. The criterion of requirement 002 on exit codes names this case (`test_a_scan_stops_itself_before_its_step_is_ended`, `test_a_scan_at_its_limit_names_what_was_open_and_frees_the_slot` in `tests/service/launcher/test_deadline.py`; `test_a_scan_at_its_limit_shows_what_was_open_as_text` in `tests/service/web/test_share.py`).
- [ ] The pull request lists every repository that uses quality with its commit, the machine and the time of `quality check --all` and of `--base` against its main; one that needs more than 300 seconds has its own `check_seconds` before it takes the new version. Measured 2026-12-27, five repositories are in that list. Open: kevinveenbirkenbach/skills takes 307 seconds and has no value yet, and infinito-nexus/gui is not measured.

### Slow rules

- [ ] In that measurement no built-in rule is over the times of decision 12; the ten slowest are listed with rule, file and time. Open: infinito-nexus/gui is not measured. Measured 2026-12-27 on 4 cores and 16 GB on infinito-nexus/core and five more repositories, no built-in rule is over the times: the longest on one file is `clean.embedded-code` with 0.7 seconds, the longest that compares many files `clean.duplicate-port` with 2.3 seconds, both on core. The three rules on tests judge one file at a time; over the 3464 test files of core they took 148 seconds together and take 97 now, with the same findings, and two of them more than 30 each. Before they were made faster the slowest took 4.3 seconds on one file.
- [x] Each rule made faster for it has a test that counts its work and shows that twice the input costs at most twice the work (`test_twice_the_test_files_cost_at_most_twice_the_visited_nodes`, `test_no_pass_of_the_collector_walks_the_kept_trees`, `test_only_an_equality_with_repository_data_asks_what_the_test_binds`, `test_a_test_that_writes_no_file_is_not_turned_back_into_text`, `test_a_test_without_a_regex_is_walked_twice_for_its_forms` in `tests/unit/speed/test_kept_trees.py`).
- [ ] Issue 144 is answered with what was made faster and what the limit bounds, and closed. Open: the pull request holds the answer, and its merge closes the issue.

### Tests

- Unit: the reader of `.quality/limits.yml`, the smaller of two limits, the list of open steps, the message and the document with an escaped path.
- Integration: a check stopped inside a built-in rule, inside two tools, inside both, and one interrupted by Ctrl-C, each with `--check-seconds`.
- E2E: a hosted scan of a repository that runs into the limit, on the local stack. Not run yet.
