# 022 - Commit Chain on kvb-quality-score with Branch and History Fields

## User Story

As the operator, I want every commit in every repository scored by one scorer with fix, break, tokens, velocity, security, legal, architecture, UX, branch and history, so that no field is missing in the commit table.

## Decisions (operator-confirmed 2026-12-03; do not re-litigate)

1. **One scorer**: `kvb-git-commit-no-verify` and every other commit skill call `kvb-quality-score`; `kvb-check-score` in the skills repository becomes a thin alias that forwards its flags. Rejected: copying legal, architecture, UX, branch and history into `kvb-check-score`, which would keep two scorers side by side.
2. **New flags**: `--branch <0-100> --branch-match "<ref>:<path>"` and `--history <0-100> --history-match "<sha> <why>"`, their values from `kvb-git-merge-fix/scripts/aware.py score` (skills requirement 188). The block prints `🌿 Branch: 35 % ¹` with the note `¹ meta/lifecycle.yml on feature/iam-profile-rbac`, and `📜 History: 100 %`.
3. **Gate**: a 🌿 or 📜 value below 80 % names its match in the gate line and exits 3 (ask the operator), as security below 100 % does.
4. **UX field**: `--ux` comes from [023](023-ux-score.md) and shows `✨ UX: –` until 023 lands.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 022"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🧮 A · Scorer"]
        A1["🧾 Goldens with 🌿 and 📜"] --> A2["🖨️ score.py takes --branch and --history"]
        A2 --> A3["🚦 Gate exit 3 below 80 %"]
        A3 --> A4{"🧪 Goldens green?"}
        A4 -- "🔴 no: fix" --> A2
    end
    A4 -- "🟢 yes" --> B1
    subgraph B["🔗 B · Commit chain"]
        B1["🔀 kvb-check-score forwards to kvb-quality-score"] --> B2["🧩 Commit skills pass aware.py values"]
        B2 --> B3{"🧪 Old flags print the old block plus – ?"}
        B3 -- "🔴 no: fix" --> B1
        B3 -- "🟢 yes" --> BF{"💬 Operator feedback?"}
        BF -- "✏️ changes" --> A2
    end
    BF -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, hand-over"]
```

## Acceptance Criteria

### Scorer

- [x] `score.py … --branch 100 --history 100 --message-block` prints `🌿 Branch: 100 %` and `📜 History: 100 %` in the block's line order.
- [x] `score.py … --branch 35 --branch-match "feature/iam-profile-rbac:meta/lifecycle.yml"` exits 3 and its gate line names that match.
- [x] A missing `--branch` or `--history` prints `–` for that field and does not change the gate.

### Commit chain

- [ ] `kvb-check-score/scripts/score.py` called with its old flags prints the same block as before plus `–` for every new field. Open: the skills repository has no alias yet (`db63aad`), its `score.py` is still a scorer of its own. For a change that passes the gate, `kvb-quality-score/scripts/score.py` prints the old lines in their order for the old flags plus `--legal - --legal-blockers 0 --architecture -`, with `–` for each new field, and adds the line `Metrics:` above them and a blank line before the gate. For one that fails it, the gate line has another text, and `--table` is refused since 1.0.0.
- [ ] `kvb-git-commit-no-verify` passes the `aware.py score` values as `--branch` and `--history`. Open: the skill, in the skills repository (`db63aad`), calls no `aware.py` and passes neither flag; `kvb-git-commit-next`, which calls it, prints both values before the commit and hands none of them on.

### Tests

- **Unit**: goldens for 🌿 and 📜 at 100 %, at 35 % with a match and missing; negative control: a value of 79 % without exit 3 fails.
- **Integration**: the alias run with the old flags in a scratch skills checkout prints the old block plus `–` byte for byte; and `kvb-git-commit-no-verify` committing in a scratch repository, with `aware.py score` returning fixed 🌿 and 📜 values, writes exactly those values into the commit message block (`git log --format=%B`).
- **E2E**: n/a: the scorer has no service or UI; the second integration run covers the commit chain from `aware.py` to the commit message.
