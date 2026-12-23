# 031 - The repository's own linter settings

## User Story

An agent pushes a change and waits half an hour, only to learn that a linter wanted two nested `with` lines joined into one. A linter is a small program that finds such slips in a second, and quality carries exactly this one on board, yet nobody asked it before the commit with the settings the repository chose for itself. From now on quality asks it first, so whatever the linter can say in a second is said before the commit and no longer after the push.

As a maintainer of a Python repository with its own ruff settings, I want `quality check` to report on the lines I change what my own ruff run would report on them, so that no pipeline fails over a linter finding nobody saw coming.

## Decisions (operator order of 2026-12-22, relayed by Main 2.0; do not re-litigate)

1. **New rule `convention.own-ruff`**, severity medium, for Python files; notebooks and ruff's check of `pyproject.toml` itself (RUF200) stay out. A repository holds settings when a `.ruff.toml`, a `ruff.toml` or a `pyproject.toml` with a `[tool.ruff]` table lies in a file's folder or above it; the closest folder wins and the names win in this order, as in ruff itself. Without settings the rule says nothing. `.quality/conventions.yml` switches it off like every `convention.*` rule.
2. **The bundled ruff, the repository's settings**: the ruff quality ships runs once more, with the closest settings file and nothing beside it: rule selection, `per-file-ignores`, `exclude`, `include`, `noqa` comments and nested settings files count as the repository wrote them. Rejected: a baseline of quality's own for repositories without settings, and any automatic fix.
3. **Only changed lines**: under `--staged` and `--base` a finding counts when the change adds a line of the range ruff names, such as the inner of two nested `with` lines, and the differential gate drops what the base side reports under the base's own settings. `--all` lists every finding.
4. **ruff's code is the value**: the finding stands on the line ruff names and prints `(value SIM117)`; ruff's message stays unprinted, like every tool message. A `noqa` or a `nocheck: convention.own-ruff -- <reason>` waives it.
5. **No finding twice**: where a catalogue rule reports the same problem on the same line, the repository's finding is left out, also when a waiver clears the catalogue finding. It is left out after the differential gate, which needs both sides whole. The ruff codes a catalogue rule binds are read from the catalogue; `same_as` of the rule names the codes a catalogue rule finds through another tool, such as C901 through `clean.complexity`.
6. **The settings are untrusted**, so ruff gets a tree of its own that holds the governed files, their settings file, those of the folders above, which may exclude it, the files these extend and empty stand-ins for the other Python files and for links. Refused before ruff starts, each with its reason: an `extend`, `src` or `namespace-packages` that leaves the repository, is absolute, holds `~` or `$` or a pattern that matches `..`, an `extend` that names a link, no file or itself, a settings file that is a link, larger than 128 KiB or no TOML 1.0, and a pattern that means something else in the temporary folder: an absolute one, one over `..`, one with an escape or more than 16 choices, more than 16 KiB of them, or one such as `*tmp*.py`, which would drop every file for the folder's name. ruff runs without cache, without fixes and without ignore files, with at most 2 GiB of memory and 128 MiB of output, and the settings files of one check share one time limit for reading and one for the runs; executable files keep the bit git records; the settings file is never the one of the working directory, so `fix`, `output-format` and `force-exclude` in it change nothing.
7. **A refusal is `not_covered`, never a pass**: refused settings, a `required-version` the bundled ruff does not meet, a setting or rule it does not know, every other configuration error of ruff, a run that does not finish within these limits and settings that lie above the temporary folder leave their files uncovered, on the base side too, where the report then says that their old findings count as new; on the checked side it says `not_covered: convention.own-ruff: <settings file>: <reason>`. The reason never quotes a file. A fault of quality or of the machine, such as a full disk or a ruff that does not start, stops the check with exit 2 as for every tool. As for every rule, `not_covered` leaves the exit code to the findings.
8. **ruff only**: eslint, pylint and prettier run code from the repository's settings, so no such linter ever runs with the settings of a checked repository.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 031"] --> P2{"✅ Order clear?"}
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔍 A · Rule"]
        A1["🧩 own-ruff adapter and settings check"] --> A2["🧨 Ten hostile settings files"]
        A2 --> A3{"🧪 Unit and integration tests green?"}
        A3 -- "🔴 no: fix" --> A1
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["🌍 B · Real repositories"]
        B1["🔎 Findings on quality, core and package-manager"] --> B2{"💬 Operator feedback on the findings?"}
        B2 -- "✏️ changes" --> A1
    end
    B2 -- "👍 fits" --> D1["🏁 Review, merge by the operator, release"]
```

## Acceptance Criteria

### Rule

- [x] With `select = ["SIM"]` in `ruff.toml`, `.ruff.toml` or `[tool.ruff.lint]` of `pyproject.toml`, a staged second `with` inside a first yields one `convention.own-ruff` finding with the value `SIM117`.
- [x] The same change in a repository without ruff settings yields none, and an old nested `with` the change does not touch yields none.
- [x] `per-file-ignores`, `exclude`, `include`, a `noqa` comment and a nested settings file act as in the repository's own ruff run, also a nested one in a folder the outer one excludes.
- [x] An unused import under `select = ["F401"]` yields `coding.unused-import` alone, and a too complex function under `select = ["C901"]` yields `clean.complexity` alone.

### Untrusted settings

- [x] An `extend` to an absolute path, over `..`, through a link, with `~` or with `$` opens no file outside the repository and is `not_covered` with its reason.
- [x] Settings that make ruff take more memory than its limit end that run alone: the reason is named and the other rules report.
- [x] `fix`, `fix-only`, `cache-dir` and `output-format` in the settings write no file and change no output.
- [x] A `required-version` the bundled ruff does not meet, an unknown setting, an unknown rule and a file that is no TOML are each `not_covered` with their reason, and the check goes on.

### Real repositories

- [x] The pull request lists the findings on quality, core and package-manager with a sentence on each kind.

### Tests

- Unit: the closest settings file, the limits of a run, the refusal of each unsafe setting, the reasons read from ruff's error, the findings left out.
- Integration: `tests/integration/hardening/test_own_ruff.py`, one hit and one clean case per point, the hostile settings files as fixtures, the executable bit.
- E2E: n/a: no service or user interface changes.
