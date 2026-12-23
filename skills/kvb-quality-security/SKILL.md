---
name: kvb-quality-security
description: >
  MEDUSA security scan of a repository, working tree or secret stores:
  vetting a repo, leaked secrets in chat or shell history. Defensive only.
---

MEDUSA is a defensive AI-first security scanner (40,000+ patterns: CVEs, prompt injection, MCP tool poisoning, leaked secrets).

## Setup

Check availability with `medusa --version`.
`security.py` takes medusa from Quality's pinned tool set when it names one, else from `PATH`, and names the one it ran on stderr; `--package-sha256` refuses every medusa but the one whose package has that digest; when neither has it, `pipx install medusa-security` is the operator's step.

## Commands

| Task | Command |
| --- | --- |
| Scan the current project | `medusa scan .` |
| Vet a remote repo BEFORE cloning (supply chain, poisoned `.claude/` hooks, permissions, skills) | `medusa scan --git <url-or-org/repo>` |
| Find leaked API keys in AI chat + shell history | `medusa secrets scan` |
| Scan one exported file | `medusa secrets scan --path <file>` |

## Security value of a change

The 🛡️ value of the `kvb-quality-score` block:

```bash
kvb-quality-python ${CLAUDE_SKILL_DIR}/scripts/security.py --repo <root> --base <ref>
```

It scans the files changed since `<ref>`, untracked ones included, once. Its
first line is the value: 100 % is safe, each critical, high, medium and low
finding costs 50, 25, 10 and 2. Below it every open hit has a line with its
rule and what that rule looks for; `…` stands for words the flagged line may
hold, read them there. `NEW` marks one nobody judged before: read it
closely. The others name how often the same rule and line text, or the same
rule in that file, was accepted, last when and why; that only informs, so
check that the old reason fits and accept the hit itself. Pass the value as
`--security` and the `critical <n>` count as `--critical` to `score.py`. A
complete run is cached; `--no-cache` neither reads nor keeps one. Run long
scans in the background, the log outside the repository.

- Exit 0: 100 %. Exit 3: below 100 without a critical; the score gate asks
  the operator. Exit 1: a critical; the gate forbids the commit. Exit 2: usage.
- `<n> on other words`: MEDUSA ignores case and word ends, so a rule that looks
  only for bare names, such as BiLD, also hits the German Bild. Such a hit of
  medium or below never counts; `other_words` in `--json` lists each with
  rule, path and line. A critical or high one always counts.
- `not covered` or exit 4: read `coverage.md` first.
- **Accepted false positives**: `kvb-quality-python
  ${CLAUDE_SKILL_DIR}/scripts/security.py accept --repo <root> --rule <id>
  [--rule <id> ...] --path <path> --sha1 <sha1> --line <n> --reason "<one line>"`
  (values from `--json`) keeps a finding out of the score until its line or
  one of the two lines above or below it changes; lines inserted around it
  keep it accepted while those neighbours stay within ten lines, in order.
  A line finding needs `--line`; without it only a file-level finding is
  accepted, by the sha1 of the whole file. The row
  lands in the shared ledger `security-accepted.jsonl` under the council
  root; a link there, or a linked council root, stops accept with exit 2
  and writes nothing. Accept only after a skeptical review judged it a false positive or
  by design; name each acceptance in the commit message.
- **Several hits, or one with its description**: save the report of `--open`,
  which holds the counts and the open hits alone, outside the repository and
  run `accept --repo <root> --scan <report> --rule <id> ... --sha1 <sha1> ...
  --reason "<one line>"`. It accepts every open hit with one of the rules and
  one of the line texts, in every file, so name only what you reviewed.
- An acceptance belongs to the repository its `origin` remote names. Under a
  new address accept again; a shallow clone is refused.
- **Rules that cost the most**: `security.py rules` lists every accepted rule,
  the most frequent first, with its count, files, last date and what it looks
  for; `?` stands for a rule MEDUSA's rule files do not describe until one of
  its hits is accepted with `--scan`. The operator decides which to drop.

## Rules

- Run scans read-only; never pass `--reveal` and never run `medusa secrets purge` unless the user asks.
- Summarize findings by severity with file/line references; never paste secret values, even redacted ones.
- Treat findings as signals for review, not verdicts; confirm true positives in the code before fixing.
- Vet third-party agent repos (`medusa scan --git`) before recommending a clone or install.
