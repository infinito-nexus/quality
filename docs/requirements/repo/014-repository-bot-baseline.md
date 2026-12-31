# 014 - Repository Bot Baseline

## User Story

As the maintainer of many GitHub repositories, I want quality to know which review, security and maintenance bots every repository needs, generate their configuration, switch on what the GitHub API allows and prove from GitHub that each bot is active, so that every public repository gets the same free coverage without per-repository setup and drift.

## Decisions (operator-confirmed 2026-11-28; do not re-litigate)

1. **Reference set**: the bots of koala73/worldmonitor PR 11478 and its repository (CodeRabbit, Greptile, Strix, Vercel, Dependabot, CODEOWNERS), plus CodeQL and OpenSSF Scorecard. Rejected 2026-11-29: OpenSSF Allstar (its hosted GitHub App is retired, see the ossf/allstar README; self-hosting needs an own GitHub App and a scheduled run, while `repo.bots.*` and Scorecard already check the same settings).
2. **Free for public only**: a bot is required only when it is free for public repositories and only on public repositories (decision 5ac6056c). The catalogue records `free_for_public` with a source URL and check date per bot. As of 2026-11-28 required: CodeRabbit, Dependabot, CODEOWNERS, CodeQL, Scorecard. Optional (opt-in): Greptile (free only after an application for non-commercial OSI-licensed projects), Strix (PR review only on the paid hosted platform; the free CLI needs own LLM tokens), Vercel (Hobby is non-commercial and blocks organization repositories). Rejected: every bot everywhere (paid plans per repository).
3. **Visibility**: public repositories get every required bot unless `.quality/scanning.yml` disables it with a reason; private repositories get AI bots only by opt-in there (decision e2bc26f8); Dependabot and CODEOWNERS apply to private ones too. quality reads the visibility from the GitHub API; without a token the online rules report `not_covered`, never a guess. Rejected: AI bots on private repositories by default (code leaves for third parties).
4. **One opt-out file**: `.quality/scanning.yml`, shared with requirement 013 and Skills: `tools: {<name>: {enabled: <bool>, reason: <text>}}` plus `paths: {exclude: [...]}`; an entry without `reason` is refused.
5. **Two layers** (decision 6141536f, options 1 and 3; option 2, Allstar, dropped 2026-11-29 per decision 1): (a) rule family `repo.bots.*`, offline file rules plus online evidence rules that read check runs and settings with a read-only token; (b) `quality bots apply` switches on through the GitHub API what the API allows (vulnerability alerts, Dependabot security updates, secret scanning with push protection, private vulnerability reporting) and opens one pull request with the generated files. It plans by default (`--dry-run`); a write needs `--apply` and runs only as an operator row outside the sandbox. Rejected: a README checklist set up by hand (drifts per repository); no SaaS bots at all (loses free review coverage on public code).
6. **Generated configs**: `quality export <coderabbit|dependabot>` writes the files from the catalogue; `repo.bots.config-drift` fails when a repository's file differs. The Dependabot default is weekly version updates for every ecosystem, grouped per ecosystem for minor and patch updates; a major update comes as a pull request of its own, so one major never holds back the auto-merge of a group. Revised 2026-12-12 (decision 54c9254d, "change the rule for all"): the language ecosystems (`pip`, `npm`, `composer`, `gomod`, `cargo`, `bundler`) moved from security updates only to version updates, because security-only froze pinned versions with no advisory (backup-docker-to-local PR 29). Before that, since 2026-11-29, only `docker`, `docker-compose` and `github-actions` had version updates. Since 2026-12-24 (no separate decision was taken) the export reads which ecosystem a manifest belongs to from the settings of `repo.bots.dependabot-coverage` ([requirement 017](../rules/017-generic-checks-from-core.md)), so an exported file covers every manifest that rule asks for. CODEOWNERS is checked for existence and a default owner, never generated.
7. **App installation stays manual**: installing a GitHub App needs the operator's click; `quality bots apply` lists each missing installation as an operator step with its install URL.
8. **Operator label gate** (added 2026-12-14, decisions 5030cb03 and 96886689, after a cross-repository auto-merge audit found same-repository pull requests merging without review in cosmos and horizon): a pull request merges automatically only after the label `operator-approved`, set by the operator. The merging workflow itself verifies both before it merges: the label and that the operator applied it (for example `github.event.label.name` and `github.event.sender.login` of a `labeled` event, or the label event's actor from the issue events API). A workflow that merges without testing the label and its actor is a finding; quality also reports an open pull request whose label event actor is not the operator, as evidence after the fact. Rejected: auto-merge of any same-repository pull request; a check of the label alone, because a non-operator who applies it would get the merge before the evidence check sees the pull request.
9. **Workflow ownership** (added 2026-12-14): in the `CODEOWNERS` file GitHub uses, the last rule that matches each file under `.github/workflows/` names `@kevinveenbirkenbach`; a later broader line such as `* @someone-else`, or a later file line such as `/.github/workflows/release.yml @someone-else`, overrides an earlier workflows line for the files it matches, as GitHub applies the last matching pattern per file. Code-owner review is not required: the operator is the only code owner, and a required code-owner review would block the operator's own pull requests. Rejected: requiring code-owner review on every repository.
10. **Environment deployment policy** (added 2026-12-14): every GitHub environment that holds a secret or that a job with `id-token: write` uses has a deployment policy that restricts the refs in effect (revised 2026-12-18 by decision 9e7e0a83 and 2026-12-24 by decision fad8c9201b97fc76): custom branch or tag patterns. `protected_branches: true` never counts, because it lets every protected branch deploy, and a protection of every branch, as `repo.agents.branch-lock` asks for, then hands the secrets or an OIDC token with the environment subject to each of them. A branch release environment gets a branch policy; an environment of a tag-push release gets a tag policy such as `v*.*.*`, because a default-branch-only policy would stop the tag-push release. The quality `pypi` environment got the tag policy `v*.*.*` on 2026-12-14. Rejected: any policy that is not null, as before 2026-12-18; `protected_branches: true` while the release branch is protected, as before 2026-12-24; asking GitHub how wide the protection is, since it does not say which rulesets count.
11. **Pinned merge** (added 2026-12-14, revised 2026-12-15 by decision 7f4e66c6): every merge call runs in the job of the operator's `labeled` event and is pinned to the head the pull request had when the operator applied the label, with `gh pr merge --match-head-commit <sha>` or the merge API's `sha`, the value taken from that event (`github.event.pull_request.head.sha`). A push after the label makes GitHub refuse the merge, so the operator labels the new head again; cosmos and horizon already merge this way. The pin proves approval, not testing, so the default branch also requires status checks (branch protection or a ruleset with required checks) and GitHub refuses a pinned merge until they pass on that head (revised 2026-12-18 by decision 9e7e0a83). That refusal holds only for an actor that cannot bypass the checks, so a merge call with `--admin` (or the API equivalent of an admin merge) is a finding, and so is a merge actor (the token's app or user) that may bypass them: a bypass actor of a ruleset with the required checks, or an administrator while branch protection does not enforce its rules for administrators (revised 2026-12-18 by decision 711abfad). The required checks guard only the default branch, so the merge job merges only a pull request whose base is the default branch, checked in the job (`github.event.pull_request.base.ref` against the repository's default branch) before the merge call; a merge job without that check is a finding (revised 2026-12-18 by decision 206fbfd3). A merge call without the pin, pinned to a head fetched again at merge time, or pinned to a value from any other event (for example `github.event.workflow_run.head_sha`), is a finding. Rejected: removing the label on every push (a merge run on the new head can still see the label before the removal job runs); recording the approved head in a comment or status (it needs a store no contributor can write, and quality cannot check that statically).
12. **Severity of 8 to 11** (added 2026-12-14): each breach is a `high` finding and never a separate hard block of `quality check --github`; a setting the token cannot read (HTTP 403) is `not_covered`, never a pass, as in decision 3.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 014"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["📚 A · Catalogue, offline rules, export"]
        A1["🗂️ rules/bots.yml with free_for_public and sources"] --> A2["📄 repo.bots.missing-config and config-drift"]
        A2 --> A3["🧾 quality export coderabbit, dependabot"]
        A3 --> A4{"🧪 Unit tests green?"}
        A4 -- "🔴 no: fix" --> A1
    end
    A4 -- "🟢 yes" --> B1
    subgraph B["🌐 B · Visibility and evidence"]
        B1["👁️ Visibility from the GitHub API, not_covered without token"] --> B2["✔️ Check runs and settings as evidence"]
        B2 --> B3{"🧪 Recorded API tests green?"}
        B3 -- "🔴 no: fix" --> B1
    end
    B3 -- "🟢 yes" --> C1
    subgraph C["🔧 C · Apply"]
        C1["📝 quality bots apply, dry-run by default"] --> C3{"🧪 Dry-run on the quality repository plans the expected calls?"}
        C3 -- "🔴 no: fix" --> C1
        C3 -- "🟢 yes" --> CF{"💬 Operator feedback with screenshots of a test PR's bot checks?"}
        CF -- "✏️ changes" --> C1
    end
    CF -- "👍 fits" --> E1
    subgraph E["🔒 E · Auto-merge standard"]
        E1["📄 repo.bots.workflow-owner, automerge-gate and merge-pin read the files"] --> E2["🌿 repo.bots.environment-policy and the label actor from the API"]
        E2 --> E3{"🧪 Unit and recorded API tests green?"}
        E3 -- "🔴 no: fix" --> E1
        E3 -- "🟢 yes" --> EF{"💬 Operator feedback on the findings of the audited repositories?"}
        EF -- "✏️ changes" --> E1
    end
    EF -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, hand-over to Skills"]
```

## Acceptance Criteria

### Catalogue

- [x] `rules/bots.yml` lists the eight bots of decision 1, each with kind (app, file, native), `free_for_public`, source URL, check date, evidence (check-run app slug, file path or API setting) and `required_for` (public or opt-in).
- [x] A unit test fails when an entry with `free_for_public: false` is `required_for: public`.

### Offline rules

- [x] `repo.bots.missing-config` reports a public repository without `.github/dependabot.yml`, `CODEOWNERS` or `.coderabbit.yaml`.
- [x] `repo.bots.config-drift` reports a file that differs from `quality export <bot>`.
- [x] A tool disabled in `.quality/scanning.yml` with a reason is reported as `not_covered`, not as a finding; an entry without a reason is refused with exit 2.

### Online rules

- [x] `quality check --all --github` reads the repository visibility; without a token it reports every online rule as `not_covered`.
- [x] `repo.bots.missing-evidence` reports a required app with no check run on the newest pull request's head, tested against recorded API responses. Scorecard's workflow runs on push to the default branch, on schedule and on `branch_protection_rule`, never on a pull request, so its `Scorecard analysis` check run is looked up on the default branch's head (`commit: default-branch` in `rules/bots.yml`); the PR review bots and CodeQL stay on the pull request head.
- [x] `repo.bots.setting-off` reports vulnerability alerts, Dependabot security updates, secret scanning, push protection or private vulnerability reporting that are off.

### Apply

- [x] `quality bots apply --repo <owner/name>` without `--apply` prints the planned API calls and the config pull request and writes nothing.
- [x] With `--apply` it calls only the endpoints of decision 5 (b) and opens one pull request; missing app installations come out as operator steps with install URLs that `GET /apps/<slug>` resolves: `test_apply_switches_on_every_setting_that_is_off_and_changes_no_other`, `test_apply_calls_only_the_catalogue_endpoints_and_opens_one_pull_request`, `test_unplanned_write_is_refused_before_it_leaves`, `test_missing_app_installation_is_an_operator_step_with_a_resolved_install_url`, `test_unresolvable_install_slug_stops_the_plan` (`tests/unit/bots/test_apply.py`).

### Auto-merge standard

- [x] `repo.bots.automerge-gate` reports a workflow that merges a pull request (`gh pr merge` or the merge API) without a condition on the label `operator-approved` and on the operator as the actor who applied it, tested on fixtures shaped like the cosmos, horizon and backup-docker-to-local workflows; a workflow that checks the label alone is reported, and one whose merge step needs the label and the operator as its actor produces no finding.
- [x] The online evidence reports an `operator-approved` label on an open pull request whose label event actor is not the operator, tested against recorded issue events.
- [x] `repo.bots.workflow-owner` reports a repository with `.github/workflows/` whose effective `CODEOWNERS` (the first of `.github/`, root and `docs/` that exists, as GitHub picks it) does not give every file under `.github/workflows/` to `@kevinveenbirkenbach` by the last rule matching that file; a later broader line such as `* @someone-else` after the workflows line is reported, a later `/.github/workflows/release.yml @someone-else` is reported for `release.yml`, and a repository without workflows is not.
- [x] `repo.bots.environment-policy` reports an environment with `deployment_branch_policy: null` that holds a secret or that a job with `id-token: write` uses, tested against recorded API responses; such an environment with `protected_branches: true` is reported too, whatever protection the branches have.
- [x] An environment of a tag-push workflow (`on.push.tags`) with only a branch policy is reported; with a tag policy such as `v*.*.*` it is not.
- [x] `repo.bots.merge-pin` reports a merge call without `--match-head-commit` or an API `sha`, a merge outside a job of the `labeled` event, and a pin whose value is not the head of that `labeled` event (`github.event.pull_request.head.sha` or a value derived only from it), for example a head fetched again at merge time or `github.event.workflow_run.head_sha`; a merge in the `labeled` job pinned to that event's head produces no finding. A repository with such a merge whose default branch requires no status checks (no branch protection or ruleset with required checks) is reported, tested on recorded API responses including a label applied before the checks of its head ran. A merge call with `--admin`, and a merge actor that may bypass the required checks (a ruleset bypass actor, or an administrator under branch protection that does not enforce administrators), are reported, tested on a workflow with `gh pr merge --admin --match-head-commit` and on recorded API responses with such a bypass actor. A merge job that does not check, before its merge call, that the pull request's base is the default branch is reported, tested on a workflow whose labeled job would merge into a maintenance branch.
- [x] The four rules report `high`, as `rules/security.yml` says, and an HTTP 403 on any of their API reads reports `not_covered`, tested on API responses with that status.

### Docs

- [x] `docs/ci/bots.md` lists the bot catalogue, `.quality/scanning.yml` and the operator steps, with the check date of each `free_for_public` value.
- [x] `docs/ci/bots.md` lists the auto-merge rules of decisions 8 to 11, the label `operator-approved` and why code-owner review is not required.

### Tests

- Unit: catalogue schema, the free-for-public guard, the opt-out schema, export drift, the visibility branches, the four auto-merge rules on workflow, `CODEOWNERS` and environment fixtures, the tag-policy case, the `not_covered` branches.
- Integration: recorded GitHub API responses for evidence, settings, an apply dry-run, environments, deployment policies, branch protection and rulesets with required checks, their bypass actors and administrator enforcement, and label events.
- E2E: on the public quality repository, `quality check --all --github` shows every required bot active, `quality bots apply --dry-run` plans nothing after setup, and the operator checkpoint shows screenshots of a test pull request with the CodeRabbit and CodeQL checks and of the default branch's head commit with the Scorecard check. On each audited repository, run in that repository's checkout with `--repo OWNER/NAME` (without it the online rules read `GITHUB_REPOSITORY`), `quality check --all --github --repo OWNER/NAME` reports the auto-merge findings of the 2026-12-14 audit that are still open, and quality's own `pypi` environment reports none.
