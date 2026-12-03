# 023 - UX Score

## User Story

As the operator, I want each commit that touches a UI or user-facing output to get a ✨ UX score, so that design drift (text where an icon serves, uneven control heights, missing tooltips, misleading messages) is caught per commit.

## Decisions (operator-confirmed 2026-12-03; do not re-litigate)

1. **UX apart from architecture**: architecture keeps SPOT, DRY, SRP and coupling; UX covers interface and interaction quality.
2. **Scope**: UI files (templates, CSS, page JavaScript) and the user-facing text of CLIs, hooks and skills (errors, help, prompts), which is developer UX. Any other change shows `✨ UX: –`.
3. **Layered**:
   - per commit, a static rule family `ux.*` on the diff: raw px sizes or colours outside design tokens, an icon-only control without `aria-label` or tooltip, newly added visible text where a symbol serves, a button without hover and `focus-visible` states, a control height off the shared `--control-h`, and a CLI message rule: an error names its real cause and the next step;
   - per commit, an LLM UX lens in `kvb-quality-review`: Nielsen's heuristics plus the operator's design rules (symbols over text, hints in tooltips, one control height, minimal text);
   - at E2E or release time, a rendered check: screenshots before and after, axe-core accessibility and layout metrics (equal heights per toolbar, overlaps); it feeds the release score, not the commit.

   Rejected: static rules only, which miss judgement; a rendered check on every commit, which costs minutes per commit.
4. **Weight like architecture**: ✨ multiplies into 🏆 as 🏛️ does; a value that includes lens findings carries `~`.
5. **Origin example**: a hook message "commit reads the working tree" for a piped `git commit`, whose real cause was the pipe, is the kind of finding the CLI message rule catches.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 023"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["📏 A · Static ux.* rules"]
        A1["🧩 ux.* catalogue entries"] --> A2{"🧪 Hit and control per rule green?"}
        A2 -- "🔴 no: fix" --> A1
    end
    A2 -- "🟢 yes" --> B1
    subgraph B["🧠 B · UX lens and score"]
        B1["🔍 UX lens in kvb-quality-review"] --> B2["✨ score.py --ux, weighted like 🏛️"]
        B2 --> B3{"🧪 Goldens green?"}
        B3 -- "🔴 no: fix" --> B1
        B3 -- "🟢 yes" --> BF{"💬 Operator feedback on sample findings?"}
        BF -- "✏️ changes" --> A1
    end
    BF -- "👍 fits" --> C1
    subgraph C["🖼️ C · Rendered check"]
        C1["📸 Screenshots, axe-core, layout metrics at E2E or release"] --> C2{"🧪 Release score shows ✨?"}
        C2 -- "🔴 no: fix" --> C1
        C2 -- "🟢 yes" --> CF{"💬 Operator feedback with screenshots?"}
        CF -- "✏️ changes" --> C1
    end
    CF -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, hand-over"]
```

## Acceptance Criteria

### Static rules

- [ ] Each `ux.*` rule of decision 3 reports its synthetic hit and stays silent on its control.
- [ ] A change outside the scope of decision 2 prints `✨ UX: –`.

### Lens and score

- [ ] `kvb-quality-review` runs a `ux` lens on a change inside the scope and records its findings like the other lenses.
- [ ] `score.py … --ux 90 --message-block` prints `✨ UX: 90 %` and multiplies it into 🏆 as 🏛️ is.
- [ ] A ✨ value that includes lens findings prints with `~`.

### Rendered check

- [ ] An E2E or release run stores screenshots before and after, the axe-core report and the layout metrics, and the release score shows ✨.

### Tests

- **Unit**: one synthetic hit and one control per `ux.*` rule; goldens for `--ux` with and without `~`; negative control: a missing `aria-label` on an icon-only button without a finding fails.
- **Integration**: `quality check --staged --rule ux.*` on a scratch repository with one hit per rule reports exactly those hits.
- **E2E**: a rendered check of one sample page with a deliberately uneven toolbar reports the height difference and an axe violation.
