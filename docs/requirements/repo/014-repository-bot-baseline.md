# 014 - Repository Bot Baseline

## User Story

As the maintainer of many GitHub repositories, I want quality to know which review, security and maintenance bots every repository needs, generate their configuration, switch on what the GitHub API allows and prove from GitHub that each bot is active, so that every public repository gets the same free coverage without per-repository setup and drift.

## Decisions (operator-confirmed 2026-11-28; do not re-litigate)

1. **Reference set**: the bots of koala73/worldmonitor PR 11478 and its repository (CodeRabbit, Greptile, Strix, Vercel, Dependabot, CODEOWNERS), plus CodeQL and OpenSSF Scorecard. Rejected 2026-11-29: OpenSSF Allstar (its hosted GitHub App is retired, see the ossf/allstar README; self-hosting needs an own GitHub App and a scheduled run, while `repo.bots.*` and Scorecard already check the same settings).
2. **Free for public only**: a bot is required only when it is free for public repositories and only on public repositories (decision 5ac6056c). The catalogue records `free_for_public` with a source URL and check date per bot. As of 2026-11-28 required: CodeRabbit, Dependabot, CODEOWNERS, CodeQL, Scorecard. Optional (opt-in): Greptile (free only after an application for non-commercial OSI-licensed projects), Strix (PR review only on the paid hosted platform; the free CLI needs own LLM tokens), Vercel (Hobby is non-commercial and blocks organization repositories). Rejected: every bot everywhere (paid plans per repository).
3. **Visibility**: public repositories get every required bot unless `.quality/scanning.yml` disables it with a reason; private repositories get AI bots only by opt-in there (decision e2bc26f8); Dependabot and CODEOWNERS apply to private ones too. quality reads the visibility from the GitHub API; without a token the online rules report `not_covered`, never a guess. Rejected: AI bots on private repositories by default (code leaves for third parties).
4. **One opt-out file**: `.quality/scanning.yml`, shared with requirement 013 and Skills: `tools: {<name>: {enabled: <bool>, reason: <text>}}` plus `paths: {exclude: [...]}`; an entry without `reason` is refused.
5. **Two layers** (decision 6141536f, options 1 and 3; option 2, Allstar, dropped 2026-11-29 per decision 1): (a) rule family `repo.bots.*`, offline file rules plus online evidence rules that read check runs and settings with a read-only token; (b) `quality bots apply` switches on through the GitHub API what the API allows (vulnerability alerts, Dependabot security updates, secret scanning with push protection, private vulnerability reporting) and opens one pull request with the generated files. It plans by default (`--dry-run`); a write needs `--apply` and runs only as an operator row outside the sandbox. Rejected: a README checklist set up by hand (drifts per repository); no SaaS bots at all (loses free review coverage on public code).
6. **Generated configs**: `quality export <coderabbit|dependabot>` writes the files from the catalogue; `repo.bots.config-drift` fails when a repository's file differs. The Dependabot default is weekly version updates for every ecosystem, grouped per ecosystem for minor and patch updates; a major update comes as a pull request of its own, so one major never holds back the auto-merge of a group. Revised 2026-12-12 (decision 54c9254d, "change the rule for all"): the language ecosystems (`pip`, `npm`, `composer`, `gomod`, `cargo`, `bundler`) moved from security updates only to version updates, because security-only froze pinned versions with no advisory (backup-docker-to-local PR 29). Before that, since 2026-11-29, only `docker`, `docker-compose` and `github-actions` had version updates. CODEOWNERS is checked for existence and a default owner, never generated.
7. **App installation stays manual**: installing a GitHub App needs the operator's click; `quality bots apply` lists each missing installation as an operator step with its install URL.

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
    CF -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, hand-over to Skills"]
```

## Acceptance Criteria

### Catalogue

- [ ] `rules/bots.yml` lists the eight bots of decision 1, each with kind (app, file, native), `free_for_public`, source URL, check date, evidence (check-run app slug, file path or API setting) and `required_for` (public or opt-in).
- [ ] A unit test fails when an entry with `free_for_public: false` is `required_for: public`.

### Offline rules

- [ ] `repo.bots.missing-config` reports a public repository without `.github/dependabot.yml`, `CODEOWNERS` or `.coderabbit.yaml`.
- [ ] `repo.bots.config-drift` reports a file that differs from `quality export <bot>`.
- [ ] A tool disabled in `.quality/scanning.yml` with a reason is reported as `not_covered`, not as a finding; an entry without a reason is refused with exit 2.

### Online rules

- [ ] `quality check --github` reads the repository visibility; without a token it reports every online rule as `not_covered`.
- [ ] `repo.bots.missing-evidence` reports a required app with no check run on the newest pull request's head, tested against recorded API responses. Scorecard's workflow runs on push to the default branch, on schedule and on `branch_protection_rule`, never on a pull request, so its `Scorecard analysis` check run is looked up on the default branch's head (`commit: default-branch` in `rules/bots.yml`); the PR review bots and CodeQL stay on the pull request head.
- [ ] `repo.bots.setting-off` reports vulnerability alerts, Dependabot security updates, secret scanning, push protection or private vulnerability reporting that are off.

### Apply

- [ ] `quality bots apply --repo <owner/name>` without `--apply` prints the planned API calls and the config pull request and writes nothing.
- [ ] With `--apply` it calls only the endpoints of decision 5 (b) and opens one pull request; missing app installations come out as operator steps with install URLs that `GET /apps/<slug>` resolves.

### Docs

- [ ] README lists the bot catalogue, `.quality/scanning.yml` and the operator steps, with the check date of each `free_for_public` value.

### Tests

- Unit: catalogue schema, the free-for-public guard, the opt-out schema, export drift, the visibility branches.
- Integration: recorded GitHub API responses for evidence, settings and an apply dry-run.
- E2E: on the public quality repository, `quality check --github` shows every required bot active, `quality bots apply --dry-run` plans nothing after setup, and the operator checkpoint shows screenshots of a test pull request with the CodeRabbit and CodeQL checks and of the default branch's head commit with the Scorecard check.
