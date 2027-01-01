# Form of the changelog

These rules judge `CHANGELOG.md` at the root of a repository and its archive in `docs/changelog/` ([requirement 046](../requirements/rules/046-changelog-form.md)). They hold from quality 2.0.0 on, for the same repositories as the [rules of the README](readme-form.md), and a repository without a changelog hears nothing. The numbers and the groups lie in [`rules/convention.yml`](../../rules/convention.yml).

## Start

`.quality/changelog.yml` names the first release in the new form. Older entries keep their form and never get a finding:

```yaml
from: 2.0.0
```

| Rule | Reported, for example | Better |
| --- | --- | --- |
| `convention.changelog-start` | a changelog without that file | the line the finding shows, such as `from: 1.4.3` |
| `convention.changelog-start-raised` | `from: 2.0.0` becomes `from: 2.2.0` although 2.1.0 was judged | `from` stays, and the entry of 2.1.0 is repaired |

## Entry

An entry in the new form:

```text
## [2.1.0] - 2027-01-10

The mill now reads cards, so you never type a sum twice.

✨ Added:

- Mill: reads a card

📦 Version jumps:

- Nextcloud: 31.0.2 → 32.0.1

👥 Contributors:

- [Ada Lovelace](https://ada.example.org): mill
```

| Rule | Reported, for example | Better |
| --- | --- | --- |
| `convention.changelog-sentence` | the entry starts with `Added:` or with two sentences | one sentence that says what the release means for the reader |
| `convention.changelog-group-form` | `Added:`, `✨ Added` without the colon, `### ✨ Added` or `🎁 Gifts:` | `✨ Added:` as a plain line |
| `convention.changelog-group-doubled` | `✨ Added:` twice in one entry | one group with the points of both |
| `convention.changelog-group-empty` | `🐛 Fixed:` without a point | no such line |
| `convention.changelog-group-order` | 🐛 Fixed in front of ✨ Added | ⚠️ Breaking, ✨ Added, 🔧 Changed, 🐛 Fixed, 🔒 Security, 🗑️ Removed, 📦 Version jumps, ⬆️ Upgrade notes, 👥 Contributors |
| `convention.changelog-points` | 26 points; those below 📦 and 👥 do not count | the 25 most important ones, all of them in `docs/changelog/details/2.1.0.md` |
| `convention.changelog-jump` | `- Nextcloud: 32.0.1` or `- Update Nextcloud to 32.0.1` below 📦 | `- Nextcloud: 31.0.2 → 32.0.1` |
| `convention.changelog-details-link` | `docs/changelog/details/2.1.0.md` is there, but the entry does not link it | its full address at the tag, or the address of the folder `docs/changelog` and the name `2.1.0.md` |
| `convention.changelog-details-lost` | a link to `docs/changelog/details/2.1.0.md`, which is missing | the page, or no link |

## People

| Rule | Reported, for example | Better |
| --- | --- | --- |
| `convention.changelog-people` | an entry without `👥 Contributors:` | that group with one point per person |
| `convention.changelog-person-link` | `- Ada Lovelace` below 👥 | `- [Ada Lovelace](https://ada.example.org): mill` |

## Archive

| Rule | Reported, for example | Better |
| --- | --- | --- |
| `convention.changelog-length` | an eighth release in `CHANGELOG.md` | `pkgmgr release` moves it to `docs/changelog/001.004.000-2026-11-30.md` |
| `convention.changelog-release-lost` | the entry of 1.4.0 is cut from `CHANGELOG.md`, or its file is deleted, and it stands in the other place neither | the entry or the file comes back |
| `convention.changelog-archive-list` | a file of `docs/changelog/` that the last list of `CHANGELOG.md` does not name, or names twice | `- [001.004.000-2026-11-30.md](docs/changelog/001.004.000-2026-11-30.md)` below a last heading |

A page below `docs/changelog/details/` is no archived release, neither here nor for `convention.package-changelog`. Both folders may hold any number of files, `clean.folder-items` leaves them out.
