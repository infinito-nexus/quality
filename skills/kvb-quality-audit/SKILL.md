---
name: kvb-quality-audit
description: >
  Security audit of the code a release changes, with Cloudflare's
  security-audit method, ending in one attestation per tree. Run before
  every release; kvb-release-cut calls it.
---

The audit follows the vendored upstream skill in `upstream/` (pinned in
`lock.json`); `scripts/audit.py` does everything around it that needs no
judgement. Requirement 011 of the quality repository holds the decisions.

## Steps

1. **MEDUSA first.** With `<start>` the commit id of the newest plain
   `vX.Y.Z` tag (no prerelease, nightly or four-part tag) on the
   first-parent line of HEAD whose signature `git verify-tag` accepts,
   `git rev-parse 'refs/tags/<tag>^{commit}'` and never the bare name a
   same-named ref can shadow (the `range` start of the plan that step 2
   prints; an unsigned or unverifiable tag never counts, and without a
   verifiable one pass `--range`) or the start of the range you were given:
   `security.py --repo <root> --base <start> --json` of `kvb-quality-security`,
   run on a clean checkout of the range end, its output saved to a file
   outside the work tree.
2. **Prepare.**

   ```bash
   audit.py prepare --repo <root> --out <dir> --budget <n> --medusa <report> [--range <a>..<b>] [--profile quick|standard|deep]
   ```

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
   there.
   `<report>` lies outside `<dir>` and outside the work tree, every seed's
   `sha1` must be that of the line it names at the range end (the report
   names no repository or commit, so its line digests bind it), and a
   range that changes no file is refused.

   A printed document with a `verdict` key means the audit is done; start
   no agent. It is one of two things:
   - the stored attestation of the same tree, range, upstream, profile and
     budget, once its `run-<tree>` still supports its verdict, counts and
     `accepted` rows through the gates of step 4, it holds exactly the
     keys attest writes and its `invocations` stay within the budget;
   - a `skipped: docs-only` attestation: a range without seeds whose added,
     changed, deleted and renamed paths are all documentation: images, texts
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
     `docs/contributing/`), a file a glob in such a file matches (`*` also
     crosses `/`, a leading `**/` also matches the top level), agent
     instructions (`SKILL*`, `AGENT*`, `CLAUDE*`, `GEMINI*`, `CONVENTIONS*`,
     `copilot-instructions*`, `*.instructions.md`, `*.prompt.md`,
     `*.chatmode.md`) and anything
     under `skills/`, `agents/`, `.claude/`, `.agents/`, `.codex/`,
     `.gemini/`, `.cursor/`, `.clinerules/`, `.windsurf/`, `.roo/`,
     `.kiro/` or `.junie/` never count.

   Otherwise it created `<dir>/run-<tree>` with `audit-binding.json`, the
   request's tree, range, upstream, profile and budget, and printed the plan
   `<dir>/plan-<tree>.json`, the agents' copy; attest never reads it back.
   An existing `run-<tree>` without that binding is refused: remove it.
3. **Audit.** Run the upstream `SKILL.md` (path in the plan's `skill`) in full
   audit mode on the plan:
   - scope: a diff between the two refs of `range`, the plan's `files` plus
     the trust-boundary neighbours reconnaissance names, nothing else;
     `files` holds deleted paths and both sides of a rename, and each path
     in `deleted` is read at the range start (`git show <start>:<path>`)
     and still has to appear in `reviewed_paths`;
   - profile and `budget`: the plan's; the budget caps every agent
     invocation of every phase;
   - `quick` adds one coverage wave (wave 2) after its final critic: hunters
     only for changed files no wave-1 unit reviewed, so the reviewed-path
     gate of step 4 can pass; no other second wave;
   - prior `deferred` units of an earlier run on the same files are wave-1
     work, never deferred again unread;
   - output: `<dir>/run-<tree>`, so `findings.json` and
     `coverage-ledger.json` land there as regular files; keep
     `audit-binding.json`, and never link or copy in another run;
   - seeds: every entry of the plan's `seeds` enters candidate validation,
     and its record keeps the seed's `fingerprint`;
   - also hunt holes in this skill's own logic and trust handling;
   - target code runs only under the upstream sandbox rules; without an
     enforceable sandbox the step is a `needs_validation` record;
   - models per `kvb-org-perform`; a phase that runs Docker or a test suite
     goes through `queue.py hold` of `kvb-org-queue`.
4. **Attest.**

   ```bash
   audit.py attest --repo <root> --out <dir> --budget <n> --medusa <report> [--range <a>..<b>] [--profile quick|standard|deep] --invocations <n> --tokens <n> --minutes <n>
   ```

   With the options of step 2 it derives the plan again from the
   repository and reads `<dir>/run-<tree>` through a descriptor, never
   through a symbolic link, only when its `audit-binding.json` names this
   request. It validates the bytes of both files it read with the
   upstream validators (needs `node`) and refuses:
   - a ledger whose `reviewed_paths` miss a changed file;
   - for `quick`, reviewed paths in a wave past 2, or a wave-2 unit that
     read a file a wave-1 unit had reviewed;
   - a seed, or a `result_fingerprints` entry of a unit or of an archived
     attempt, without a findings record;
   - a unit still `planned` or `in_progress`;
   - a rejection whose trace and evidence never name the seed's path and
     line;
   - a rejected seed whose sha1 `security.py accept` would refuse.

   A `blocked` unit or archived attempt blocks like a `needs_validation`
   record. An audit that does not block lists each rejected seed and records
   none, since an acceptance is the operator's waiver: each seed's
   `security.py accept` command, with the verdict's reason stripped of
   control and format characters and this run's council root, goes to
   stderr and to `<dir>/accept-<tree>.txt`, which attest and reuse empty
   first, so a refused run leaves no earlier command behind. When `prepare`
   later reuses the attestation, it refuses an `accepted` list the run no
   longer derives and writes `<dir>/accept-<tree>.txt` again from the run.
   It writes
   `<dir>/attestation-<tree>.json` with the live unit statuses under
   `coverage`, so deferred units stay visible.

## Attestation

`tree`, `range`, `upstream` (commit), `profile`, `budget`, `invocations`,
`verdicts` (`confirmed`, `needs_validation`, `rejected`), `severities` (of the
confirmed ones: `critical` to `informational`), `coverage` (live unit status
counts), `accepted` (rule, path, line,
sha1 per refuted seed, for the operator to accept), `tokens`, `minutes` and
`verdict`: `pass`, `blocked` or `skipped: docs-only`.

## Exit codes

- 0: plan written, `pass` or `skipped: docs-only`.
- 1: `blocked`: a confirmed critical or high finding, any
  `needs_validation` record, or any `blocked` ledger unit or archived
  attempt. The release stops.
- 2: usage, lock, range, budget, ownership, binding, validation,
  unfinished-audit or stored-attestation error.
