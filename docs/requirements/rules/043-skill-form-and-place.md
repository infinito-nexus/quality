# 043 - Form and Place of Skills

## User Story

As the maintainer of repositories that each bring their own agent skills, I want quality to check that every skill has the form of the open specification and lies at one place, so that any agent can load it and no installer overwrites or deletes the skill of another repository.

## Decisions (operator-confirmed 2026-12-29; do not re-litigate)

The operator picked shared skills that live in the repository of their domain (decision dd9a303fda38db6f, 2026-12-27) and confirmed this requirement as proposed (decision 02b6808515853d79). In decision 5 the comparison by the longest prefix came after that and is a proposal of an agent.

1. **The open specification is the form**: `repo.skills.form` reads the frontmatter of each `skills/<name>/SKILL.md` as the [specification][spec] says. `name` has 1 to 64 characters, only `a-z`, `0-9` and single hyphens inside, and equals its folder. `description` has 1 to 1024 characters, `compatibility` 1 to 500 where it is there. Rejected: a form of our own, since other agents then load our skills only by chance.
2. **A short body**: the file has at most 500 lines, as for code (`clean.file-lines`); more goes into a file beside it. Whether that file lies in `references/`, in `assets/` or directly beside `SKILL.md` is free, since the specification allows any file and our skills use all three. Rejected: the folders as a duty, since every skill would move for no gain.
3. **One source**: `repo.skills.place` reports a tracked file below `.claude/skills/`, `.agents/skills/` or `.codex/skills/`. Those are places of installation. A tracked link that leads into `skills/` of the same repository is none. A tracked `.claude`, `.agents` or `.codex` that is itself a link to a folder with other skills is reported once, since an agent finds those skills through it. Rejected: the install folder as the source, since each agent looks into another one.
4. **One prefix per repository**: the repository names the prefix of its skills in `.quality/skills.yml`, and each folder below `skills/` starts with it. The prefix is a condition, not a matter of taste: the installer of quality removes each installed folder with its prefix that its own checkout does not hold, so two repositories with one prefix delete each other's skills. Rejected: a folder per repository below the install folder, since agents read one level only.
5. **No list of all prefixes here**: whether two repositories use one prefix shows only where all of them are known, and that is for the repository `skills`. No such list exists yet, and nothing here needs one: quality checks one repository and sends no request. A prefix may begin with the one of another repository. A skill then belongs to the longest prefix that fits its name, so `kvb-quality-check` is one of this repository although `skills` uses `kvb-`, and an installer for `kvb-` has to leave the folders of `kvb-quality-` alone. The installer of this repository touches only names with `kvb-quality-`, the longest prefix in use.
6. **The rule judges the form, not the text**: whether a skill does what its description says, or asks an agent for something dangerous, needs a reader. The lens of the review gets that question; it is no part of this requirement.
7. **Each repository installs its own skills**: this keeps decision 3 of [requirement 003](../audit/003-analysis-skills-in-quality.md). Another installer may start it and pin its version, but copies no files.
8. **Off without skills**: a repository without `skills/*/SKILL.md` and without a tracked file in an install folder gets no finding and needs no setting. That holds too where a folder below `skills/` lies there without the file: a `skills/` of another kind is no fault, and only beside a skill does such a folder look like one that lost its page.

[spec]: https://agentskills.io/specification

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 043, all proposals"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔍 A · Rules"]
        A1["🧾 repo.skills.form"] --> A2["📁 repo.skills.place and the prefix"]
        A2 --> A3{"🧪 Each criterion has a pair?"}
        A3 -- "🔴 no: fix" --> A1
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["🔭 B · Trial"]
        B1["🗂️ Run on every repository with skills"] --> B2{"🚦 Hit in a skill that agents load today?"}
        B2 -- "🔴 yes: repair the skill or the rule" --> A1
        B2 -- "🟢 no" --> B3{"💬 Operator feedback?"}
        B3 -- "✏️ changes" --> A1
    end
    B3 -- "👍 fits" --> E1["🏁 Review, merge with operator OK, release"]
```

## Acceptance Criteria

### Form

- [x] A folder below `skills/` without `SKILL.md`, beside one that holds it (decision 8), and a `SKILL.md` without a closed YAML frontmatter, is reported: `test_a_skill_folder_holds_a_page_with_a_closed_frontmatter`.
- [x] A `name` that is missing, differs from its folder, is longer than 64 characters or holds an upper case letter, `--` or a hyphen at an end is reported at its line: `test_a_name_has_the_form_of_the_specification_and_is_the_one_of_its_folder`, `test_a_name_that_breaks_the_form_is_reported_also_where_its_folder_has_the_same`, `test_a_name_of_64_characters_is_none_too_many`.
- [x] A `description` that is missing, empty or longer than 1024 characters is reported, and so is a `compatibility` that is empty or longer than 500: `test_the_texts_of_a_frontmatter_are_there_and_not_too_long`.
- [x] A `SKILL.md` of 501 lines is reported, one of 500 is not: `test_a_page_holds_at_most_500_lines`.
- [x] A frontmatter with a tag, an alias bomb or nesting beyond the limits of requirement 036 ends as a finding and never runs code: `test_a_hostile_frontmatter_ends_as_one_finding`, `test_a_tag_that_names_code_runs_nothing`.

### Place

- [x] A tracked file below each of the three install folders is reported; a tracked link into `skills/` is not: `test_a_file_where_skills_are_installed_is_reported_and_a_link_to_the_source_is_not`.
- [x] A tracked link in place of the folder above an install folder is reported when it leads to tracked skills other than those of `skills/`: `test_a_link_in_place_of_the_folder_above_is_reported_unless_it_leads_to_the_source`.
- [x] A skill folder whose name does not start with the prefix of `.quality/skills.yml` is reported: `test_a_skill_folder_outside_the_prefix_is_reported`.
- [x] A repository with skills and without that prefix gets one finding that shows the lines to add: `test_skills_without_a_prefix_get_one_finding_that_shows_the_line_to_add`, `test_the_line_a_finding_shows_ends_it`.
- [x] A repository without skills gets no finding: `test_a_repository_without_skills_gets_no_finding`.

### Trial

- [x] On core, `skills`, `linux-image-manager` and this repository every finding is read, and each one is repaired or named with its reason. Read on 2026-12-28 with `quality check --all --rule repo.skills.form --rule repo.skills.place`, on core once more on 2026-12-30:
  - This repository: no finding, held by `test_the_skills_of_this_repository_are_clean_under_both_rules`.
  - `linux-image-manager` at `5228c88`: five skills, one finding, no prefix. The file belongs to that repository, and the line the finding shows, `prefix: lim-`, ends it.
  - `skills` at `eff9521`: 103 skills, one finding, no prefix. The line it shows, `prefix: kvb-`, ends it there. `kvb-quality-` of this repository begins with it and stays, since it is the longer one (decision 5). At `db63aad` the line is still missing.
  - Core at `3d5c729d`: no finding, since its 50 skills lie in `agents/skills/`, where neither rule looks (decision 1). A copy of them in `skills/` gets no finding of `repo.skills.form` and one of `repo.skills.place`, the missing `prefix: i8-`.

### Tests

- Unit: every criterion of Form and Place on small repositories, one that is reported and one that is not.
- Integration: `quality check --all` and `--staged` on a repository with two skills, one of them wrong.
- E2E: n/a: the rules read files only, and no service has a part in them.
