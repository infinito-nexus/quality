# 016 - Version SPOT Drift

## User Story

As the maintainer of repositories that pin one tool version in several places, I want quality to report a version that is pinned twice and can drift apart, so that one source of truth carries each version and an automatic update (Dependabot) can never leave a copy behind.

## Decisions (operator-confirmed 2026-11-29; do not re-litigate)

1. **Pair catalogue** (pick "Pair catalogue + generic hint"): `rules/spot.yml` lists known pairs of a source (a package manifest or lockfile entry, such as `@playwright/test` in `package-lock.json`) and its copies (a container image whose tag carries the same version, such as `mcr.microsoft.com/playwright:v<version>-<suffix>`). `version.spot-drift` (medium) fails when a copy's version differs from the source; `version.spot-literal` (medium) fails when a copy is a literal at all, since only a derived value follows the source automatically.
2. **Generic hint**: `version.duplicate-literal` (low) reports one version literal (`\d+\.\d+\.\d+`) of one name repeated in two or more tracked build files (Makefile, Dockerfile, `*.env*`, compose, workflow, shell); changelogs, documentation, lockfiles and translations stay out.
3. **Derived is clean**: a copy computed from the source at build time (as gui's `scripts/e2e/playwright-build.sh` reads `apps/web/package-lock.json`) is no finding.
4. **First case**: the gui failure of 2026-11-29 (Playwright image v1.64.1 in Makefile, Dockerfile ARG default and env.example, `@playwright/test` 1.65.1) is the first fixture, both drifted and derived.
5. **Core checks out of scope**: moving core's generic pin checks into quality is requirement 017 (pick "016 SPOT, 017 move").

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 016"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔗 A · Pair catalogue"]
        A1["🗂️ rules/spot.yml with the Playwright pair"] --> A2["📄 version.spot-drift and spot-literal"]
        A2 --> A3{"🧪 gui fixture: drifted fails, derived passes?"}
        A3 -- "🔴 no: fix" --> A1
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["🔎 B · Generic hint"]
        B1["📄 version.duplicate-literal over build files"] --> B2{"🧪 Noise on quality, core, gui below 10 hints each?"}
        B2 -- "🔴 no: fix" --> B1
        B2 -- "🟢 yes" --> BF{"💬 Operator feedback on the hint list?"}
        BF -- "✏️ changes" --> B1
    end
    BF -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, hand-over to Store"]
```

## Acceptance Criteria

### Catalogue

- [x] `rules/spot.yml` holds the Playwright pair with the npm source and the image copy pattern; a schema test refuses a pair without source or copy.

### Rules

- [x] On a fixture of gui's drifted state, `version.spot-drift` names Makefile, Dockerfile and env.example with 1.64.1 against 1.65.1.
- [x] On the same fixture with equal versions, `version.spot-literal` still reports the three literals.
- [x] On a fixture of gui's derived state, neither rule reports anything.
- [x] `version.duplicate-literal` reports a version repeated in a Makefile and a workflow, and ignores CHANGELOG.md and lockfiles.

### Tests

- Unit: catalogue schema, version extraction from npm, pip and image tags, the three rules.
- Integration: `quality check --all` on the drifted and derived gui fixtures.
- E2E: `quality check --all` on gui main after its fix reports no SPOT finding; the hint count on quality, core and gui goes to the operator checkpoint.
