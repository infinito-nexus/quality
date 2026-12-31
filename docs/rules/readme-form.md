# Form of the README

These rules judge the `README.md` at the root of a repository, never one in a folder below it ([requirement 045](../requirements/rules/045-readme-form.md)). They hold from quality 2.0.0 on. A repository whose workflows call an older release hears nothing, even when a machine has a newer quality, and a repository without such a workflow is judged. All numbers, emojis and names lie in [`rules/convention.yml`](../../rules/convention.yml).

The change that raises the call to 2.0.0 gets every open point, also when it leaves the README alone. After that, `--staged` and `--base` report what a change adds, and `--all` reports everything.

## Welcome

| Rule | Reported, for example | Better |
| --- | --- | --- |
| `convention.readme-picture` | only badges, `![](docs/app.png)` without a text, a picture on another host or one whose file is missing | `![The app shows a map](docs/app.png)`, or its full address `https://raw.githubusercontent.com/<owner>/<name>/main/docs/app.png` |
| `convention.readme-sentence` | `It is fast. It is small.` below the name | `Finds the shortest way home before you have put on your shoes.` |
| `convention.readme-diagram` | no code block of the language `mermaid` | one `flowchart` with a sentence below it |
| `convention.readme-diagram-size` | a `flowchart` with 11 boxes; frames around a group and other kinds of diagrams are not counted | up to 10 boxes, the full picture in `docs/` |

## Sections

| Rule | Reported, for example | Better |
| --- | --- | --- |
| `convention.readme-heading-emoji` | `## Cards`, also `## :gear: Cards`, since only GitHub turns such a name into a picture | `## 🎛️ Cards` |
| `convention.readme-section-missing` | no heading of the second level starts with 👥 | `## 👥 Author`; the emoji names the section, the words are free |
| `convention.readme-section-doubled` | `## 📚 More` and `## 📚 Links` | one of them |
| `convention.readme-section-order` | 📚 in front of 🚀 | 👋 what it is, 🚀 quick start, ⚙️ how it works, 📚 more, 👥 author, 📄 licence; own sections may stand between them |
| `convention.readme-quick-start` | four lines in the `bash` block below 🚀 | up to three commands; a comment, the answer of a command and a line continued with `\` do not count |
| `convention.readme-quick-start-reason` | `quick_start:` without a text in `.quality/readme.yml` | `quick_start: a library that other programs load` |
| `convention.readme-licence-link` | `MIT` below 📄 | `[MIT](LICENSE)` |
| `convention.readme-licence-name` | `[MIT](LICENSE)` or `[GPL-2.0](LICENSE)` while `LICENSE` holds version 3 of the GPL | `[GPL-3.0](LICENSE)` |
| `convention.readme-author` | `Ada Lovelace` below 👥 | `[Ada Lovelace](https://ada.example.org)` |

A repository without a quick start, such as a library, leaves the section 🚀 out with a reason in `.quality/readme.yml`:

```yaml
quick_start: a library that other programs load
```

## Calm

| Rule | Reported, for example | Better |
| --- | --- | --- |
| `convention.readme-length` | 151 lines or 8,001 characters | at most 150 lines and 8,000 characters, the rest in `docs/` and linked from 📚 |
| `convention.readme-paragraph` | a paragraph or list item that shows 401 characters | at most 400; addresses of links, code and tables do not count |
| `convention.readme-list` | paragraphs only | a table or a list |
| `convention.readme-badge-count` | five badges above the first section | at most four |
| `convention.readme-badge-donation` | a badge or button that leads to Patreon above the first section | the same badge in a section of its own |
| `convention.readme-badge-missing` | no licence badge although a `LICENSE` is there | `[![Licence](https://img.shields.io/badge/licence-MIT-blue)](LICENSE)` |

A badge is only missed when the repository has the thing: 📄 the licence with a licence file, 🧪 the state of the tests with a workflow that tests the default branch, 🏷️ the newest release with a changelog, 📦 the package with a workflow that publishes one or an address on PyPI in `MIRRORS`.

## Stay on the older release

A repository that is not ready keeps the older release pinned, and none of these rules speaks there:

```yaml
uses: infinito-nexus/quality/.github/workflows/quality.yml@<commit> # v1.11.0
```

The release is read from the address, from the comment behind it or from a variable the same workflow sets. A call that names a branch, or a commit without such a comment, names no release, and the rules stay silent; the same holds for a clone of the project and for its address without a release. With several calls the oldest one decides.

A `README.md` that is only a link to another file is not read.
