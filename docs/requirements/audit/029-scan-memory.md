# 029 - Scan Memory

## User Story

Before every commit a security scanner called MEDUSA reads the changed files, and somebody judges each of its warnings. Most warnings are false alarms and the same ones return week after week, so people judge them again and again and read less closely each time. From now on each warning shows what was decided about it before and why, so a repeat takes seconds and a new one stands out.

As the operator, I want `security.py` to read the ledger of accepted findings back to me at every open hit, to record several hits of one scan in one call and to list the rules that cost me the most, so that my attention goes to the hits nobody has judged yet.

## Facts from a real ledger (7 weeks)

7443 accepted hits over 634 scanner rules: 42 % were the first of their kind, 29 % the same rule and file on a new line, 18 % the same rule and line text in another file, 9 % the same line with other neighbours and 2 % exact repeats. 25 rules hold 40 % of all, `SC1091` alone 93.

## Decisions

That old rows keep holding (decision 8) is the operator's decision 48e07fc9fd9cd547 of 2026-12-24 (do not re-litigate). Everything else was proposed by an agent and confirmed with the merge.

1. **The memory only informs**: a hit still leaves the score through `accept` for exactly its path and line, never by itself. Scores, exit codes and what an acceptance covers stay as they are. Rejected: accepting a repeat automatically.
2. **Two kinds of earlier judgement per open hit**, each row counted once: `same_line`, the same rule and the same line text in any file, then `same_file`, the same rule in the same file on another line text. Each has the count, the last reason and its date from this repository, and `elsewhere`, the count alone from every other one, because a report may be pasted into a public place. A hit without either is marked `NEW` in the text report.
3. **Several hits, one call**: `accept --scan <report>` takes the JSON of one scan and picks its open hits by rule and by the sha1 of the line text. Each hit becomes its own row with its own path, line and neighbours and passes the check a single one passes; one refused hit records none. The sha1 names the line text, since the report never prints the text itself.
4. **A rule in the scanner's own words**: a description comes from MEDUSA's rule files. MEDUSA's own message may quote the matched line, as its markdown and password checks do, so a message its rule files do not hold keeps only plain words the line does not contain, with `…` for the rest. Where the line is unknown, and in data files whose keys a scanner names, the whole file counts as the line. Rejected: printing the message as it comes.
5. **`security.py rules`** lists per rule its description, how often it was accepted, in how many files and when last, most frequent first, over every repository of the ledger and without a reason. A rule the rule files do not describe, such as those of shellcheck and bandit, takes the description of a row recorded with `--scan` and reads `?` until there is one. The owner decides from it which rules to drop; it drops none.
6. **`SC1091` never counts**: MEDUSA runs shellcheck without `-x`, and then shellcheck prints that code for every sourced file whether it exists or not, so the code carries no information. Rejected: copying the sourced file along, which shellcheck does not read without `-x` and which would add files nobody changed to the scan.
7. **`--open`** prints the counts and the open hits as JSON and leaves the accepted list out; `--json` keeps its shape.
8. **A row belongs to a governed repository** (issue 164), which is its root commits and the place its `origin` remote names, without scheme, user, password and port:
   - a clone of a local path belongs to that path's repository, and a repository without a remote is named by its own folder and keeps its rows when it gets its first one; one that moves to another address starts without its rows;
   - a row holds while its root commits are among the scanned ones, so a merge that imports a second history keeps it;
   - an old row without an origin still holds by its root commits, except in a checkout whose remote is another one than that of the folder it was recorded in;
   - an old row with a folder alone belongs to the repository later rows name for that folder, else to the one found there, and never to one that began after the row was written;
   - `accept` refuses a shallow checkout, whose root commits change once it is deepened, and a report taken in another repository;
   - the review looks acceptances up at the commit its findings came from.

   Rejected: rewriting old rows (the ledger stays append-only and older installs keep reading it); the remote alone (a rebuilt history under one address would inherit); an owner named at every `accept` (one more thing to type and to get wrong).

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 029"] --> P2{"✅ Order clear?"}
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔑 A · Ledger"]
        A1["🏷️ Repository key of issue 164"] --> A2{"🧪 Fork, reused folder and old rows green?"}
        A2 -- "🔴 no: fix" --> A1
    end
    A2 -- "🟢 yes" --> B1
    subgraph B["🧠 B · Memory"]
        B1["🔇 SC1091, descriptions"] --> B2["📚 Earlier judgements, NEW mark"]
        B2 --> B3["✅ accept --scan, rules, --open"]
        B3 --> B4{"🧪 One hit and one clean case per point green?"}
        B4 -- "🔴 no: fix" --> B1
    end
    B4 -- "🟢 yes" --> C1["🕵️ Audit of the diff by reviewers who refute each other"]
    C1 --> C2{"💬 Operator feedback on the draft pull request?"}
    C2 -- "✏️ changes" --> B1
    C2 -- "👍 fits" --> D1["🏁 Merge and release by the operator"]
```

## Acceptance Criteria

### Memory

- [x] An open hit whose rule and line text were accepted in another file names that count, the last reason and its date under `same_line`, in `--json` and in the text. (`test_the_same_line_text_in_another_file_names_count_last_reason_and_date`)
- [x] An open hit whose rule was accepted in the same file on another line text names it under `same_file`. (`test_the_same_rule_in_the_same_file_is_named_apart_from_the_same_line`)
- [x] A hit nobody judged has zero counts and reads `NEW` in the text. (`test_a_hit_nobody_judged_reads_new`)
- [x] Rows of another repository add to `elsewhere` only; neither their reason nor their date is printed. (`test_another_repository_adds_its_number_and_nothing_else`)
- [x] A hit with earlier judgements still counts in the score until `accept` names its path and line. (`test_a_judged_hit_counts_until_its_own_path_and_line_are_accepted`)

### Several hits

- [x] `accept --scan` records one row per open hit of the named rules and line texts, each with its own path, line and neighbours. (`test_one_call_records_a_row_of_its_own_for_every_open_hit_it_picks`)
- [x] A hit whose line changed since the scan is refused, and then no row is recorded. (`test_one_hit_that_changed_since_the_scan_keeps_every_other_from_being_recorded`)
- [x] A rule or a line text the report does not hold as open hit is refused. (`test_a_rule_or_a_line_text_without_an_open_hit_is_refused`)
- [x] A hit without a rule of its own, as from a linter MEDUSA only runs, takes the scanner's name, the linter's rule unless the flagged text holds it, and after a `+` a SHA-1 that tells it apart; one on a line the file does not have counts for the whole file, and takes such a SHA-1 too where it has a rule. So both can be accepted, also as a rejected seed of the release audit, and accepting one accepts no hit that says something else. `rules` counts them together, without it. (`test_a_hit_without_a_rule_and_a_line_is_accepted_by_a_name_no_other_hit_has`, `test_a_hit_on_a_line_the_file_does_not_have_never_rides_on_an_accepted_file`, `test_a_rejected_seed_without_a_rule_and_a_line_gets_its_accept_command`)
- [x] A report of another repository is refused. (`test_a_report_of_another_repository_or_none_at_all_is_refused`)

### Rules

- [x] `rules` lists the most frequent rule first with its description, count, files and last date. (`test_the_most_accepted_rule_comes_first_with_what_it_looks_for`)
- [x] A description never holds a value of the matched line, and a message of MEDUSA's rule files is printed in full. (`test_a_message_is_told_in_full_unless_it_may_quote_the_line`, `test_a_value_of_the_line_never_reaches_the_description`)
- [x] A `SC1091` hit leaves the scan, and another shellcheck code of the same file stays. (`test_a_source_shellcheck_was_not_told_to_follow_never_counts_and_its_other_codes_do`)
- [x] `--open` prints the open hits and the count of accepted ones, not their list. (`test_only_counts_and_open_hits_are_printed_and_accept_takes_them`)

### Repository key

- [x] A fork with the same root commits and another `origin` inherits no row, a clone of the accepted repository does. (`test_a_fork_with_the_same_roots_inherits_no_row_and_a_clone_does`)
- [x] A folder reused by a younger repository hands it no old row, and the old rows keep holding for the repository they were recorded in. (`test_a_reused_folder_hands_the_newcomer_no_old_row`, `test_a_newcomer_that_accepts_a_hit_of_its_own_still_gets_no_older_row`)
- [x] A row recorded before this change holds as before in its own repository. (`test_an_old_row_whose_folder_is_gone_keeps_holding_by_its_roots`, `test_an_old_row_stays_with_its_owner_after_a_merge_and_leaves_a_fork_out`)
- [x] A merge that imports a second history keeps the rows, and `accept` in a shallow checkout exits 2. (`test_a_merge_of_a_second_history_keeps_the_rows`, `test_a_shallow_checkout_is_refused_until_its_history_is_whole`)

### Tests

- Unit: `tests/skills/agent/test_repository.py`, whose rows hold where.
- Integration: `tests/skills/security/test_memory.py`, what a description keeps, the scan, `accept --scan`, `rules` and `--open` against a fake scanner that replays messages.
- E2E: n/a: the skill has no service or user interface.
