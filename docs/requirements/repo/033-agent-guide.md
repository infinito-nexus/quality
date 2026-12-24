# 033 - Agent Guide

## User Story

As the operator of repositories in which agents work on my laptop and in the cloud, I want quality to keep one common agent guide in all of them and to check the locks behind it, so that an agent follows the same rules everywhere and a mistake in one repository cannot reach main, a version or a secret.

## Decisions

A decision that names a decision number is the operator's of 2026-12-23 (do not re-litigate). The others were proposed by an agent and confirmed with the merge.

1. **One text, two parts** (decision 070ea200141c37fb): each repository has one `AGENTS.md`. On top stands what always holds, below it a short part for the laptop and a short part for the cloud. The agent finds out itself where it runs (`CLAUDE_CODE_REMOTE` is `true` in the cloud). Rejected: a second file for the cloud, and exceptions spread over the text.
2. **Rights stand only in the list of rights** (decision 070ea200141c37fb): the guide names no command that is allowed or forbidden, it points to `.claude/settings.json`. Two places would contradict each other sooner or later.
3. **All five checks are lasting rules** (decision e32d73699686e510): the common text from one source, main and version tags locked on GitHub, secrets only for main and versions, push rules tried by their effect, no dead command in the guide. The last one is no rule of its own: `coding.make-missing-target` already reads scripts and workflows and now reads the guide too, in every repository.
4. **Only repositories in which agents work** (decision dd80954c929a1d31): a repository switches the rules on with `.quality/agents.yml`. Rejected: every repository, since most have no agent.
5. **The source lies in quality**: `quality export agents` writes the common part between two marker lines of `AGENTS.md` and leaves everything outside them alone, so a repository keeps its own part. The text is public, so it holds no name of a person, a machine or an account and no path below a home folder. Rejected: comparing the whole file, since a large repository needs more of its own than a small one.
6. **A new text reaches a repository with its next quality release**: the rule compares with the release the repository pins, so nothing turns red overnight.
7. **Other guide files only point to it**: `CLAUDE.md` and `GEMINI.md` hold nothing but a title and the line that names `AGENTS.md`. A second guide beside the first is the drift this requirement ends.
8. **Exceptions for secrets are named**: some secrets have to be readable by every branch, such as a read-only registry login for the jobs of a pull request. `.quality/agents.yml` lists each with one sentence why everyone who may push may read it. Every other secret belongs into an environment that only the default branch or a version tag may use. A finding names the secret, quality never asks for its value.
9. **Push rules are judged by what they do**: quality plays a fixed list of commands against the `deny`, `ask` and `allow` entries, as Claude Code matches them, and compares the answers. The list of commands comes from the list of rights the skills repository keeps. A search for the text of an entry would accept a list that looks right and lets `git push origin main` pass.
10. **What never becomes a rule**: a search for sentences that contradict the settings (a machine would have to understand prose, a word search raises false alarms; decision 2 solves it), headings, length or wording of a repository's own part, and the names of branches, which requirement 034 settles for every repository.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 033"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🧾 A · One text"]
        A1["📝 Common part from core's guide"] --> A2["⚙️ quality export agents"]
        A2 --> A3["🔍 repo.agents.guide, and coding.make-missing-target reads the guide"]
        A3 --> A4{"🧪 Unit and integration green?"}
        A4 -- "🔴 no: fix" --> A1
    end
    A4 -- "🟢 yes" --> B1
    subgraph B["🔒 B · Locks on GitHub"]
        B1["🌐 repo.agents.branch-lock"] --> B2["🔑 repo.agents.open-secret"]
        B2 --> B3{"🧪 Green on recorded answers?"}
        B3 -- "🔴 no: fix" --> B1
    end
    B3 -- "🟢 yes" --> C1
    subgraph C["🚦 C · Push rules"]
        C1["📜 List of rights of the skills repository"] --> C2["🎬 repo.agents.push-rules plays the commands"]
        C2 --> C3{"🧪 Same answers as Claude Code?"}
        C3 -- "🔴 no: fix" --> C2
    end
    C3 -- "🟢 yes" --> D1
    subgraph D["📦 D · Rollout"]
        D1["📥 One pull request per repository, core first"] --> D2{"💬 Operator feedback on the first one?"}
        D2 -- "✏️ changes" --> A1
    end
    D2 -- "👍 fits" --> E1["🏁 Review, commit with operator OK, hand-over"]
```

## Acceptance Criteria

### Switch

- [ ] Without `.quality/agents.yml` no `repo.agents.*` rule reports a finding.
- [ ] A change that deletes `.quality/agents.yml` is still judged by all of them.
- [ ] `.quality/agents.yml` with an unknown key, a repeated key or an exception without a reason stops the check with exit 2 and names the entry.

### Common text

- [ ] `quality export agents --write` puts the common part between the marker lines of `AGENTS.md`, creates the file where there is none, and leaves every byte outside the markers as it was; a second run changes nothing.
- [ ] A file with one marker, two pairs or the markers in the wrong order is refused with exit 2 and stays as it was.
- [ ] `repo.agents.guide` reports a missing `AGENTS.md`, a missing part and a part that differs from the export, and nothing for a change outside the markers.
- [ ] `repo.agents.guide` reports a `CLAUDE.md` or `GEMINI.md` that holds more than a title and the line naming `AGENTS.md`, also where the rest stands on that line or behind `#`.
- [ ] The common part names no person, machine, path below a home folder or account, checked by a second reader and recorded in the commit message.

### Dead commands

- [ ] `coding.make-missing-target` reports a `make` target that `AGENTS.md`, `CLAUDE.md` or `GEMINI.md` names in a code span or a shell block and no makefile of the repository defines, on the line that names it, and stays quiet for a target an included makefile defines. It needs no switch.
- [ ] It reads the calls with the reader that already checks scripts and workflows, not with a second one, and stays quiet for a placeholder such as `make <target>` and for `make` in prose.
- [ ] A relative link of the guide whose file the repository does not hold is a finding of `clean.markdown-broken-link`, proven by a test on `AGENTS.md`; no second rule reports it.

### Locks on GitHub

- [ ] `repo.agents.branch-lock` (only with `--github`) reports a branch and a version tag (`v` and a digit) that somebody can change whom the repository does not name, tested on recorded answers of branch protection and of rulesets. Requirement 035 says what is locked, who may pass and which refs stay free.
- [ ] It reports nothing about tags for a repository without a version tag.
- [ ] An answer GitHub refuses, or a lock GitHub does not offer for the repository, is `not_covered` with the reason, never a pass.

### Secrets

- [ ] `repo.agents.open-secret` (only with `--github`) reports each secret stored for the whole repository that `.quality/agents.yml` does not except, by its name.
- [ ] It also reports a secret the organization shares with the repository, since every branch can read that one too.
- [ ] The file of the checked side counts, so the pull request that adds an exception is green before its merge.
- [ ] An exception for a secret that does not exist is reported, so the list stays true, unless GitHub refuses one of the lists.
- [ ] No request of quality can return the value of a secret: a test fails when another endpoint than the two lists of names is asked.

### Push rules

- [ ] `repo.agents.push-rules` reports a settings file that lets one of these pass: a push to the default branch, a forced push, a push or deletion of a version tag, a merge of a pull request, a release.
- [ ] It reports a settings file under which an agent in the cloud cannot commit on its own branch, by `deny` or by `ask`, since nobody answers there; also for a commit whose message holds the word push. An agent there hands in a package and needs no push. Open: the same file serves the laptop, where the operator is asked before every commit, so the first repository has to show where that question stands.
- [ ] The answers for a table of entries and commands equal those of Claude Code, recorded once per supported version.

### Tests

- Unit: the marker reader, the settings reader, each online rule on recorded answers, the matcher of the push rules.
- Integration: `quality export agents --write` and `quality check` on a fixture repository with and without the switch.
- E2E: the first pull request in core, with the operator's feedback on the text, before any other repository follows.
