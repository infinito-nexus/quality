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

- [ ] A bypass actor that is an account or an app counts as spared only when its kind and id are those GitHub gives for a login under `spared`; every other bypass actor except a deploy key is reported.
- [ ] An actor that may bypass a lock only in a pull request is reported for the default branch and a release branch, where it could merge, and not for other branches and tags.
- [ ] An account GitHub does not know, a list or a ruleset it refuses and bypass actors it hides make the lock `not_covered` with the reason, never a pass.

### Branches and tags

- [ ] The default branch needs a lock against merges, pushes without a pull request, forced pushes and deletion; a rule that lets nobody update the branch counts for the first three. In a fork such a rule does not stop merges when it lets the fork follow its origin.
- [ ] Each branch below `release/` needs the same locks, every other branch one against forced pushes and one against deletion. A finding names the first branch it is true for.
- [ ] A version tag that is not free needs a lock against its creation, too, and so does the next major version after the newest of them, free ones left out. A repository without such a tag needs none.
- [ ] A pattern is read as GitHub reads it, by Ruby's `File.fnmatch` with `FNM_PATHNAME`: `**/` goes through any number of levels, a `**` at the end through one.
- [ ] A branch below `dependabot/` or `update/` and a ref that matches `free_refs` are not judged; `free_refs` changes nothing for the default branch or a release branch.
- [ ] `merge` under `open_locks` drops only the lock against merges, for the default branch and the release branches; `branch-deletion` drops only the lock against the deletion of other branches.

### File

- [ ] An entry of `spared`, `free_refs` or `open_locks` without a reason, a repeated account, a ref that does not start with `refs/heads/` or `refs/tags/` and another lock than those two stop the check with exit 2 and name the entry.

### Tests

- Unit: every criterion above on recorded answers of rulesets and of branch protection.
- Integration: n/a: the rule only runs against GitHub.
- E2E: the rule judges the real repositories read only, and its findings are compared with the rulesets shown on GitHub.
