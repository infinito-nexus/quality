# 032 - Fast Checks

## User Story

Quality is the checker that every repository of the project runs before a commit and in CI. A check of 36 changed files kept a person waiting for 18 seconds, and every pull request of this repository waited half an hour for its tests. With this requirement the check answers in a few seconds and CI in about ten minutes, with the same findings.

As a developer or agent who commits many times a day, I want the check to do each piece of work once and only the work whose result can change its answer, so that I run it before every commit instead of around it.

## Decisions

1. **Same findings**: no rule, finding, test, exit code, output order, timeout or pin goes for speed. Rejected: a cache of findings on disk, because it is one more thing that can be stale or forged.
2. **Measure, then change**: a change stays only when its gain is larger than the spread of the 5 runs before it, taken in turns with 5 runs after it on one machine. A test keeps a gain by counting work, such as git requests or digests, never by a clock. Rejected by that rule: one syntax tree per Python content for all rules, builtin rules beside the external tools, and fewer lookups in the presence rules.
3. **The old side answers only what is asked**: the gate compares a finding only with findings of the same rule, so a parent commit runs only the rules with a finding on the new side. An external tool that enforces one of them keeps all of its rules there, so its command and its gaps stay those of a full run. The note that a base side failed therefore names only tools whose findings are compared. A finding of an unused nocheck needs the verdict of every rule, so then every rule runs. One result differs from decision 1 on purpose: a builtin rule that has nothing to compare and fails only on the old side no longer discards the old findings of the other rules, so those no longer count as new. Rejected: leaving out files, because a finding that moved between files is not new.
4. **One fetch for many files**: the image pin rules look at every Dockerfile, compose file and workflow of the repository. They fetch them from git in one request instead of one process per file. Rejected: reading only the files of the run, because a file outside it that nests too deep to parse stops the check today and must go on doing so.
5. **The database stays verified**: a check that opens the vulnerability bundle still hashes every file under its `trivy`, `osv` and `licenses` directories and refuses any change, every time; the files are hashed on several cores. `manifest.json`, which holds their digest, is not hashed; its format and values are checked instead. Rejected: hashing only the files a tool reads, or remembering a verified bundle, because a changed bundle must always be refused.
6. **Licences need no database**: `--staged` reads only the licence index, verified against its own digest. A bundle an older release left in the cache directory serves it in place, under the same refusals; copying that bundle is left to a command that opens the databases.
7. **A process pool only where it pays**: scancode loads its licence index once per process, so it gets one worker per eight files and scans in-process below two workers.
8. **CI side by side**: `tests.yml` runs unit, integration and service tests as jobs of one matrix, the integration tests in shards. A shard keeps every n-th collected test, so a new test cannot fall between the shards. A deep test may name the tools it judges; then the deep rules that none of them enforces stay off. Tests of the whole tier name none.

## Approach

```mermaid
flowchart TD
    subgraph M["📏 0 · Measure"]
        M1["⏱️ Checks of 5, 36 and 150 files, --all, test durations"] --> M2["🥇 Rank by saved time times how often people hit it"]
    end
    M2 --> A1
    subgraph A["⚡ A · Check"]
        A1["🧩 Change one place"] --> A2{"📊 Gain larger than the spread of 5 runs?"}
        A2 -- "🔴 no: take it out" --> A1
        A2 -- "🟢 yes" --> A3{"🔎 Same findings on real commits?"}
        A3 -- "🔴 no: fix" --> A1
        A3 -- "🟢 yes" --> A4["🧪 Counting test"]
    end
    A4 --> B1
    subgraph B["🌐 B · CI"]
        B1["🧵 Jobs and shards side by side"] --> B2["✂️ Deep tests start only their tools"]
        B2 --> B3{"⏳ About ten minutes?"}
        B3 -- "🔴 no" --> B2
    end
    B3 -- "🟢 yes" --> C1["🏁 Audit, draft pull request, operator decides"]
```

## Acceptance Criteria

### Check

- [x] A parent commit starts only the tools of the rules that have a finding to compare, and every tool when an unused nocheck is among them (`tests/integration/test_modes.py`, `tests/unit/speed/test_baseside.py`).
- [x] The pin rules take the same number of git requests for 2 and for 20 services, and a file outside the run that nests too deep still stops the check (`tests/unit/speed/test_pins.py`).
- [x] Opening a bundle hashes each file under `trivy`, `osv` and `licenses` once, side by side, and refuses a change of any of them (`tests/unit/speed/test_digest.py`).
- [x] A licence lookup hashes no database, and a changed licence index is refused at the old and the new place (`tests/unit/deep/test_db.py`).
- [x] scancode starts a pool only where two workers get enough files (`tests/unit/test_threads.py`, `tests/unit/deep/test_scancode.py`).
- [x] The old and the new code report the same on real commits of this repository, under `--staged`, `--base` and `--all`.

### CI

- [x] Every test of the integration suite is in exactly one shard (`tests/unit/speed/test_sharding.py`), and `tests.yml` starts every shard and suite (`tests/workflows/test_workflows.py`).
- [x] The tests of a pull request finish in about ten minutes.

### Docs

- [x] README says when a bundle of an older release is copied and how `--staged` reads its licence index.
