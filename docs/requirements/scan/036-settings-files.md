# 036 - Settings Files

Proposal: nobody has confirmed the decisions of the agent below.

## User Story

A repository tells quality what it wants with `.qualityignore.yml` and the files below `.quality/`. Today some broken files among them end in `internal error: <type>`, which names neither the file nor the mistake, and one kind keeps quality busy for seconds. After this change every such file ends in one sentence that says which file is wrong and why, with the line or the key where the reader knows it.

As somebody who runs quality on repositories of other people, I want a broken or hostile settings file to stop the check at once with a clear sentence, so that I can tell the owner what to repair and nobody can hold up my machine.

## Decisions (from the task, 2026-12-24)

1. **Settings files are untrusted input**: "Quality is also run on foreign repositories, so such a file is untrusted input."
2. **The usual message, exit 2**: a key that is a hexadecimal number with 5,000 digits, keys of mixed types, a list inside a list below `languages`, a list, a map or null as key, "a date, a number or true where a text belongs" and 10,000 nested lists end "in the usual message for a wrong settings file, exit 2, never in "internal error"".
3. **Two limits**: "a limit for the size of a settings file and for the entries of one map, both far above what a real repository has".
4. **One reader**: "One helper reads and checks, the callers use it. No second list of file names."
5. **What stays**: the rule data, "the meaning of any setting" and "any message of a file that is wrong in a usual way".
6. **Out of scope**: "Other file formats of the checked repository (TOML, JSON, workflows), new settings, a schema language or a new dependency."

## Decisions of the agent (not confirmed)

1. **Limits in the code**: 524,288 bytes for a file and 512 entries for a map, merged ones included, stand as constants beside the reader. The largest real file found is the `.qualityignore.yml` of this repository with 8,401 bytes, its largest map has 3 entries. `waiver_entries_max` and `waiver_globs_max` of `rules/limits.yml` allow 1,000 waivers with 5,000 paths, which fit into that size with about 500 bytes for each waiver, more than this repository's 365 on average. Rejected: `rules/limits.yml`, because the task leaves `rules/` alone and the runner keeps its caps on parsing, such as the merge keys of `uniqueyaml.py`, in its code.
2. **More limits, on what small texts can hide**: a file below `.quality/` may hold 2,000 keys and values, `.qualityignore.yml` 20,000. Each text, list and map counts, once more for each alias that names it, so about 280 `forbidden` entries of `.quality/architecture.yml` or 250 sources of `.quality/pins.yml` fit. Without it an alias makes a small file large again. An alias can repeat one long text as well, and so can a short tag that stands for a long one, so the characters of all texts may be no more than the bytes of the largest file. Reading a `%TAG` line takes longer with each one before it, so a file may hold 10 directives. The files below `.quality/` may hold no more bytes together than one alone, because each of them is read before any tool runs. The most waivers the catalogue allows come to about 12,000 values; the largest file below `.quality/` found holds 9. Rejected: a lower size, because it would refuse waivers the catalogue allows; one number for both, because the readers of the files below `.quality/` do more with each value.
3. **Keys and numbers of at most 1,024 characters**: YAML itself reads no longer key unless a `?` introduces it. Python refuses to print a number of more than 4,300 digits, which was the crash, and reading a long number takes time. Rejected: a limit on digits after reading, because the time is lost by then.
4. **The limits are checked between reading and building**: the reader looks at the parsed nodes, which still know their line, before it builds a map or a number from them. Rejected: a check of the finished value, because building it is what takes the time.
5. **A name in `tools` of `.quality/scanning.yml` and a `tool` in `.quality/comments.yml` must be a text**: the task counts a number or a date where a text belongs as wrong. In `tools` such an entry never matched a tool; in `.quality/comments.yml` a `tool` is a label, which worked as a number too. Rejected: turning a date or null into a text as before, because such an entry of `tools` never matches a tool and nobody is told. A `position` that is neither `trailing` nor a map of the numbers `first` and `last` is refused as well: until now the check ended in `internal error` at the first comment that reached the missing number, and passed as long as none did.
6. **No text with a NUL character or half a surrogate pair**: no file name, command or report can hold one, and an ast-grep rule or a path with one ended in an error of its own. It is refused in every text of a settings file, a `reason` included. The two halves of one character, as JSON writes an emoji, are put together. A map with the tag of a text or a number, such as `!!int {=: 5}`, is refused too: YAML builds one from it past decision 3. Rejected: a check only where a text reaches a command, because each new use would have to remember it.
7. **The limits are checked before any tool runs**, for `.qualityignore.yml` and every `.yml` file below `.quality/`, because the rules on YAML files read them too and took longest. A file no snapshot holds for its size is refused there as well; until now one of `.quality/comments.yml` or `.quality/architecture.yml` was only named as unchecked. Every other mistake is left to the reader of the file, which knows its message, so a file whose rules do not run may still be wrong. Rejected: a list of the files that have a reader, because it would be the second list of names.
8. **Messages that name the file today stay word for word**, also where they name no line. Only a file that ended in `internal error` or in an error of a tool, breaks a new limit or falls under decisions 5 to 7 gets a new sentence.
9. **The `waiver` of `.quality/pins.yml` is matched like a regex of `.quality/comments.yml`**: in linear time, without a look-around or a backreference, in at most 1,000 steps for the regex and 2,000,000 for all lines it is matched on. Rejected: a time limit, because the same file would pass on one machine and fail on another.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["🔎 List every reader of YAML"] --> P2["💥 Try hostile files on each"]
    end
    P2 --> A1
    subgraph A["🧩 A · One reader"]
        A1["📥 Bytes, size limit, before any tool"] --> A2["🌳 Nodes: entries, values, keys, numbers, texts"]
        A2 --> A3["🏗️ Build the document"]
        A3 --> A4["🗂️ Each caller checks its own keys"]
        A4 --> A5{"🧪 Every hostile file refused by name?"}
        A5 -- "🔴 no: fix" --> A1
    end
    A5 -- "🟢 yes" --> B1
    subgraph B["⚖️ B · Same results"]
        B1["🔁 Scan this repository and core, before and after"] --> B2{"🟰 Same findings?"}
        B2 -- "🔴 no: fix" --> A1
    end
    B2 -- "🟢 yes" --> C1["🏁 Review of the pull request"]
```

## Acceptance Criteria

### Messages

- [x] A hexadecimal number of 5,000 digits as a key stops the check with exit 2 and a sentence naming file and line, in every settings file.
- [x] Keys of mixed types and a list or a map below `languages` in `.quality/comments.yml` stop it with a sentence naming the key.
- [x] A list, a map or null as key, and a date, a number or true where a text belongs, stop it with a sentence naming the file.
- [x] 10,000 nested lists stop it with a sentence naming the file.
- [x] A glob, a regex or a `position` nobody can read stops it with a sentence naming the key.
- [x] A list with the tag of a mapping, such as `!!map [a]`, and a mapping with the tag of a text or a number stop it with a sentence naming the file.
- [x] A text with a NUL character stops it with a sentence naming file and line.
- [x] A link, or a file no snapshot holds for its size, stops it with a sentence naming the file, for every reader of `.quality/comments.yml` too.
- [x] A clean file beside each of them is read as before.

### Limits

- [x] A settings file of 524,288 bytes is read, one byte more is refused, also when the files below `.quality/` hold it together.
- [x] A map of 512 entries is read, one entry more is refused, also when a merge key brings it in.
- [x] 2,000 values are read, 20,000 in `.qualityignore.yml`, one more is refused, also when an alias stands for them.
- [x] 524,288 characters are read, one more is refused, also when an alias or a long tag stands for them; 10 directives are read, one more is refused.
- [x] A map over the limit is refused before a map is built from it.
- [x] A `waiver` of `.quality/pins.yml` without a linear-time match is refused with a sentence naming the key, one that repeats a repeat reads a line of 5,000 characters like any other, and one that costs too much on the lines read stops the check: `test_a_waiver_without_a_linear_match_is_refused_by_its_key`, `test_a_waiver_that_repeats_a_repeat_costs_no_more_than_a_plain_one`, `test_a_waiver_that_costs_too_much_on_the_lines_read_stops_the_check`.
- [x] A file over a limit stops the check before a rule on YAML files reads it.

### One reader

- [x] No module but the reader turns the YAML of a settings file into settings.
- [x] `quality check --all --json` reports the same on this repository and on infinito-nexus/core before and after.

### Docs

- [x] `docs/use/settings.md` names the limits where it describes the settings files.

### Tests

- Unit: each hostile file against each reader of settings, with a clean one beside it; each limit and the limit plus one; the count of map entries built from a refused file.
- Integration: `quality check` on a repository with a hostile file ends in exit 2 and names the file.
- E2E: the installed program and the image report the same (`make test-e2e`).
