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
6. **The base is a name** (proposed by an agent on 2026-12-24, not confirmed yet): the ref `make rendered` compares with only selects a commit for `git archive`. It reaches the recipe in the environment, so no shell reads it as a command, and the default is the nearest release tag, a `v` and three numbers, whose tag object, if it has one, bears the same name. Since anyone whose history is fetched can set such a tag too, the output names the ref and its commit. Rejected: the newest release GitHub names, which needs network and a token.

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

- [x] Each `ux.*` rule of decision 3 reports its synthetic hit and stays silent on its control.
- [x] A change outside the scope of decision 2 prints `✨ UX: –`.

### Lens and score

- [x] `kvb-quality-review` runs a `ux` lens on a change inside the scope and records its findings like the other lenses.
- [x] `score.py … --ux 90 --message-block` prints `✨ UX: 90 %` and multiplies it into 🏆 as 🏛️ is.
- [x] A ✨ value that includes lens findings prints with `~`.

### Rendered check

- [x] An E2E or release run stores screenshots before and after, the axe-core report and the layout metrics, and the release score shows ✨.
- [x] `test_the_base_of_the_rendered_check_is_a_name_and_no_command`: a tag whose name holds a quote is skipped by default and is only a ref when given by hand; the output names the base and its commit.
- [x] `test_a_history_without_a_release_names_the_missing_base`: without a release tag, or with one whose tag object bears another name, the target stops with exit 2 and says what it needs.

### Tests

- **Unit**: one synthetic hit and one control per `ux.*` rule; goldens for `--ux` with and without `~`; negative control: a missing `aria-label` on an icon-only button without a finding fails.
- **Integration**: `quality check --staged --rule ux.*` on a scratch repository with one hit per rule reports exactly those hits.
- **E2E**: a rendered check of one sample page with a deliberately uneven toolbar reports the height difference and an axe violation.
