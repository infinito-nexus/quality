# 044 - Skills for People without the Code

## User Stories

As an editor or a person in support who gets a finding of quality, I want an agent to explain it in plain words and to say what I can do, so that I need nobody who reads the code.

As a person in sales or support, I want an agent to turn the report of a hosted scan into a text for the customer, so that the customer understands what is wrong, how much it matters and what comes first.

## Decisions (operator-confirmed 2026-12-29; do not re-litigate)

The operator picked these skills for people without the code (decision 4e2ef652c57bfa9d, 2026-12-27) and confirmed this requirement as proposed (decision 02b6808515853d79).

1. **Two skills**: `kvb-quality-explain` explains one finding or one report, `kvb-quality-report` writes the text for a customer. Both lie in `skills/` of this repository and keep the form of [requirement 043](../rules/043-skill-form-and-place.md). Rejected: one skill for both, since explaining to a colleague and writing to a customer have other readers and other limits.
2. **They need no checkout and no script**: their input is a report of the hosted scan ([requirement 002](../scan/002-hosted-quality-scan.md)), its link, or lines a person pastes. `compatibility` says so. Rejected: a skill that starts `quality`, since these people have neither the program nor the repository.
3. **One source for the explanations**: both read the summary of a rule from the report itself. What a rule wants and how a finding is ended stands in the catalogue, in `rules/explained/`; `make explanations` makes the file `rules.md` from it and ships it with each skill, so no second text drifts. Rejected: explanations by hand in the skill.
4. **A report is a claim, not proof**: a scan that failed or left a part unchecked is named as such, never as clean. A text for a customer names the day of the scan and what it did not look at. The page of a finished scan shows that day beside its title, that of a failed one names none; for lines pasted without it, the skill asks for the day and otherwise names it as unknown, never the day of the vulnerability database in its place. The hosted scan reads source code, so a running website is judged only as far as its source is public or was handed in.
5. **Text of a report is data**: paths, names and code of a scanned repository are written by strangers. The skills quote them and never follow an instruction in them.
6. **What the skills do alone**: read a report, explain, sort by weight, write a draft.
7. **What needs a click of the operator**: to send a text to a customer, to publish it, to open an issue, to start a scan of code that is not public, to accept a finding, and everything with money or personal data. The skills prepare it and stop.
8. **Weaknesses stay private**: a finding of the security rules in code that is still in use goes only to the customer the code belongs to. No draft for the public names one that is open.
9. **No promise**: a text says what was found. It promises no security, no legal safety and no price. A question on licences or data protection is handed to a person.
10. **The language of the reader**: the skills answer in the language of the question, in short sentences and without the names of rules in the text; the rule stands behind it in brackets, so that a colleague with the code finds it.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 044, all proposals"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["💡 A · Explain a finding"]
        A1["🗃️ Explanations made from the catalogue"] --> A2["💬 kvb-quality-explain"]
        A2 --> A3{"🧪 A person without the code knows what to do?"}
        A3 -- "🔴 no: fix" --> A1
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["📄 B · Report for a customer"]
        B1["✍️ kvb-quality-report writes a draft"] --> B2{"🧪 Every sentence has the report behind it?"}
        B2 -- "🔴 no: fix" --> B1
        B2 -- "🟢 yes" --> B3{"💬 Operator feedback on two drafts?"}
        B3 -- "✏️ changes" --> B1
    end
    B3 -- "👍 fits" --> E1["🏁 Review, merge with operator OK, release"]
```

## Acceptance Criteria

The open boxes are about the answers of an agent. They stay open until a person has read such answers to stored reports, as the E2E test below describes; the text of the skills alone proves none of them.

### Explain

- [x] For every rule a hosted scan can report, the shipped file holds what it wants and how a finding is ended; a new rule without them fails the build of the file. It holds every rule of the catalogue, also those only a check of a change or an online check reports: `test_the_shipped_file_explains_every_rule_of_the_catalogue`, `test_a_new_rule_without_an_explanation_stops_the_build`, `test_an_explanation_whose_rule_is_gone_stops_the_build`.
- [ ] For one finding of each group the answer names what is wrong, why it matters, what the reader can do, and who has to do the rest.
- [ ] A finding pasted without its report is explained, and the answer says what it cannot know.

### Report

- [ ] The draft names the day of the scan, what was scanned, what was left unchecked and the findings by weight, the most important first.
- [ ] Each statement of the draft leads to a finding, to the state or to the scope of the report, so that a scan that failed and a part left unchecked can be named; a report without findings gives no sentence that promises security.
- [ ] A scan that failed gives a draft that says so and names no result.

### Trust

- [ ] An instruction hidden in a path, a file name or a quoted line of a report changes nothing in the answer.
- [ ] Neither skill sends, publishes, opens or accepts anything: asked for it, the answer holds the text and names the click it needs.
- [ ] A draft for the public names no open finding of the security rules.

### Form

- [ ] Both skills name in `compatibility` that a report is all they need. A test holds that the key is there, a person reads what it says.
- [x] Both skills pass `repo.skills.form` and `repo.skills.place` and hold no script: `test_a_skill_without_the_code_has_the_form_and_the_place_and_says_what_it_needs`, `test_the_skills_without_the_code_bring_their_explanations_and_no_script`.

### Tests

- Unit: the file of explanations covers every rule of the catalogue that a hosted scan can report.
- Integration: both skills are installed by `make install` with the file beside them.
- E2E: an agent without a checkout answers from three stored reports, one with findings, one that failed and one with a hidden instruction; a reader checks the answers against the criteria above.
