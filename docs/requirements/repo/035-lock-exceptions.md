# 035 - Lock Exceptions

## User Story

As the operator of repositories in which agents work under accounts of their own, I want quality to check that only the accounts I name change a default branch, overwrite a branch or set a version, so that the lock stays complete when a repository, a branch or an account is added.

## Decisions

A decision that names a decision number is the operator's of 2026-12-23 (do not re-litigate). The others were proposed by an agent and confirmed with the merge.

1. **The lock is checked for good, not set once** (decision 7144a04e0a1ec9e7): the rulesets on GitHub hold it, `repo.agents.branch-lock` of requirement 033 reports what they leave open. Rejected: the rulesets alone, since nobody notices when a new repository has none.
2. **What is locked**: only a named account merges into or pushes to the default branch and a release branch; nobody else overwrites or deletes any other branch; nobody else sets, moves or deletes a version tag.
3. **Named accounts, not administrators**: `.quality/agents.yml` lists under `spared` each account that may pass the lock, with a reason. An app that merges what the operator approved is named by its login, `<app>[bot]`. A role, a team or "every administrator" is no name: who belongs to it changes without a change in the repository. Rejected: the operator's account as a fixed value in quality, since other people use it too.
4. **Compared by the id GitHub gives the account**: a ruleset names an account or an app only by that id, so quality asks for it. An account that is renamed keeps its id, and a new account with the old name has another one.
5. **Free refs are named too**: every repository leaves `dependabot/` and `update/` free, because bots renew these branches with a forced push. Any other pattern stands under `free_refs` with a reason. A release branch is never free.
6. **An entry that is no longer needed is no finding**: it opens nothing, the ruleset on GitHub decides.
7. **Rulesets, not branch protection**: branch protection is still read for the default branch, but its list of who may push binds no administrator, so the rule calls that `not_covered`. For every other branch only a ruleset counts. Rejected: reading the protection of each branch, since only an administrator sees it.
8. **Two locks can stay open, each with a reason** (decision 8ec8d63828d1b417): where an app merges what the operator approved, `merge` stands under `open_locks`; where merged branches are deleted, `branch-deletion`. No other lock can stand there; beyond that, only `free_refs` leaves another branch or a version tag open.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["🔒 Locks on GitHub, set by the operator"] --> P2["📋 Requirement 035"]
    end
    P2 --> A1
    subgraph A["🔍 A · Check"]
        A1["🧾 spared and free_refs in .quality/agents.yml"] --> A2["🌐 repo.agents.branch-lock reads branches, tags and rulesets"]
        A2 --> A3{"🧪 Green on recorded answers?"}
        A3 -- "🔴 no: fix" --> A1
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["📦 B · Rollout"]
        B1["🔭 Trial on the real repositories, read only"] --> B2["🔒 Missing locks set by the operator"]
        B2 --> B3{"💬 Operator feedback?"}
        B3 -- "✏️ changes" --> A1
    end
    B3 -- "👍 fits" --> E1["🏁 Review, commit with operator OK, hand-over"]
```

## Acceptance Criteria

### Accounts

- [x] A bypass actor that is an account or an app counts as spared only when its kind and id are those GitHub gives for a login under `spared`; every other bypass actor except a deploy key is reported: `test_app_is_named_by_its_bot_login_and_is_no_account_with_the_same_id`, `test_only_the_account_the_repository_names_may_pass`, `test_lock_another_may_pass_is_reported`.
- [x] An actor that may bypass a lock only in a pull request is reported for the default branch and a release branch, where it could merge, and not for other branches and tags: `test_lock_another_may_pass_is_reported`, `test_who_may_pass_the_lock_of_another_branch_is_judged_too`, `test_version_tag_another_may_change_past_its_lock_is_reported`.
- [x] An account GitHub does not know, a list or a ruleset it refuses and bypass actors it hides make the lock `not_covered` with the reason, never a pass: `test_only_the_account_the_repository_names_may_pass`, `test_lists_github_refuses_are_not_covered`, `test_ruleset_github_refuses_is_no_lock_and_no_gap`, `test_hidden_bypass_is_not_covered_while_a_missing_lock_is_still_reported`, `test_hidden_bypass_of_a_tag_ruleset_is_not_covered_while_a_missing_lock_is_still_reported`.

### Branches and tags

- [x] The default branch needs a lock against merges, pushes without a pull request, forced pushes and deletion; a rule that lets nobody update the branch counts for the first three. In a fork such a rule does not stop merges when it lets the fork follow its origin: `test_branch_nobody_locked_takes_every_push`, `test_each_lock_the_rulesets_leave_out_is_reported`, `test_only_in_a_fork_an_update_rule_may_let_a_branch_follow_its_origin`.
- [x] Each branch below `release/` needs the same locks, every other branch one against forced pushes and one against deletion. A finding names the first branch it is true for: `test_release_branch_needs_the_locks_of_the_default_branch`, `test_each_open_lock_drops_no_other_lock`, `test_a_release_branch_of_a_fork_takes_a_merge_when_it_may_follow_its_origin`, `test_every_branch_needs_a_lock_against_overwriting_and_deletion`, `test_a_finding_names_the_first_branch_it_is_true_for`.
- [x] A version tag that is not free needs a lock against its creation, too, and so does the next major version after the newest of them, free ones left out. A repository without such a tag needs none: `test_version_tag_needs_a_ruleset_that_names_it`, `test_next_version_nobody_has_set_yet_needs_its_lock_too`, `test_next_version_is_not_counted_from_a_tag_that_is_free`, `test_next_version_that_is_free_does_not_hide_the_one_after_it`, `test_repository_without_a_version_tag_needs_no_tag_lock`.
- [x] A pattern is read as Ruby's `File.fnmatch` with `FNM_PATHNAME` reads it, which GitHub names for its rulesets: `**/` goes through any number of levels, a `**` at the end through one, and a character set, a backslash and an open bracket mean what they mean there. `test_a_pattern_selects_the_refs_ruby_selects` (`tests/unit/agents/test_ruby_fnmatch.py`) compares 35 patterns below `refs/heads/` with the answers of Ruby 3.4.12. A pattern that does not start with `refs/` selects no branch and no tag: `test_a_pattern_that_starts_no_full_ref_selects_nothing`. GitHub says it takes no backslash as an escape and no `[^a]`; should a ruleset hold one all the same, it is read as Ruby reads it.
- [x] A branch below `dependabot/` or `update/` and a ref that matches `free_refs` are not judged; `free_refs` changes nothing for the default branch or a release branch: `test_only_the_refs_every_repository_or_the_file_leaves_free_need_no_lock`, `test_free_refs_change_nothing_for_the_default_branch`.
- [x] `merge` under `open_locks` drops only the lock against merges, for the default branch and the release branches; `branch-deletion` drops only the lock against the deletion of other branches: `test_each_open_lock_drops_no_other_lock`, `test_locks_a_repository_leaves_open_on_purpose_are_not_asked_for_and_all_others_are`.

### File

- [x] An entry of `spared`, `free_refs` or `open_locks` without a reason, a repeated account, a ref that does not start with `refs/heads/` or `refs/tags/` and another lock than those two stop the check with exit 2 and name the entry: `test_a_malformed_agents_file_stops_the_check_and_names_the_entry`, `test_malformed_file_names_the_entry`.

### Tests

- Unit: every criterion above on recorded answers of rulesets and of branch protection.
- Integration: n/a: the rule only runs against GitHub.
- E2E: the rule judges the real repositories read only, and its findings are compared with the rulesets shown on GitHub.
