# 046 - Form of the Changelog

## User Story

As somebody who decides whether to update, I want each release to start with one sentence and to show new things, repairs and people in the same short form everywhere, so that I see in seconds what it means for me and who made it.

## Decisions

All decisions are the operator's of 2026-12-28 (do not re-litigate): 1 to 3 picked on cards of their own, the others confirmed with the whole requirement (886b8d34135963d6), which replaced the first idea of a hint by decision 7. Decision 9 follows from his later denial of the release card of core 18.0.0 (43faf91041bf1ecb); that quality leaves the comparison to core is a proposal of an agent. How decision 5 names the page before the tag exists was found afterwards and is a proposal of an agent.

1. **One sentence, then groups with an emoji** (e0923baa0b660f38), in this order: ⚠️ Breaking, ✨ Added, 🔧 Changed, 🐛 Fixed, 🔒 Security, 🗑️ Removed, 📦 Version jumps, ⬆️ Upgrade notes, 👥 Contributors. A group without content is left out. At most 25 points stand in one release, the rest on a page of its own.
2. **The people are always named** (e0923baa0b660f38), each with a link to the own website or account.
3. **The newest 7 releases stand in `CHANGELOG.md`, each older one in a file of its own** (f26733ccd26e46f3), as core does it in `docs/changelog/`. Rejected: one endless file, and one file per major version.
4. **A group is a plain line that ends in a colon**, such as `✨ Added:`. `pkgmgr release` writes the same text into the git tag and the Debian and RPM changelogs, and git drops a line of a tag that starts with `#`. Rejected: headings, for that reason.
5. **The page for the rest is `docs/changelog/details/<version>.md`**: it holds every point, the entry shows the most important 25 and links there with the full address at the tag of the release. Version jumps never move there, see decision 9. That address answers only once the tag exists, so a test that asks every address looks up one of the own repository at the coming tag in the checkout instead; where no such test is ready, the entry links to the folder `docs/changelog` and names the file. Rejected: a relative link, since it breaks in the tag, in the packages and in the archive; and the archive file as this page, since the archive tool would take the newest release for an old one.
6. **Contributors and version jumps do not count as points**, since otherwise a release with many of them would have no room for its changes.
7. **It holds from the update on, for new entries**: a repository is judged as soon as it updates quality to 2.0.0, as in [requirement 045](045-readme-form.md), and one that is not ready keeps the older release pinned. Old entries keep their form: `.quality/changelog.yml` names in `from` the first release in the new form. Rejected: a rewrite of the history, since tags and packages hold the old text. The one exception are missing version jumps, which decision 9 adds to old entries of `CHANGELOG.md` and the archive; tags and packages keep their text.
8. **quality judges, pkgmgr writes**: the archive tool lies in core today and is bound to its names, and nothing runs it with a release, so core still holds 32 releases in one file. It moves into `pkgmgr release`, which archives in the same commit wherever `docs/changelog/` exists; a repository creates that folder when it takes the new form. `package-manager` gets a requirement of its own for that, and core then deletes its tool.
9. **Every version jump of every role stands in the entry itself**, one line each with the old and the new version, below 📦. A page of its own or a link is not enough. A script writes the list from the pins, nobody by hand. core compares each entry, old ones too, with its pins between the tags in a lint of its own, since the pins lie there, and adds what old entries lack; quality checks the form of the group. Rejected: the same comparison in quality a second time.

## How it looks

```text
## [1.11.0] - 2027-01-10

READMEs now welcome you: quality checks picture, diagram and length.

✨ Added:

- README: a missing picture or diagram is reported

🐛 Fixed:

- Audit: a folder with a space in its name is read

👥 Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): README, audit
```

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 046"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes, after release 18" --> A1
    subgraph A["📏 A · Rules in quality"]
        A1["🧩 Entry, people, archive"] --> A2{"🧪 Each criterion has a pair?"}
        A2 -- "🔴 no: fix" --> A1
    end
    A2 -- "🟢 yes" --> B1
    subgraph B["🛠️ B · Release tools"]
        B1["📦 pkgmgr archives, the changelog skill writes the form"] --> B2{"🔭 Trial release text in all four places?"}
        B2 -- "🔴 differs: fix" --> B1
        B2 -- "🟢 same" --> B3{"💬 Operator likes the entry?"}
        B3 -- "✏️ changes" --> B1
    end
    B3 -- "👍 fits" --> E1["🏁 Next release of quality uses it, then all others"]
```

## Acceptance Criteria

Each rule stands with an example in [docs/rules/changelog-form.md](../../rules/changelog-form.md).

### Entry

- [x] An entry whose first text is not exactly one sentence is reported.
- [x] A group that is unknown, without its emoji, doubled, empty or out of order is reported at its line.
- [x] An entry with 26 points is reported, one with 25 is not; the lines below 📦 and 👥 do not count.
- [x] A line below 📦 that does not name a role, its old and its new version is reported.
- [x] An entry whose release has a page below `docs/changelog/details/` links to it by its full address, or to the folder and names the file; a link to such a page that does not exist in the checkout is reported.

### People

- [x] An entry without 👥 Contributors is reported.
- [x] A person or project there without a link to an `https://` address is reported at its line.

### Archive

- [x] An eighth release in `CHANGELOG.md` is reported, with the command that moves it.
- [x] A release that stands neither in `CHANGELOG.md` nor in the archive although it stood in one of them before the change is reported. So an entry cut from `CHANGELOG.md` without a file in the archive counts as lost (decision of an agent, 2026-12-30).
- [x] `CHANGELOG.md` ends with a list of the archived releases that names each file once.
- [x] A page below `docs/changelog/details/` does not count as an archived release, neither here nor in `convention.package-changelog`.

### Update

- [x] Entries older than `from` get no finding, and `--staged`, `--base` and `--all` agree on that.
- [x] A repository with a changelog, quality 2.0.0 and no `.quality/changelog.yml` gets one finding that shows the line to add. One without a changelog hears nothing.
- [x] A repository whose workflow calls an older release gets none of these findings from a newer quality on the same machine.
- [x] A change that raises `from` past a release that was judged before is a finding.
- [x] The numbers 25 and 7 and the groups lie in `rules/convention.yml`.

### Release tools

- [ ] A release text of this form stands unchanged in `CHANGELOG.md`, in the git tag and, line by line, in the Debian and RPM changelogs, and the package tools of the oldest supported distributions read it.
- [ ] `pkgmgr release` moves the releases beyond the seventh in the same commit, where `docs/changelog/` exists.
- [ ] In core, `tests/lint/repository/documentation/test_changelog_version_jumps.py` fails with the lines to add for each version jump an entry leaves out, in the newest entry and in old ones, and those lines are the ones a script made from the pins.
- [ ] The skill `kvb-release-changelog` writes this form, and its text passes the rules without a change by hand.

### Tests

- Unit: every criterion of Entry, People, Archive and Update on a small changelog, one that is reported and one that is not.
- Integration: `quality check --base` on a repository that goes from seven to eight releases with and without the archive file; a trial release with `pkgmgr` in a scratch repository.
- E2E: n/a: only text files are read and written, and no service has a part in them.
