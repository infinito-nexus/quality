# Agents and skills

## Agent repositories

A repository in which agents work says so with `.quality/agents.yml` ([requirement 033](../requirements/repo/033-agent-guide.md)); an empty file is enough. Without it no `repo.agents.*` rule reports a finding, and a change that deletes it is still judged. `repo.agents.guide` and `repo.agents.push-rules` run in every mode. The others ask GitHub, so they run only with `quality check --github` and a token; a read GitHub refuses is `not_covered`, never a pass.

- `repo.agents.guide` (`medium`): every such repository holds one `AGENTS.md`, whose common part, `rules/agents.md`, is the same everywhere. `quality export agents` prints it, `--write` puts it between two marks behind the `# ` title of `AGENTS.md`, or at the top without one, creates the file where there is none and leaves everything outside the marks as it was. The rule reports a missing file, a missing part and a part of another release, so a new text reaches a repository with the quality release it pins. A `CLAUDE.md` or `GEMINI.md` beside it holds nothing but a title and one line that is `AGENTS.md`, the import `@AGENTS.md` or a link to it, with `Read`, `See` or `Follow` before it where you like; anything more is a finding.
- `repo.agents.branch-lock` (`high`, [requirement 035](../requirements/repo/035-lock-exceptions.md)): somebody the repository does not name can merge into, push to or delete the default branch or a branch below `release/`, can overwrite or delete another branch, or can set, move or delete a version tag (`v` and a digit). Of the versions nobody has set yet it checks the next major one. A lock counts only when everybody who may pass it stands under `spared`. A deploy key does not count, nor does somebody who may pass the lock of another branch or a tag only in a pull request. Rulesets hold the lock. Branch protection is read for the default branch only, and its list of who may push proves nothing about administrators. Branches below `dependabot/` and `update/` stay free, because bots renew them with a forced push, and so does what matches `free_refs`, but never the default branch or a release branch. `open_locks` names what a repository leaves open on purpose: `merge`, where an app or everybody who may push merges pull requests, and `branch-deletion`, where merged branches go by themselves; no other lock can stay open. GitHub shows branch protection and bypass actors only to a token with administration or write access. Without one the rule proves that a lock is there, not who may pass it, and says so as `not_covered`:

```yaml
spared:
  - account: octocat
    reason: Merges and releases.
  - account: merge-app[bot]
    reason: Merges what octocat approved with the label.
free_refs:
  - ref: refs/tags/v0.0.0-nightly
    reason: Moves with every nightly build.
open_locks:
  - lock: branch-deletion
    reason: GitHub deletes a branch once it is merged.
```

- `repo.agents.labels` (`low`): the repository holds the labels all of them share, `🤖 Agent`, `🚑 hotfix`, `🎯 90/5`, `🚧 blocked`, `🔴 major`, `🟡 minor` and `🟢 patch`. A finding names the command that creates the missing one; other labels do not matter.
- `repo.agents.push-rules` (`high`): `.claude/settings.json` lets an agent push to the default branch, force a push, set or delete a version tag, merge a pull request or release without a question. Quality plays the calls under `push_rules` in `rules/bots.yml` against the `deny` and `ask` entries, as the [documentation of Claude Code](https://code.claude.com/docs/en/permissions) says they match, and names each call that neither of them stops. The other way round it names each call under `cloud_rights` that one of them stops: `git add` and `git commit`, the latter also with the word push in its message, since nobody in the cloud answers a question. That an agent on a laptop asks before every commit stands in the common part of `AGENTS.md`, not in `.claude/settings.json`. `allow` and the permission mode count for nothing, since a mode without questions runs what no entry stops. With a `sandbox` that is on, an entry of `ask` for every command, such as `Bash`, stops none, because sandboxed commands then run without a question unless `autoAllowBashIfSandboxed` is `false`. Of the names a default branch may have, `main` and `master` are played. A hook, the commands a sandbox excludes, the settings of a user and those of an organization are not seen, a missing file stops nothing and is a finding too, a connector is played under the name `github` only, and the PowerShell tool is not played, and a list is no lock: the same program behind a path or in `sh -c` gets past it, which is what `repo.agents.branch-lock` is for.
- `repo.agents.open-secret` (`high`): a secret of the repository, or one the organization shares with it, lies outside an environment, so a workflow on any branch can read it. Quality asks only for the lists of names. A secret that every branch has to read stands in the file with the reason, and an entry whose secret is gone is reported:

```yaml
open_secrets:
  - name: DOCKERHUB_TOKEN
    reason: Read-only login, so the jobs of a pull request do not run into the pull limit.
```

## Skill repositories

A repository that brings skills for agents keeps each one as `skills/<name>/SKILL.md` ([requirement 043](../requirements/rules/043-skill-form-and-place.md)). Two rules read them in every mode. A repository without such a file needs no setting, and only a tracked file in one of the folders where skills are installed gets a finding there.

- `repo.skills.form` (`medium`): the page has the form of the [open specification](https://agentskills.io/specification), so any agent can load it. It starts with a YAML frontmatter between two lines `---`, without a byte order mark in front. `name` is the one of the folder and holds 1 to 64 characters, only `a` to `z`, `0` to `9` and single hyphens between them. `description` holds 1 to 1024 characters, `compatibility`, where it is there, 1 to 500. The page has at most 500 lines. A folder without `SKILL.md` beside a skill is a finding too, and so is a frontmatter that holds a YAML tag, repeats a key or is over a limit of the settings files. No text of the page is printed.
- `repo.skills.place` (`medium`): no tracked file lies below `.claude/skills/`, `.agents/skills/` or `.codex/skills/`, where skills are installed; a link from there into `skills/` is fine. Every folder below `skills/` starts with the prefix the repository names in `.quality/skills.yml`, because an installer that clears its own prefix deletes the skills of another repository with the same one. Without the prefix one finding shows the line to add:

```yaml
prefix: my-project-
```
