# 045 - Form of the README

## User Story

As somebody who opens one of our repositories for the first time, I want its README to welcome me with a picture, one clear sentence, a diagram and little text, so that I know within a minute what it is, whether I need it and how I start.

## Decisions

All decisions are the operator's of 2026-12-28 (do not re-litigate): 1 to 4 picked on cards of their own, the others confirmed with the whole requirement (886b8d34135963d6), which replaced the first idea of a hint for old READMEs by decisions 5 and 6. The second half of decision 5, on a machine with a newer quality, is a proposal of an agent.

1. **The model is the README of [walle][walle]** (7ffd6f0c8fa5acc7). Three layouts are allowed: the centred one of walle, a wide banner on top, and a short form for small repositories. quality does not ask which one a repository uses.
2. **Eleven points are checked** (4ec5ad2733a3dd8f): a real picture, a diagram, one sentence below the name, an emoji in front of each big heading, a fixed order of sections, a short quick start, a table or list, no long paragraph, the licence, the author and few badges.
3. **Relevant badges are required** (7ffd6f0c8fa5acc7), and at most four stand on top (4ec5ad2733a3dd8f). Badges for donations get a section of their own.
4. **At most 150 lines and 8,000 characters** (c414f0914ffc62a3). Both hold, since some READMEs have few but huge lines. On 2026-12-28, 6 of 14 measured ones kept both.
5. **It holds from the update on**: a repository is judged as soon as it updates quality to the release that brings these rules, and that release is a major one, 2.0.0. There is no hint and no switch. Where a machine has a newer quality than the one the workflows of a repository call, the rules stay silent there, so a commit is never stopped by a rule its own pull request does not know.
6. **Who is not ready keeps the older release pinned**: each repository calls quality by the commit of one release, never by a branch or an open range. The pull request that updates to 2.0.0 also holds the rebuilt README. Rejected: a date from which all are red, since one busy week would then block every repository.
7. **The emoji names the section**, so a heading may be worded freely and in any language: 👋 what it is, 🚀 quick start, ⚙️ how it works, 📚 more, 👥 author, 📄 licence. Rejected: fixed words, since "What is walle?" reads better than "Description".
8. **Relevant means the repository has the thing**: 📄 licence always, 🧪 the state of the tests with a workflow that tests the default branch, 🏷️ the newest release with a changelog, 📦 the package with one that is published. These are the four. Rejected: a free choice, since a check could then not say what is missing.
9. **Only the README at the root is judged.** The READMEs of roles and folders are documentation for people who are already inside. The READMEs of roles get a requirement of their own; the operator picked their form (d39c52286ce28732) and their checks (fbfaed93ee9e4a76) on the same day.
10. **Long text moves, it does not vanish**: what a README loses goes into `docs/` and stays reachable from its section 📚. A second reader compares old and new.

[walle]: https://github.com/kevinveenbirkenbach/walle

## How it looks

```text
              [ picture ]
               # Name
     **One sentence: what it does for you.**
     [licence] [tests] [release] [package]

## 👋 What is Name?          2 to 4 sentences, then a list or table
## 🚀 Quick start            at most three commands
## ⚙️ How does it work?      one diagram, one sentence below it
## (own sections)            each with its own emoji
## 📚 More                   a table with links into docs/
## 👥 Author                 name with a link to the website
## 📄 Licence                name of the licence with a link to the file
```

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 045"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes, after release 18" --> A1
    subgraph A["📏 A · Rules"]
        A1["🧩 Eleven points and two limits"] --> A2{"🧪 Each criterion has a pair?"}
        A2 -- "🔴 no: fix" --> A1
    end
    A2 -- "🟢 yes" --> B1
    subgraph B["🖼️ B · quality first"]
        B1["🎨 Picture from Design, README rebuilt"] --> B2{"💬 Operator likes the page?"}
        B2 -- "✏️ changes" --> B1
    end
    B2 -- "👍 fits" --> C1
    subgraph C["📦 C · All others"]
        C1["🚚 One repository after another"] --> C2{"👀 Second reader: nothing lost?"}
        C2 -- "🔴 lost: repair" --> C1
    end
    C2 -- "🟢 complete" --> E1["🏁 Update to 2.0.0 in the same pull request, merge with operator OK"]
```

## Acceptance Criteria

Each rule stands with an example in [docs/rules/readme-form.md](../../rules/readme-form.md).

### Welcome

- [x] A README without a picture is reported. A badge, a picture without alt text, one from another host and one whose file is missing do not count.
- [x] A picture through the full `https://` address of the same repository counts, because PyPI shows no relative one.
- [x] A README is reported whose name is not followed by exactly one sentence before the first section; pictures, badges and link buttons may stand around it.
- [x] A README without a Mermaid diagram is reported, and so is a diagram with more than ten boxes.

### Sections

- [x] A heading of the second level without an emoji at its start is reported at its line.
- [x] Each of the sections 👋 🚀 ⚙️ 📚 👥 📄 that is missing, doubled or out of order is reported. An own section with its own emoji between 👋 and 👥 is not.
- [x] A quick start with more than three commands is reported. `quick_start` in `.quality/readme.yml` switches the section off with a reason; an empty reason is reported.
- [x] A licence section without a link to the licence file is reported, and so is one that names another licence than the file.
- [x] An author section without a name that links to an `https://` address is reported.

### Calm

- [x] A README of 151 lines or of 8,001 characters is reported, one of 150 lines and 8,000 characters is not.
- [x] A paragraph or list item of 401 visible characters is reported. The address of a link, code and tables do not count.
- [x] A README without any table or list is reported.
- [x] Five badges on top are reported, and so is a donation badge there.
- [x] Each badge of decision 8 that is missing although the repository has the thing is reported by its name; a repository without that thing hears nothing.

### Update

- [x] A repository whose workflow calls 2.0.0 or newer gets every open point as a finding, and a change that leaves the README alone gets them too, as soon as it raises that call.
- [x] A repository whose workflow calls an older release gets none of these findings from a newer quality on the same machine; one without such a workflow gets them.
- [x] A README in any folder below the root gets no finding of this requirement.
- [ ] The changelog of 2.0.0 names these rules under ⚠️ Breaking and says how to keep the older release pinned.
- [x] Every number of this requirement lies in `rules/convention.yml`, and the documentation names each rule with one example.

### Rollout

- [ ] The README of quality keeps both limits, its present 500 lines are found in `docs/`, and a second reader names nothing that got lost. Open: the README has 113 lines and about 5,000 characters, and a comparison of both texts finds each old line in `docs/` but the title, the address of the project and the mail address of the author; the second reader is missing.
- [ ] The overview of all roles leaves the README of core and stands as an `.rst` page in its documentation, at the place Design gives it.
- [ ] Every public repository that quality checks calls 2.0.0 with a rebuilt README, or has an open issue that says what it lacks, such as a picture.

### Tests

- Unit: every criterion of Welcome, Sections and Calm on a small README, one that is reported and one that is not; a complete README in each of the three layouts passes.
- Integration: `quality check --all`, `--staged` and `--base` on a repository before, during and after the update to 2.0.0.
- E2E: n/a: the rules read files only; whether a page looks good, the operator says at the checkpoint of phase B.
