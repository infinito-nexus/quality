# 034 - Branch Names and Labels

## User Story

As the operator of repositories in which agents and people work side by side, I want every branch and every pull request to say in the same words what it is, so that I can read a list of them in any repository without knowing who made them.

## Decisions

A decision that names a decision number is the operator's of 2026-12-23 (do not re-litigate). The others were proposed by an agent and confirmed with the merge.

1. **One list of prefixes, the one of core** (decision dad1374075f1b069): `feature`, `fix`, `update`, `chore`, `documentation` and `agent`. Most branches carry one of them already, and the CI of core sorts its runs by them. Rejected: the words of the commit types (`feat`, `docs`, `ci`), since core would have to rebuild its CI and its guide, two more prefixes (`test`, `hotfix`), and a list per repository.
2. **The prefix says what the change is, not who made it** (decision dad1374075f1b069 too): an agent in the cloud or on the laptop uses the same six. `cloud/`, `claude/` and the like are no prefixes. Branches with such a name that are already on GitHub end with their merge and are not renamed.
3. **Names nobody chooses stay allowed**: the default branch, release branches and the names GitHub or a bot gives, such as `dependabot/…`, `alert-autofix-…` and `revert-…`.
4. **One small set of labels, nothing is deleted** (decision bdf26eb2a7b1245f): `🤖 Agent`, `🚑 hotfix`, `🎯 90/5`, `🚧 blocked`, `🔴 major`, `🟡 minor` and `🟢 patch`, with the colour and the sentence core gives them. Labels a repository has besides them stay; those that steer the test runs of core stay in core. Rejected: all labels of core everywhere, since most steer runs no other repository has, and removing unused ones.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["💬 Two cards with the operator"] --> P2["📋 Requirement 034"]
    end
    P2 --> A1
    subgraph A["🌿 A · Names"]
        A1["📏 convention.branch-name holds the six prefixes"] --> A2["🧾 Common agent guide names them"]
        A2 --> A3{"🧪 Tests green?"}
        A3 -- "🔴 no: fix" --> A1
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["🏷️ B · Labels"]
        B1["🌐 repo.agents.labels asks GitHub"] --> B2{"🧪 Green on recorded answers?"}
        B2 -- "🔴 no: fix" --> B1
        B2 -- "🟢 yes" --> B3["🖱️ One operator row adds the missing labels"]
        B3 --> B4{"💬 Operator feedback?"}
        B4 -- "✏️ changes" --> B1
    end
    B4 -- "👍 fits" --> E1["🏁 Review, commit with operator OK, hand-over"]
```

## Acceptance Criteria

### Branch names

- [x] `convention.branch-name` accepts `<prefix>/<topic>` with the six prefixes of decision 1 and the names of decision 3, and reports every other name, `cloud/<topic>` and `hotfix/<topic>` included.
- [x] The common part of the agent guide names the six prefixes for the laptop and the cloud alike.

### Labels

- [x] `repo.agents.labels` (only with `--github`, only in a repository with `.quality/agents.yml`) reports each label of decision 4 the repository lacks and names the command that creates it.
- [x] It reports no label a repository has besides them, and a list GitHub refuses is `not_covered`, never a pass.
- [x] Every repository in which agents work holds the seven labels, read back from GitHub after the row ran.

### Tests

- Unit: the label rule on recorded answers.
- Integration: the branch rule on a fixture repository per kind of name.
- E2E: n/a: the row only adds labels, and its result is read back from GitHub.
