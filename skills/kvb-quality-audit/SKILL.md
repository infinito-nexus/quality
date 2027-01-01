---
name: kvb-quality-audit
description: >
  Security audit of the code a release changes, with Cloudflare's
  security-audit method, ending in one attestation per tree. Run before
  every release, by hand or from the program that cuts it.
---

The audit follows the vendored upstream skill in `upstream/` (pinned in
`lock.json`); `scripts/audit.py` does everything around it that needs no
judgement. Requirement 011 of the quality repository holds the decisions.

## Steps

1. **Prepare.**

   ```bash
   audit.py prepare --repo <root> --out <dir> --budget <n> [--range <a>..<b>] [--profile quick|standard|deep] [--carry <tree>]
   ```

   Without `--range` it starts at the commit of the newest plain `vX.Y.Z`
   tag (no prerelease, nightly or four-part tag) on the first-parent line of
   HEAD whose signature `git verify-tag` accepts; without a verifiable one
   pass `--range`.

   `<dir>` lies under your home or in a git-ignored directory of the target,
   never `~/security-audit-skill`, and neither it nor a directory on its
   way is a symbolic link. It is created private and written only
   through a descriptor of the checked directory, into files with no
   second hard link. An existing one must be
   yours, writable by no one else and no symbolic link, and every directory
   above it must belong to root or you and be sticky or writable by no one
   else. In a sandbox whose user namespace maps no root, every other user's
   directories show up as the overflow uid; such a directory counts only
   when nobody but its owner can write it, so a sticky `/tmp` is refused
   there. A range that changes no file is refused, and so is a repository
   that holds other bytes under the id of an object of either end, or of the
   tree `--carry` names, than that id stands for: audit a fresh clone.
   Prepare and attest copy those objects into `<dir>/objects-<tree>`, where
   git makes each id anew from the bytes, and read the range from there
   alone, as the calls in the plan's `git` do. The folder goes once the
   request has its verdict or is refused before its plan is whole; prepare
   again when it is missing.

   `upstream/` and the scripts of `kvb-quality-security` under
   `~/.agents/skills` must equal those beside the copy that runs, since the
   plan and the accept commands name the installed ones: a release may run
   `audit.py` from a private copy it deletes afterwards.

   No MEDUSA report is handed in: prepare and attest each run
   `security.py --no-cache` of `kvb-quality-security` on a private checkout
   of the range end and keep the report as `<dir>/medusa-<tree>.json`. Its
   findings in changed files are the `seeds`, as is every changed regular
   file MEDUSA never reads (rule `NOT-COVERED`), unless the range only moved
   it, and every changed or moved symbolic link and submodule. A range in
   which MEDUSA reads no file at all is refused, and so is a scan that went
   without one of the linters MEDUSA may start (`bandit`, `gitleaks`,
   `hadolint`, `semgrep`, `shellcheck`): the message names the missing ones.
   The budget has to fund four
   reconnaissance agents, one hunter, one critic (two past `quick`) and one
   verifier (two past `quick`) per line with MEDUSA findings and per other
   record `--carry` leaves due, at least one. Only the
   medusa whose package has the version and sha256 `lock.json` names counts,
   and a private copy of that package runs, never the `medusa` script found,
   whose first line only names the Python: any other is refused with the
   version to install. Which one was found, and where, goes to stderr.

   `--carry <tree>` names the tree of an earlier audit in `<dir>` with the
   same upstream and profile, whether it passed or not. Its units and
   records stay valid, and so do those it carried itself, while every file
   they name (starting path, reviewed path, reference, trace, evidence,
   proposed change) is a
   regular file of the audited tree and unchanged since; a path that is
   deleted, a symbolic link or a submodule ends them. A `needs_validation`
   record, a unit left `blocked` or `deferred` and a unit whose record fell
   are never carried. `audit.py` reads them from `run-<tree>`, whose files
   must still have the sha256 the attestation names; `carried` of the plan
   lists their ids and, under `due`, those that need a new judgement, and
   `sources` the sha256 of every earlier run's files. A run replaced after
   `prepare` is refused: prepare again. One replaced after a newer audit
   carried from it ends the chain for good: audit without `--carry`, or put
   its old `run-<tree>` and attestation back.

   A printed document with a `verdict` key means this request has its
   verdict; start no agent. It is one of two things:
   - the stored attestation of the same tree, range, upstream, profile,
     budget and `--carry`, once it is still exactly what attest would write from its
     `run-<tree>` and today's MEDUSA report through the gates of step 3;
   - a `skipped: docs-only` attestation: a range without a MEDUSA finding,
     a changed symbolic link or a changed submodule, that carries nothing
     due and no confirmed critical or high finding, that deletes and renames
     nothing and whose added and changed paths are all documentation: images, texts
     under `docs/`, `doc/` or `documentation/`, and top-level README,
     CHANGELOG, LICENSE-style files with a `.md`, `.txt` or `.rst` suffix
     (an extensionless `LICENSE` counts as code); every other `.md`, `.txt`
     or `.rst` path
     and anything under a hidden folder counts as code. Build inputs
     (`requirements*`, `constraints*`, `CMakeLists*`, `.txt` and `.in` files
     whose name holds requirements or constraints or that lie under folders
     named so, every file a manifest pulls in with `-r` or `-c`, and every
     path, folder or glob a Dockerfile or Containerfile copies in with
     `COPY` or `ADD`), a file whose path or base name, or as a whole word
     the name of a folder above it, a non-documentation file of either
     range end holds (code reading it at run time, a CI step, `tox.ini`,
     `pyproject.toml`, an `AGENTS.md` that binds every file under
     `docs/contributing/`), a file a glob in such a file matches, read from
     the root and from the folder of that file, whatever the case (`*` also
     crosses `/`, a leading `**/` also matches the top level, a choice
     such as `{md,txt}` is written out, beyond 64 globs it counts as `*`, as
     do a variable beside another wildcard, a sequence such as `{1..3}`, an
     extended glob such as `@(md|txt)`, a named class such as `[[:alpha:]]`
     and every folder before a `../`; a variable alone, as in `$NAME.md`, a
     suffix put together in another way, as in `*$EXT` or `'*.' + ext`, a
     glob a continued line breaks apart, one on a line that is no plain
     UTF-8 in a file with a NUL, an unquoted glob of wildcards alone, as in
     `cat *`, also behind `./` or a folder in a variable, and a translation
     catalogue, `*.po`, bind no document), agent
     instructions (`SKILL*`, `AGENT*`, `CLAUDE*`, `GEMINI*`, `CONVENTIONS*`,
     `copilot-instructions*`, `*.instructions.md`, `*.prompt.md`,
     `*.chatmode.md`) and anything
     under `skills/`, `agents/`, `.claude/`, `.agents/`, `.codex/`,
     `.gemini/`, `.cursor/`, `.clinerules/`, `.windsurf/`, `.roo/`,
     `.kiro/` or `.junie/` never count.

   Otherwise it created `<dir>/run-<tree>` with `audit-binding.json`, the
   request's tree, range, upstream, profile, budget and, with `--carry`, its
   `carry`, and printed the plan
   `<dir>/plan-<tree>.json`, the agents' copy; attest never reads it back.
   An existing `run-<tree>` without that binding is refused: remove it.
2. **Audit.** Run the upstream `SKILL.md` (path in the plan's `skill`) in full
   audit mode on the plan:
   - scope: a diff between the two ids of `pinned`, the plan's `files` plus
     the trust-boundary neighbours reconnaissance names, nothing else;
     `files` holds deleted paths and both sides of a rename, and each path
     in `deleted` is read at the first id of `pinned` (`blob` with
     `<id>:<path>`) and still has to appear in `reviewed_paths`; a deleted
     submodule has no text to read;
   - git in the audited repository: only the calls `diff` and `blob` of the
     plan's `git`, each with every variable of its `env` set; any other call
     may start a program its config names or read other bytes than the commit
     holds. That `env` replaces each setting the caller hands over through
     `GIT_CONFIG_COUNT`, so a `safe.directory` belongs into the caller's git
     config file. A changed file is read whole with `blob` at the second id of
     `pinned`, never from the work tree;
   - profile and `budget`: the plan's; the budget caps every agent
     invocation of every phase;
   - `quick` adds one coverage wave (wave 2) after its final critic: hunters
     only for changed files no wave-1 unit reviewed, so the reviewed-path
     gate of step 3 can pass; no other second wave;
   - prior `deferred` units of an earlier run on the same files are wave-1
     work, never deferred again unread;
   - output: `<dir>/run-<tree>`, so `findings.json`,
     `coverage-ledger.json` and `run-metadata.json` land there as regular
     files; keep `audit-binding.json`, and never link or copy in another run.
     `source_ref` of `run-metadata.json` is the plan's `tree`;
   - seeds: every entry of the plan's `seeds` enters candidate validation,
     and its record keeps the seed's `fingerprint`; a `NOT-COVERED` seed is
     a file to read whole, its record names the path and says what was found.
     One verifier (two past `quick`) judges all seeds of a line together and
     writes a record of its own for each;
   - `carried`: nobody reads those units and records again and nobody copies
     them, attest adds them itself. Fresh hunters read every changed file no
     carried unit reviewed and every file that calls into a file changed
     since the carried audit, which no script can list for them, and a fresh
     critic judges the whole, the carried part included. A unit or record of
     the same id written here replaces the carried one. Every id under `due`
     gets a new unit of the same `coverage_id` or a new record of the same
     `fingerprint`, also when the file is gone: the new judgement then says
     so. What a due id said before stands in `findings.json` and
     `coverage-ledger.json` of `<dir>/run-<tree>`, the tree the plan lists it
     under; hand it to the agent that judges it. A unit written `not_applicable` or `out_of_scope` judges nothing
     that is due. A candidate found again gets a record of its own here;
   - also hunt holes in this skill's own logic and trust handling;
   - target code runs only under the upstream sandbox rules; without an
     enforceable sandbox the step is a `needs_validation` record;
   - your own rules say which model a phase runs on and how heavy commands
     queue. Without such rules the model of this session judges, and phases
     that run Docker or a test suite start one after the other.
3. **Attest.**

   ```bash
   audit.py attest --repo <root> --out <dir> --budget <n> [--range <a>..<b>] [--profile quick|standard|deep] [--carry <tree>] --invocations <n> --tokens <n> --minutes <n>
   ```

   With the options of step 1 it derives the plan and the MEDUSA report
   again from the repository and reads `<dir>/run-<tree>` through a descriptor, never
   through a symbolic link, only when its `audit-binding.json` names this
   request. It validates the bytes of the findings and the ledger it read
   with the upstream validators (needs `node`) and refuses:
   - a run whose `run-metadata.json` does not hold the plan's `tree` as
     `source_ref`, `run_status: "complete"` and the plan's `profile`, or holds `coverage_complete: false` or an
     `incomplete_reason`;
   - more `--invocations` than the budget, or fewer than the agents the
     ledger and `agents/` name or than the records take: four
     reconnaissance agents, the hunters that own its units, the critics of
     the profile and one verifier per
     record, two for a confirmed one past `quick` (a `NOT-COVERED` record
     that confirms nothing needs none, and the records of seeds on one line
     share theirs); carried units and records take no agent;
   - a ledger whose `reviewed_paths`, with those of the carried units, miss
     a changed file, or that holds no unit of its own that read a file;
   - for `quick`, reviewed paths in a wave past 2, or a wave-2 unit that
     read a file a wave-1 unit had reviewed;
   - a seed without a findings record, own or carried, or a
     `result_fingerprints` entry of an own unit or archived attempt without a
     record of this run;
   - an id under `due` without a new unit or record;
   - a unit still `planned` or `in_progress`;
   - a seed's record, whatever its verdict, whose trace and evidence never
     name the seed's path and line;
   - a rejected seed whose sha1 `security.py accept` would refuse.

   A `blocked` unit or archived attempt blocks like a `needs_validation`
   record. An audit that does not block is `partial` while a unit is
   `deferred` or a MEDUSA finding is still reported that the audit rejected
   or confirmed below the severity MEDUSA gave it. It lists each
   of those findings and records none, since an acceptance is the operator's waiver: each seed's
   `security.py accept` command, with the verdict's reason stripped of
   control and format characters and this run's council root, goes to
   stderr and to `<dir>/accept-<tree>.txt`, which attest and reuse empty
   first and every refusal over the range or the settings empties too, so a
   refused run leaves no earlier command behind. A run refused earlier, over the
   installed skills, `--out` or a `--range` whose end names no commit,
   knows no tree and changes no file. Only one
   `prepare` or `attest` works in `<dir>` at a time, a second one is
   refused, so the commands and the attestation come from one run. Once the
   operator ran them, attest again: MEDUSA reports the finding no more, and
   the audit can pass. A `deferred` unit needs a new audit: move `run-<tree>`
   and the attestation away and prepare again, past `quick` when the unit
   reads files wave 1 had read. When `prepare`
   later reuses the attestation, it refuses an `accepted` list the run no
   longer derives and writes `<dir>/accept-<tree>.txt` again from the run.
   It writes
   `<dir>/attestation-<tree>.json` with the live unit statuses under
   `coverage`, so deferred units stay visible.

## Attestation

`tree`, `range`, `upstream` (commit), `profile`, `budget`, `medusa` (the
`sha256` of `medusa-<tree>.json`, its `seeds`, how many of them are
`not_covered` files, the findings the `accepted` ledger waived, and the
`scanners` that took part: `medusa` and its linters, none where the range
holds no file for them),
`carry` and `sources` (only with `--carry`: the tree it names, and the
sha256 of the files of every audit it rests on), `carried` (how many units
and which records came from the audit of which tree; a `skipped: docs-only`
attestation has none),
`invocations`, `verdicts` (`confirmed`, `needs_validation`, `rejected`), `severities` (of the
confirmed ones: `critical` to `informational`), `coverage` (live unit status
counts), `sha256` (of `findings.json`, `coverage-ledger.json` and
`run-metadata.json` as judged), `accepted` (rule, path, line,
sha1 per seed rejected or rated below MEDUSA, for the operator to accept), `tokens`, `minutes` and
`verdict`: `pass`, `partial`, `blocked` or `skipped: docs-only`.

The digests show which bytes were judged, not who wrote them: every audit
agent runs as the user who owns `<dir>` and the accepted ledger.

## Exit codes

- 0: plan written, `pass` or `skipped: docs-only`.
- 1: `blocked`: a confirmed critical or high finding, any
  `needs_validation` record, or any `blocked` ledger unit or archived
  attempt; or `partial`: a deferred unit, or a MEDUSA finding rejected or
  rated lower that the operator has not accepted. The release stops.
- 2: usage, lock, install, range, MEDUSA, budget, ownership, binding,
  validation, unfinished-audit or stored-attestation error.
