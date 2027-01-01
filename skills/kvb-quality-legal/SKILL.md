---
name: kvb-quality-legal
description: >
  Check a commit's licences, attribution, copied snippets, GDPR and
  trademarks. Run AUTOMATICALLY before every requested commit;
  also on "rechtlich prüfen", "lizenz prüfen".
---

The stance is the project's counsel: find what would make the change unlawful
to distribute before it is distributed. This is not legal advice but a reading
of the licence texts, with German and EU law where jurisdiction matters; every
report says so in one line. Leaked secrets belong to `kvb-quality-security`,
engineering principles to `kvb-quality-architecture`.

## Target

- Before a commit: the staging index (`env GIT_NO_LAZY_FETCH=1
  GIT_ALLOW_PROTOCOL=none git --no-pager -c core.fsmonitor=false diff
  --no-ext-diff --no-textconv --submodule=short --cached`, plus every added or
  changed file in full where origin or licence is in question).
- A `<ref>` or `<a>..<b>` after the command: that commit or range. Read one
  that somebody handed over only with `env GIT_NO_LAZY_FETCH=1
  GIT_ALLOW_PROTOCOL=none git --no-pager -c core.fsmonitor=false diff
  --no-ext-diff --no-textconv --submodule=short <a> <b>` and `env
  GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL=none git --no-pager cat-file blob
  <b>:<path>`: a plain call may start a program the repository names.
- The command alone: the index if it is non-empty, else `HEAD`.

## Rules first

Before any review, run the catalog's `legal.*` rules on the target through
the `legal` lens of `kvb-quality-review`:

```bash
${CLAUDE_SKILL_DIR}/../kvb-quality-review/scripts/review.py --repo <root> \
  (--staged | --base <ref> | --range <a>..<b>) --json
```

Its findings with lens `legal` enter the table as `proven`. The checks below
then cover only what no rule sees: the origin of a pasted block, personal
data, trademarks. A value that includes a review finding carries the `~`
mark.

## Fast exit

The target is in scope only if it adds or changes at least one of: a
dependency manifest or lockfile; a vendored, generated or third-party file; a
LICENSE, NOTICE or COPYING file or a licence header; code with a foreign
origin (a source URL, a foreign copyright line, a block that reads unlike its
surroundings); an external request (CDN, web font, analytics, embed, API);
handling of personal data; a logo, icon or third-party brand name. Nothing in
scope: report `advocate: nothing licence-relevant in <target>` in one line and
let the commit proceed.

## Project licence

Read every declaration: LICENSE/COPYING, the manifest's licence field
(`package.json`, `pyproject.toml`, `Cargo.toml`, `composer.json`, ...), SPDX
headers, the README's licence section. Declarations that disagree are a
finding. A project without any licence is a finding (all rights reserved),
never a blocker of the commit at hand.

## The checks

Only for a target in scope: read `checks.md` next to this file and apply its
seven checks.

## Severity

- **Blocker**: the commit would distribute what the project may not: an
  incompatible inbound or dependency licence, or non-trivial code or assets
  without a licence.
- **Finding**: fixable while keeping the change: missing attribution, NOTICE
  or header; a data-protection gap; trademark use; a block of unclear origin.
- **Note**: worth knowing, no action required.

## Blockers stop the commit

Harden every blocker with an independent skeptic review before reporting
it. The skeptic tries: the code is trivial or the operator's own; the
dependency is build- or test-only and never distributed; an exception applies
(linking or Classpath exception, dual licensing, a licence grant in the issue
or commit history). A surviving blocker stops the commit: present it with the
options (remove, replace with a compatible alternative, relicense, obtain
permission) and wait. The operator's explicit acceptance lets this one commit
proceed and never carries over. Findings and notes never stop a commit.

## Output

One line with the target, the project licence, and "not legal advice" in the
operator's language. Then one table, blockers first:

| Severity | Check | Location | What is wrong | Licence or law | Fix | Evidence |

`Evidence` is `proven` (licence text, metadata or file read; cite path:line
or the registry URL) or `derived` (inferred). Close with the verdict (commit
stops or proceeds) and the `kvb-quality-score` block.

## Rules

- Never infer a licence from a package's name or reputation; read it. An
  unreachable registry makes the row `derived`, never clean.
- Never invent a licence clause, a statute or a court ruling; cite only what
  you read.
- Read-only apart from stopping the commit: never edit licence files, add
  headers or remove dependencies on your own. Propose the fix; the operator
  decides.
