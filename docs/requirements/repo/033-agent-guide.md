# 033 - Agent Guide

## User Story

As the operator of repositories in which agents work on my laptop and in the cloud, I want quality to keep one common agent guide in all of them and to check the locks behind it, so that an agent follows the same rules everywhere and a mistake in one repository cannot reach main, a version or a secret.

## Decisions

A decision that names a decision number is the operator's of 2026-12-23 (do not re-litigate). The others were proposed by an agent and confirmed with the merge.

1. **One text, two parts** (decision 070ea200141c37fb): each repository has one `AGENTS.md`. On top stands what always holds, below it a short part for the laptop and a short part for the cloud. The agent finds out itself where it runs (`CLAUDE_CODE_REMOTE` is `true` in the cloud). Rejected: a second file for the cloud, and exceptions spread over the text.
2. **Rights stand only in the list of rights** (decision 070ea200141c37fb): the guide names no command that is allowed or forbidden, it points to `.claude/settings.json`. Two places would contradict each other sooner or later.
3. **All five checks are lasting rules** (decision e32d73699686e510): the common text from one source, main and version tags locked on GitHub, secrets only for main and versions, push rules tried by their effect, no dead command in the guide. The last one is no rule of its own: `coding.make-missing-target` already reads scripts and workflows and now reads the guide too, in every repository.
4. **Only repositories in which agents work** (decision dd80954c929a1d31): a repository switches the rules on with `.quality/agents.yml`. Rejected: every repository, since most have no agent.
5. **The source lies in quality**: `quality export agents` writes the common part between two marker lines of `AGENTS.md` and leaves everything outside them alone, so a repository keeps its own part. The text is public, so it holds no name of a person, a machine or an account and no path below a home folder. Rejected: comparing the whole file, since a large repository needs more of its own than a small one.
6. **A new text reaches a repository with its next quality release**: the rule compares with the release the repository pins, so nothing turns red overnight.
7. **Other guide files only point to it**: `CLAUDE.md` and `GEMINI.md` hold nothing but a title and the line that names `AGENTS.md`. A second guide beside the first is the drift this requirement ends.
8. **Exceptions for secrets are named**: some secrets have to be readable by every branch, such as a read-only registry login for the jobs of a pull request. `.quality/agents.yml` lists each with one sentence why everyone who may push may read it. Every other secret belongs into an environment that only the default branch or a version tag may use. A finding names the secret, quality never asks for its value.
9. **Push rules are judged by what they do**: quality plays a fixed list of commands against the `deny`, `ask` and `allow` entries, as Claude Code matches them, and compares the answers. The list of commands comes from the list of rights the skills repository keeps. A search for the text of an entry would accept a list that looks right and lets `git push origin main` pass.
10. **What never becomes a rule**: a search for sentences that contradict the settings (a machine would have to understand prose, a word search raises false alarms; decision 2 solves it), headings, length or wording of a repository's own part, and the names of branches, which requirement 034 settles for every repository.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 033"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🧾 A · One text"]
        A1["📝 Common part from core's guide"] --> A2["⚙️ quality export agents"]
        A2 --> A3["🔍 repo.agents.guide, and coding.make-missing-target reads the guide"]
        A3 --> A4{"🧪 Unit and integration green?"}
        A4 -- "🔴 no: fix" --> A1
    end
    A4 -- "🟢 yes" --> B1
    subgraph B["🔒 B · Locks on GitHub"]
        B1["🌐 repo.agents.branch-lock"] --> B2["🔑 repo.agents.open-secret"]
        B2 --> B3{"🧪 Green on recorded answers?"}
        B3 -- "🔴 no: fix" --> B1
    end
    B3 -- "🟢 yes" --> C1
    subgraph C["🚦 C · Push rules"]
        C1["📜 List of rights of the skills repository"] --> C2["🎬 repo.agents.push-rules plays the commands"]
        C2 --> C3{"🧪 Same answers as Claude Code?"}
        C3 -- "🔴 no: fix" --> C2
    end
    C3 -- "🟢 yes" --> D1
    subgraph D["📦 D · Rollout"]
        D1["📥 One pull request per repository, core first"] --> D2{"💬 Operator feedback on the first one?"}
        D2 -- "✏️ changes" --> A1
    end
    D2 -- "👍 fits" --> E1["🏁 Review, commit with operator OK, hand-over"]
```

## Acceptance Criteria

### Switch

- [x] Without `.quality/agents.yml` no `repo.agents.*` rule reports a finding: `test_without_the_file_no_agent_rule_reports_anything`, `test_the_common_guide_is_asked_for_where_agents_work_and_the_export_writes_it`, `test_only_a_repository_with_the_file_is_judged_and_a_change_that_deletes_it_too`.
- [x] A change that deletes `.quality/agents.yml` is still judged by all of them: `test_a_change_that_deletes_the_file_is_judged_by_every_agent_rule`, `test_the_common_guide_is_asked_for_where_agents_work_and_the_export_writes_it`, `test_only_a_repository_with_the_file_is_judged_and_a_change_that_deletes_it_too`.
- [x] `.quality/agents.yml` with an unknown key, a repeated key or an exception without a reason stops the check with exit 2 and names the entry: `test_a_malformed_agents_file_stops_the_check_and_names_the_entry`, `test_malformed_file_names_the_entry`.

### Common text

- [x] `quality export agents --write` puts the common part between the marker lines of `AGENTS.md`, creates the file where there is none, and leaves every byte outside the markers as it was; a second run changes nothing: `test_the_export_creates_a_missing_guide_and_keeps_every_byte_around_its_marks`, `test_the_common_guide_is_asked_for_where_agents_work_and_the_export_writes_it`, `test_the_part_takes_its_place_and_every_other_byte_stays`.
- [x] A file with one marker, two pairs or the markers in the wrong order is refused with exit 2 and stays as it was: `test_the_export_refuses_marks_that_are_no_pair_and_leaves_the_guide`, `test_marks_that_are_no_pair_are_refused`.
- [x] `repo.agents.guide` reports a missing `AGENTS.md`, a missing part and a part that differs from the export, and nothing for a change outside the markers: `test_a_guide_that_is_not_the_common_one_is_a_finding`, `test_the_common_guide_is_asked_for_where_agents_work_and_the_export_writes_it`.
- [x] `repo.agents.guide` reports a `CLAUDE.md` or `GEMINI.md` that holds more than a title and the line naming `AGENTS.md`, also where the rest stands on that line or behind `#`: `test_a_second_guide_only_names_the_first`, `test_a_guide_that_is_not_the_common_one_is_a_finding`.
- [x] The common part names no person, machine, path below a home folder or account, checked by a second reader and recorded in the commit message: the answer of the second reader stands in the message of `e74a442`, and the text has not changed since.

### Dead commands

- [x] `coding.make-missing-target` reports a `make` target that `AGENTS.md`, `CLAUDE.md` or `GEMINI.md` names in a code span or a shell block and no makefile of the repository defines, on the line that names it, and stays quiet for a target an included makefile defines. It needs no switch. A repository without any makefile gets no finding: what its guide names is a target of another repository (decision of an agent, 2026-12-30; `test_a_guide_without_a_makefile_misses_no_target` in `tests/unit/source/test_guide.py`).
- [x] It reads the calls with the reader that already checks scripts and workflows, not with a second one, and stays quiet for a placeholder such as `make <target>` and for `make` in prose: `test_the_make_calls_a_guide_shows`, `test_make_goals_an_agent_guide_names_are_looked_up_in_the_makefile`, `test_make_goals_of_scripts_and_workflows_are_looked_up_in_the_makefile`.
- [x] A relative link of the guide whose file the repository does not hold is a finding of `clean.markdown-broken-link`, proven by a test on `AGENTS.md`; no second rule reports it: `test_a_dead_link_of_an_agent_guide_is_a_finding`, `test_no_second_rule_reports_the_dead_link_of_an_agent_guide`.

### Locks on GitHub

- [x] `repo.agents.branch-lock` (only with `--github`) reports a branch and a version tag (`v` and a digit) that somebody can change whom the repository does not name, tested on answers of branch protection and of rulesets written in the shape GitHub gives them. Requirement 035 says what is locked, who may pass and which refs stay free: `test_the_agent_rules_ask_github_only_with_the_flag`, `test_branch_nobody_locked_takes_every_push`, `test_version_tag_needs_a_ruleset_that_names_it`, `test_branch_protection_is_judged_like_a_ruleset`, `test_lock_another_may_pass_is_reported`, `test_only_the_account_the_repository_names_may_pass`.
- [x] It reports nothing about tags for a repository without a version tag: `test_repository_without_a_version_tag_needs_no_tag_lock`.
- [x] An answer GitHub refuses, or a lock GitHub does not offer for the repository, is `not_covered` with the reason, never a pass: `test_lists_github_refuses_are_not_covered`, `test_rulesets_the_plan_does_not_offer_are_not_covered`, `test_ruleset_github_refuses_is_no_lock_and_no_gap`, `test_protection_only_an_administrator_may_see_is_not_covered`.

### Secrets

- [x] `repo.agents.open-secret` (only with `--github`) reports each secret stored for the whole repository that `.quality/agents.yml` does not except, by its name: `test_the_agent_rules_ask_github_only_with_the_flag`, `test_secret_outside_an_environment_is_reported_by_its_name`.
- [x] It also reports a secret the organization shares with the repository, since every branch can read that one too: `test_secret_outside_an_environment_is_reported_by_its_name`.
- [x] The file of the checked side counts, so the pull request that adds an exception is green before its merge: `test_the_file_of_the_checked_side_decides_not_the_one_on_github`, `test_exception_of_the_checked_side_counts_before_the_merge`.
- [x] An exception for a secret that does not exist is reported, so the list stays true, unless GitHub refuses one of the lists: `test_exception_without_its_secret_is_reported`, `test_list_github_refuses_is_not_covered_and_calls_no_exception_stale`.
- [x] No request of `repo.agents.open-secret` can return the value of a secret: a test fails when it asks another endpoint than the two lists of names: `test_only_the_two_lists_of_names_are_asked_for`.

### Push rules

- [x] `repo.agents.push-rules` reports a settings file that lets one of these pass: a push to the default branch, a forced push, a push or deletion of a version tag, a merge of a pull request, a release: `test_each_right_a_list_leaves_open_is_reported`, `test_a_list_that_only_looks_right_is_reported_by_what_passes_it`, `test_settings_that_let_an_agent_push_or_merge_are_reported_where_agents_work`. A call that no entry of `deny` or `ask` stops passes, also where `allow` does not name it, since a mode without questions runs it; a repository without the file lets every one pass. The calls stand in `rules/bots.yml`.
- [x] It reports a settings file under which an agent in the cloud cannot commit on its own branch, by `deny` or by `ask`, since nobody answers there; also for a commit whose message holds the word push: `test_settings_under_which_no_agent_in_the_cloud_can_commit_are_reported_where_agents_work`, `test_a_list_under_which_an_agent_in_the_cloud_cannot_commit_is_reported`, `test_a_list_that_stops_only_a_commit_whose_message_holds_the_word_push_is_reported`, `test_a_list_that_leaves_a_commit_alone_gets_no_finding`. An agent there hands in a package and needs no push. The calls, `git add` and `git commit`, stand under `cloud_rights` in `rules/bots.yml`. The same settings serve the laptop: that the operator is asked there before every commit stands in the guide, not in them. Core does it so too (`3d5c729d`); it has no `.quality/agents.yml` yet, so its files were read, not judged by the rule.
- [ ] The answers for a table of entries and commands equal those of Claude Code, recorded once per supported version. Open: the table of its documentation of 2026-12-28 is held by `test_an_entry_stops_what_the_documentation_of_claude_code_says`; nobody has recorded the answers of the program yet.

### Tests

- Unit: the marker reader, the settings reader, each online rule on recorded answers, the matcher of the push rules.
- Integration: `quality export agents --write` and `quality check` on a fixture repository with and without the switch.
- E2E: the first pull request in core, with the operator's feedback on the text, before any other repository follows.
