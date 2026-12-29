# 040 - Merge Signature

## User Story

As the operator of repositories in which robots merge what I approved, I want quality to report every workflow that merges a commit without asking GitHub whether its signature is verified, so that a robot never merges a commit nobody vouches for.

## Decisions

Decision 1 is the operator's of 2026-12-24 (do not re-litigate). All others are proposals of an agent; the operator has not decided them.

1. **A robot merges only a commit whose signature GitHub has verified** (decision 83cefdc4796d76ec): it holds for all repositories, and quality gets a rule that reports every workflow which merges without that check.
2. **One more rule next to the auto-merge rules, `repo.bots.merge-signature`** (proposal): it judges the steps `repo.bots.merge-pin` finds and changes the meaning of no other rule. Rejected: a further reason of `merge-pin`, since a repository could then not tell the two apart.
3. **Judged by running the script as if the commit were not verified** (proposal): the code that follows a script for `repo.bots.automerge-gate` runs the job once more, with `false`, `null` or an error as GitHub's answer. The check counts only when no merge is reached then. Rejected: looking for the text of a check, since a check behind `|| true` has the same text.
4. **Only GitHub's answer for exactly the pinned commit counts** (proposal): `.commit.verification.verified` of `repos/OWNER/REPO/commits/SHA`, `.verification.verified` of `repos/OWNER/REPO/git/commits/SHA`, or `signature { isValid }` of that commit through GraphQL, all read with `gh api`. A merge that names no commit is reported, because no check can be for the commit it merges. A commit counts as pinned when it stays the same while the job runs: a value of the event, `github.sha`, an input, a matrix value, an output nobody has to follow into a shell command, or a written SHA. Rejected: `verification.reason`, since one plain answer is enough and only the word `valid` in it says the same, and `git log --show-signature`, since it does not ask GitHub.
5. **The check stands in the job that merges** (proposal): one in another job is reported, with `needs` too, because the auto-merge rules do not read `needs`. Per job one commit is followed, since each costs one more run; a step that merges another one is reported with that reason.
6. **Only the commit at the top of the pull request is checked** (proposal): see "What the rule does not cover".

## What the rule does not cover

- **An unsigned commit below the top**: only the top commit is asked for. Its signature covers the hash of its parent, so nobody can swap a commit below it afterwards. It does not say that the signer wrote or read those commits: with a merge commit or a rebase, an unsigned commit below the top reaches the default branch, under any author name its maker typed in.
- **What checking all of them would cost** (proposal for the operator, not built): `GET /repos/OWNER/REPO/pulls/NUMBER/commits` holds the same field for up to 100 commits per call and ends at 250 commits, so a merge takes one call, at most three, instead of one. A larger pull request needs the comparison of two commits, one call per 100 commits. The `GITHUB_TOKEN` of a workflow has 1,000 calls per hour and repository, so the limit is out of reach for either way. The list is read at the time of the merge, so a script also has to compare its last commit with the pinned one. The real price is another: one unsigned commit anywhere in a pull request then blocks it until its history is rewritten.
- **A branch setting of GitHub**: branch protection and rulesets can demand signed commits too. Quality cannot see that in the files, so it is no proof here, and a repository that relies on it alone is reported.

- **The later commit of `gh pr merge --auto`**: the check in front of it asks for the signature of the pinned head once, when auto-merge is switched on. A commit that somebody with write access pushes after that is merged once the required checks pass, and nobody asks for its signature. The rule is content with such a merge, since the file shows a check of the commit it names. A required check that asks for the signature of every new head closes that, or a merge without `--auto`.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["💬 Decision 83cefdc4796d76ec"] --> P2["📋 Requirement 040"]
    end
    P2 --> A1
    subgraph A["🔏 A · Rule"]
        A1["🔁 Follow the job as if the commit were not verified"] --> A2["📏 repo.bots.merge-signature reports a merge that is still reached"]
        A2 --> A3{"🧪 Tests green?"}
        A3 -- "🔴 no: fix" --> A1
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["📦 B · Rollout"]
        B1["🔭 Trial on core and quality, read only"] --> B2{"💬 Operator feedback?"}
        B2 -- "✏️ changes" --> A1
    end
    B2 -- "👍 fits" --> E1["🏁 Review, commit with operator OK, hand-over"]
```

## Acceptance Criteria

### Proof

- [x] A step that merges a pull request is reported unless the same job, before the merge, asks GitHub whether the commit the merge is pinned to is verified, over the commits API or GraphQL, and stops at every other answer than `true`.
- [x] The check counts in the merging script, in an earlier step that fails, in a script of the repository, and as a step output that the `if:` of the merging step compares with `'true'`.
- [x] Each of these is reported: a check of another commit, one behind `|| true` or `set +e`, one of `verification.reason` alone, one in another job, with or without `needs`, `git log --show-signature` without a comparison, and a check after the merge.
- [x] A script that goes on at `null`, an empty answer or an API error is reported, also when it stops at `false`.

### Message

- [x] The finding names the step, says what is missing and shows the lines that fix it; a workflow with these lines is not reported.
- [x] The lines name the head commit in a way that is not empty in any event that starts the step: a pull request, `workflow_run`, `workflow_call`, `workflow_dispatch`, `push` and `schedule` among them.

### Limits

- [x] `repo.bots.automerge-gate`, `repo.bots.merge-pin`, `repo.bots.workflow-owner` and `repo.bots.environment-policy` report the same as before, with one difference in 1.10.0: an `if:` with a blank or a line break around its `${{ }}`, as `if: |` leaves one, is a text that GitHub always takes as true, so these rules take it as true now as well (tests/unit/bots/automerge/test_environments.py). Since 1.11.0 there are three more: a loop over a pattern for file names or with `select` may have no round, a program behind `exec` can end the script (`test_output_a_loop_writes_for_sure_keeps_the_merge_away` and `test_exec_of_a_program_ends_the_step_in_front_of_the_check` in tests/unit/bots/automerge/signature), and `shopt -uo errexit` counts like `set +e` (`test_step_that_lets_anyone_pass_proves_nothing` in tests/unit/bots/automerge/test_guards.py).
- [x] Twice the steps or twice the lines of a script make at most twice the work of the rule, counted in calls and not with a clock (tests/unit/bots/automerge/shell/test_signature_linear.py).
- [x] The workflows of this repository are clean under the rule.

### End to end

- [x] A test in tests/e2e runs the rule on the public repositories infinito-nexus/core and infinito-nexus/quality: `make test-e2e-signature` clones both, adds one workflow that checks the signature and one that goes on without it, and finds the second one only (tests/e2e/test_merge_signature.py).

### Tests

- Unit: every criterion above on workflows, one that is reported and one that is not per form.
- Integration: the rule on a fixture repository through `quality check`.
- E2E: the rule reads the public repositories infinito-nexus/core and infinito-nexus/quality.
