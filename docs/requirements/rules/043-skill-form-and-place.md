# 043 - Form and Place of Skills

## User Story

As the maintainer of repositories that each bring their own agent skills, I want quality to check that every skill has the form of the open specification and lies at one place, so that any agent can load it and no installer overwrites or deletes the skill of another repository.

## Decisions

The operator picked shared skills that live in the repository of their domain (decision dd9a303fda38db6f, 2026-12-27). Everything below is a proposal of an agent and open until the operator confirms it.

1. **The open specification is the form**: `repo.skills.form` reads the frontmatter of each `skills/<name>/SKILL.md` as the [specification][spec] says. `name` has 1 to 64 characters, only `a-z`, `0-9` and single hyphens inside, and equals its folder. `description` has 1 to 1024 characters, `compatibility` 1 to 500 where it is there. Rejected: a form of our own, since other agents then load our skills only by chance.
2. **A short body**: the file has at most 500 lines, as for code (`clean.file-lines`); more goes into a file beside it. Whether that file lies in `references/`, in `assets/` or directly beside `SKILL.md` is free, since the specification allows any file and our skills use all three. Rejected: the folders as a duty, since every skill would move for no gain.
3. **One source**: `repo.skills.place` reports a tracked file below `.claude/skills/`, `.agents/skills/` or `.codex/skills/`. Those are places of installation. A tracked link that leads into `skills/` of the same repository is none. Rejected: the install folder as the source, since each agent looks into another one.
4. **One prefix per repository**: the repository names the prefix of its skills in `.quality/skills.yml`, and each folder below `skills/` starts with it. The prefix is a condition, not a matter of taste: the installer of quality removes each installed folder with its prefix that its own checkout does not hold, so two repositories with one prefix delete each other's skills. Rejected: a folder per repository below the install folder, since agents read one level only.
5. **No list of all prefixes here**: whether two repositories use one prefix shows only where all of them are known. The repository `skills` holds that list and refuses a second use. quality checks one repository and sends no request.
6. **The rule judges the form, not the text**: whether a skill does what its description says, or asks an agent for something dangerous, needs a reader. The lens of the review gets that question; it is no part of this requirement.
7. **Each repository installs its own skills**: this keeps decision 3 of [requirement 003](../audit/003-analysis-skills-in-quality.md). Another installer may start it and pin its version, but copies no files.
8. **Off without skills**: a repository without `skills/*/SKILL.md` and without a tracked file in an install folder gets no finding and needs no setting.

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

- [ ] A folder below `skills/` without `SKILL.md`, and a `SKILL.md` without a closed YAML frontmatter, is reported.
- [ ] A `name` that is missing, differs from its folder, is longer than 64 characters or holds an upper case letter, `--` or a hyphen at an end is reported at its line.
- [ ] A `description` that is missing, empty or longer than 1024 characters is reported, and so is a `compatibility` that is empty or longer than 500.
- [ ] A `SKILL.md` of 501 lines is reported, one of 500 is not.
- [ ] A frontmatter with a tag, an alias bomb or nesting beyond the limits of requirement 036 ends as a finding and never runs code.

### Place

- [ ] A tracked file below each of the three install folders is reported; a tracked link into `skills/` is not.
- [ ] A skill folder whose name does not start with the prefix of `.quality/skills.yml` is reported.
- [ ] A repository with skills and without that prefix gets one finding that shows the lines to add.
- [ ] A repository without skills gets no finding.

### Trial

- [ ] On core, `skills`, `linux-image-manager` and this repository every finding is read, and each one is repaired or named with its reason.

### Tests

- Unit: every criterion of Form and Place on small repositories, one that is reported and one that is not.
- Integration: `quality check --all` and `--staged` on a repository with two skills, one of them wrong.
- E2E: n/a: the rules read files only, and no service has a part in them.
