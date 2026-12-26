# 041 - Rights a Caller Gives

## User Story

As a maintainer of a repository whose workflows call other workflows, I want quality to report a calling job that gives fewer rights than the called jobs ask for, so that I learn it from a check and not from a CI that GitHub refuses to start.

## Decisions

None of them is the operator's. Every one is a proposal of an agent of 2026-12-24 and open until the operator confirms it.

1. **One rule beside its neighbour**: `coding.workflow-caller-rights` stands next to `coding.workflow-missing-file` in `rules/coding.yml`, with the same severity. The run that breaks is the whole workflow, not one job: since version 1.6.0 the shared workflow asks for `security-events: write`, and callers without it stood still without a single job. The code is `src/quality/generic/delivery/rights.py`, because `src/quality/generic` holds the 12 entries `clean.folder-items` allows.
2. **Rights are read as GitHub reads them**, each line by its [workflow syntax][syntax], its page on [reusing workflows][reusing] or the [parser it publishes][parser]:

    | What the files say | What it means | Source |
    | --- | --- | --- |
    | `permissions` on the job | They count for the job, those of the workflow do not | "first at the workflow level and then at the job level" ([syntax][calculated]) |
    | `permissions: {}` | No right at all | "disable permissions for all of the available permissions" ([syntax][scopes]) |
    | `read-all`, `write-all` | That access for every right, `id-token` too; `models` and `vulnerability-alerts` end at read. In a called workflow they do not ask for `code-quality` and `copilot-requests`, which the published parser does not compare | "`read-all` or `write-all` access for all of the available permissions" ([syntax][scopes]) |
    | `write` | Includes read | "`write` includes `read`" ([syntax][syntax]) |
    | A right that is not named while others are | None | "all of those that are not specified are set to `none`" ([syntax][scopes]) |
    | No `permissions` on either level | The default of the repository, which no file shows: no finding | "the called workflow will have the default permissions" ([reusing][keywords]) |
    | A call inside a called workflow | Rights only stay or shrink on the way down | "can only be the same or more restrictive in nested workflows" ([reusing][nested]) |
    | Depth | The caller and nine levels below it | "up to ten levels of workflows" ([reusing][limits]) |
    | A circle | Ends, and is no finding of this rule | "Loops in the workflow tree are not permitted" ([reuse][nesting]) |

3. **The `permissions` of a called workflow count even where each of its jobs has its own**: the published parser compares both with what the caller gives and refuses either. The documentation does not say it. Rejected: the jobs alone, since GitHub refuses the run all the same.
4. **A calling job without `permissions` hands on what it was given**: what the workflow below it asks for is then asked of the job above, which the finding names. A calling job with `permissions` is judged at its own line, so one gap gives one finding.
5. **The shared workflow travels inside the package**: `pyproject.toml` maps the package `quality.workflows` to `.github/workflows` and ships `quality.yml` of it, as it already ships `rules/` as `quality.rules`; `flake.nix` adds that one file to the source of the build, so the program and the image hold it too, and `service/nix/Dockerfile` copies it into the image the web app scans with. A checkout reads the file at its place. Rejected: a list of rights in the rule data, since a second copy drifts from the workflow.
6. **A call pinned to an older version than the installed one is not judged**: what an older file asks for is not in the package. Without this, a caller that pins 1.5.0, which asks for `contents: read` alone, would be reported although it runs. The version is read from the ref, `@v1.5.0`, or from the comment behind a full commit, `# v1.5.0`, `# tag=v1.5.0`, `# quality v1.5.0` or `# v1.5`, at the start of the comment on the line of the `uses:`; any other text and a comment behind a branch say nothing, and any other call is judged with the installed version, which the note names. Accepted cost: a caller on 1.6.0 or 1.7.0 that lacks the right is found once it pins the installed version, and a commit of an older version without such a comment is judged with the installed rights, although its run may start; the comment ends that. Rejected: a table of versions and rights, the second copy of decision 5.
7. **Any other call of another repository is passed over**: its rights are not in the files, and the check sends no request.
8. **A note names the jobs and shows the lines**: a finding holds only the fields of requirement 001 decision 23, so the text stands in the notes, as for `test.fixture-copy`. It holds names from a closed list of rights, paths of the repository and job ids; an id GitHub refuses, one with other signs than letters, digits, `-` and `_`, with 100 or more of them or with `__` in front, is never read. The summary names no note, since SARIF holds the summary alone, and says that the called jobs could ask for less, too. Rejected: the text in the finding, which would open the list of fields for every rule.
9. **The lines are the whole `permissions` of the job**: what it gives today and what is missing. A job without its own `permissions` would lose the rights of the workflow with the missing line alone. Where a called workflow says `read-all`, it asks for `id-token: read`, which no `permissions` can say: the lines hold `id-token: write`, the only level that satisfies GitHub, and the note says so, or `read-all` where that is enough.
10. **The finding stands at the `uses:` of the calling job**, also when a change touches only the called workflow, since that change stops the caller. A job and its YAML aliases are one text, so they give one finding, with the id of the first.
11. **`$/.github/workflows/X.yml` is read like `./.github/workflows/X.yml`**: GitHub now recommends this spelling for the same repository ([syntax][uses]).

[syntax]: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idpermissions
[calculated]: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#how-permissions-are-calculated-for-a-workflow-job
[scopes]: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#defining-access-for-the-github_token-scopes
[uses]: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_iduses
[reusing]: https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations
[keywords]: https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations#supported-keywords-for-jobs-that-call-a-reusable-workflow
[nested]: https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations#access-and-permissions-for-nested-workflows
[limits]: https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations#limitations-of-reusable-workflows
[nesting]: https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows#nesting-reusable-workflows
[parser]: https://github.com/actions/runner/blob/55f52e57985ab40b2bce0e5747564787525abaae/src/Sdk/WorkflowParser/Conversion/PermissionsHelper.cs

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📖 GitHub's pages and parser"] --> P2["📋 Requirement 041, all proposals"]
    end
    P2 --> A1
    subgraph A["🔍 A · Rule"]
        A1["🧮 Rights of each job and what it calls"] --> A2["📦 quality.yml inside the package"]
        A2 --> A3["💬 Note with jobs, right and lines"]
        A3 --> A4{"🧪 Each line of decision 2 has a pair?"}
        A4 -- "🔴 no: fix" --> A1
    end
    A4 -- "🟢 yes" --> B1
    subgraph B["🔭 B · Trial"]
        B1["🗂️ Run on other repositories"] --> B2{"🚦 Hit in a workflow that runs?"}
        B2 -- "🔴 yes: false alarm" --> A1
        B2 -- "🟢 no" --> B3{"💬 Operator feedback?"}
        B3 -- "✏️ changes" --> A1
    end
    B3 -- "👍 fits" --> E1["🏁 Review, merge with operator OK, release"]
```

## Acceptance Criteria

### Rights

- [x] For every line of the table in decision 2 the unit tests hold one pair of workflows that is reported and one that is not.
- [x] A right the called workflow names on its own level is asked for, also where each of its jobs has its own `permissions`.
- [x] A chain through calling jobs without `permissions` is reported at the first job that gives rights, up to nine levels below it; a circle ends.
- [x] A change of the called workflow alone reports the caller it stops.

### Shared workflow

- [x] A call of `infinito-nexus/quality/.github/workflows/quality.yml` is judged with the rights the packaged file asks for; the wheel, the build of the flake and the scan image of the web app hold the file, byte for byte the one of the repository.
- [x] A call pinned to an older version than the installed one, by its ref or the comment behind its commit, is not reported; one pinned to the installed version, to a branch or to a bare commit is.
- [x] A call of any other repository is not reported.

### Report

- [x] The note names the calling job, each missing right, the job that asks for it and its workflow, and the `permissions` the job needs; pasted into the job, they end the finding.
- [x] A job id GitHub refuses never reaches the output.

### Cost and trust

- [x] 1,000 workflows that call one another take less than 5 seconds.
- [x] No hit on infinito-nexus/core, kevinveenbirkenbach/skills, kevinveenbirkenbach/cosmos and this repository stands in a workflow that runs on GitHub.

### Tests

- Unit: every criterion of Rights, Shared workflow and Report on small workflow pairs, and the time of 1,000 workflows.
- Integration: `quality check --staged` and `--all` on a repository with one pair of workflows; the wheel holds the shared workflow and judges with it.
- E2E: `tests/e2e/test_host_vs_image.py`: the program and the image give the same report for one pair of workflows.
