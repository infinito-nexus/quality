# 029 - Scan Memory

## User Story

Before every commit a security scanner called MEDUSA reads the changed files, and somebody judges each of its warnings. Most warnings are false alarms and the same ones return week after week, so people judge them again and again and read less closely each time. From now on each warning shows what was decided about it before and why, so a repeat takes seconds and a new one stands out.

As the operator, I want `security.py` to read the ledger of accepted findings back to me at every open hit, to record several hits of one scan in one call and to list the rules that cost me the most, so that my attention goes to the hits nobody has judged yet.

## Facts from a real ledger (7 weeks)

7443 accepted hits over 634 scanner rules: 42 % were the first of their kind, 29 % the same rule and file on a new line, 18 % the same rule and line text in another file, 9 % the same line with other neighbours and 2 % exact repeats. 25 rules hold 40 % of all, `SC1091` alone 93.

## Decisions (operator order of 2026-12-22; do not re-litigate)

1. **The memory only informs**: a hit still leaves the score through `accept` for exactly its path and line, never by itself. Scores, exit codes and what an acceptance covers stay as they are. Rejected: accepting a repeat automatically.
2. **Two kinds of earlier judgement per open hit**, each row counted once: `same_line`, the same rule and the same line text in any file, then `same_file`, the same rule in the same file on another line text. Each has the count, the last reason and its date from this repository, and `elsewhere`, the count alone from every other one, because a report may be pasted into a public place. A hit without either is marked `NEW` in the text report.
3. **Several hits, one call**: `accept --scan <report>` takes the JSON of one scan and picks its open hits by rule and by the sha1 of the line text. Each hit becomes its own row with its own path, line and neighbours and passes the check a single one passes; one refused hit records none. The sha1 names the line text, since the report never prints the text itself.
4. **A rule in the scanner's own words**: a description comes from MEDUSA's rule files. MEDUSA's own message may quote the matched line, as its markdown and password checks do, so a message its rule files do not hold keeps only plain words the line does not contain. Rejected: printing the message as it comes.
5. **`security.py rules`** lists per rule its description, how often it was accepted, in how many files and when last, most frequent first, over every repository of the ledger and without a reason. The owner decides from it which rules to drop; it drops none.
6. **`SC1091` never counts**: MEDUSA runs shellcheck without `-x`, and then shellcheck prints that code for every sourced file whether it exists or not, so the code carries no information. Rejected: copying the sourced file along, which shellcheck does not read without `-x` and which would add files nobody changed to the scan.
7. **`--open`** prints the counts and the open hits as JSON and leaves the accepted list out; `--json` keeps its shape.
8. **A row belongs to a governed repository** (issue 164), which is its root commits and the place its `origin` remote names, without scheme, user, password and port:
   - a clone of a local path belongs to that path's repository, and a repository without a remote is named by its own folder;
   - a row holds while its root commits are among the scanned ones, so a merge that imports a second history keeps it;
   - an old row without an origin still holds by its root commits, except in a checkout whose remote is another one than that of the folder it was recorded in;
   - an old row with a folder alone belongs to the repository later rows name for that folder, else to the one found there, unless that one began after the row was written;
   - `accept` refuses a shallow checkout, whose root commits change once it is deepened, and a report taken in another repository;
   - the review looks acceptances up at the commit its findings came from.

   Rejected: rewriting old rows (the ledger stays append-only and older installs keep reading it); the remote alone (a rebuilt history under one address would inherit); an owner named at every `accept` (one more thing to type and to get wrong).

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 029"] --> P2{"✅ Order clear?"}
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔑 A · Ledger"]
        A1["🏷️ Repository key of issue 164"] --> A2{"🧪 Fork, reused folder and old rows green?"}
        A2 -- "🔴 no: fix" --> A1
    end
    A2 -- "🟢 yes" --> B1
    subgraph B["🧠 B · Memory"]
        B1["🔇 SC1091, descriptions"] --> B2["📚 Earlier judgements, NEW mark"]
        B2 --> B3["✅ accept --scan, rules, --open"]
        B3 --> B4{"🧪 One hit and one clean case per point green?"}
        B4 -- "🔴 no: fix" --> B1
    end
    B4 -- "🟢 yes" --> C1["🕵️ Audit of the diff by reviewers who refute each other"]
    C1 --> C2{"💬 Operator feedback on the draft pull request?"}
    C2 -- "✏️ changes" --> B1
    C2 -- "👍 fits" --> D1["🏁 Merge and release by the operator"]
```

## Acceptance Criteria

### Memory

- [ ] An open hit whose rule and line text were accepted in another file names that count, the last reason and its date under `same_line`, in `--json` and in the text.
- [ ] An open hit whose rule was accepted in the same file on another line text names it under `same_file`.
- [ ] A hit nobody judged has zero counts and reads `NEW` in the text.
- [ ] Rows of another repository add to `elsewhere` only; neither their reason nor their date is printed.
- [ ] A hit with earlier judgements still counts in the score until `accept` names its path and line.

### Several hits

- [ ] `accept --scan` records one row per open hit of the named rules and line texts, each with its own path, line and neighbours.
- [ ] A hit whose line changed since the scan is refused, and then no row is recorded.
- [ ] A rule or a line text the report does not hold as open hit is refused.
- [ ] A report of another repository is refused.

### Rules

- [ ] `rules` lists the most frequent rule first with its description, count, files and last date.
- [ ] A description never holds a value of the matched line, and a message of MEDUSA's rule files is printed in full.
- [ ] A `SC1091` hit leaves the scan, and another shellcheck code of the same file stays.
- [ ] `--open` prints the open hits and the count of accepted ones, not their list.

### Repository key

- [ ] A fork with the same root commits and another `origin` inherits no row, a clone of the accepted repository does.
- [ ] A folder reused by another repository hands it no old row, and the old rows keep holding for the repository they were recorded in.
- [ ] A row recorded before this change holds as before in its own repository.
- [ ] A merge that imports a second history keeps the rows, and `accept` in a shallow checkout exits 2.

### Tests

- Unit: `tests/skills/agent/test_repository.py`, whose rows hold where; `tests/skills/security/test_words.py`, what a description keeps.
- Integration: `tests/skills/security/test_memory.py`, the scan, `accept --scan`, `rules` and `--open` against a fake scanner that replays messages.
- E2E: n/a: the skill has no service or user interface.
