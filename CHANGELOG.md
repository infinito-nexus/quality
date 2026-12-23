# Changelog

## [Unreleased]

Added:

- Rules: *test.presence-assertion* flags each assertion that only finds text in a repository file
- Rules: *ux.\** flags raw px or colours, unlabelled icon buttons, word buttons, missing button states, off-token control heights and vague CLI errors
- Score: `--ux` and the ✨ UX field, weighted like architecture
- Score: `--legal -` and `--architecture -` for a caller that measures neither
- Score: *quality check* measures the UX value of a change people see
- Review: lens *ux* takes the agent's judgement and refuses a wrong answer
- Release: `make rendered` compares pages by picture, axe-core and layout
- Export: *quality export agents* writes the common part of *AGENTS.md*
- Rules: *repo.agents.\** checks that part, the locks of branches and version tags, open secrets and labels
- Rules: *convention.branch-name* knows six prefixes, *cloud/* is none of them
- Rules: those on test files know the tests an Ansible role holds in its *tests/*

Fixed:

- DB: the run that fetches a missing bundle no longer refuses it as future
- Image: osv-scanner reads OCI layout directories and images with JAR files
- Rules: *test.value-pinning* passes a file the test wrote through `open` or a path expression
- Audit: `prepare` creates its run folder through the output directory it checked
- Rules: a comment mark inside a string hides no line of an inline script or style
- Rules: a regex of `.quality/comments.yml` that only Rust refuses is named with its key
- Rules: a Python file in another encoding stops no check, its nochecks count
- Rules: YAML more than 100 levels deep or with an endless alias is a finding, not an internal error
- Waivers: an entry or a nocheck of a GitHub bot rule is not stale outside GitHub
- Waivers: a check names every stale entry at once, not only the first
- Tools: the quick ones may run 300 s instead of 60 or 120 s, so a busy machine kills none
- Rules: *clean.default-value* takes about half the time on Python files
- Review: lens *ux* refuses a message that holds a link, a tag or an @name
- Release: `make rendered` refuses root, where the browser has no sandbox
- Launcher: a job whose place in the queue is taken fails alone
- SARIF: a file whose name is no UTF-8 is written like any other

Upgrade notes:

- From v1.5.0 or older: grant the job that calls *quality.yml* the permissions `actions: read`, `contents: read` and `security-events: write`, else the run ends as `startup_failure` without a failed check

## [1.7.0] - 2026-12-21

Added:

- Rules: *quality.generic* ports the first wave of core's generic checks
- Rules: *clean.inline-shell-script* flags shell scripts written inside YAML
- Export: *quality export* writes tool configs from the rule catalogue
- Export: drift between a tool config and the catalogue is reported
- Comments: a short file header and a one-line docstring summary are accepted
- Waivers: a declared directive no longer counts as an unused nocheck

Changed:

- Legal: *legal.license-declared* is raised to high

Fixed:

- Rules: *test.text-presence* reports a named file's absence assertion
- Rules: *test.text-presence* no longer reads match captures as presence
- Rules: *clean.inline-shell-script* reads quoting, nesting and here-strings
- Ledger: an accepted finding holds only for its own repository
- Ledger: rows stay bound to the reviewed revision and to CR line ends
- Security: accepted MEDUSA findings keep their exact line and line breaks
- Security: the scan's git runs without an inherited repository location
- Audit: the release range starts at the verified tag's commit
- DB: a read-only legacy bundle is copied and a missing one is fetched
- Web: login flows are single-use and the session table is capped
- Web: the OIDC token exchange is bounded by the HTTP timeout
- Lint: *actionlint* honours only the self-hosted runner labels of its config
- Lint: CRLF files are read with LF line ends for the comment caps
- Legal: code (c) and NOTICE-named holders no longer trip foreign-copyright
- Package: the export package ships in the wheel

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): rules, ledger, audit, export

## [1.6.0] - 2026-12-19

Added:

- Rules: *clean.inline-sql* flags SQL statements written inline in DB calls
- Rules: *clean.inline-style* and *clean.inline-handler* flag inline CSS, JS
- Rules: *clean.inline-shell-logic* flags shell logic in workflow run blocks
- Rules: *clean.duplicate-port* defines each port in one place
- Rules: *clean.duplicate-id* flags repeated user and group ids in Dockerfiles
- Rules: *test.fixture-copy* flags fixtures that copy a static file
- Rules: *test.value-pinning* flags tests that restate repository config
- Rules: *test.declares-inputs* runs passledger lint
- SARIF: *quality check --all --sarif* writes one code scanning run per tool
- Report: a clone finding names every other side of the clone
- Score: the score block prints branch and history awareness
- Score: *--pr-table* prints a per-commit table for pull request bodies
- Bots: Dependabot updates are grouped weekly and wait a cooldown

Changed:

- Rules: text-presence findings take no waivers; unwaivable rules refuse them
- SARIF: waived findings leave the code scanning upload
- Audit: a docs-only range is audited when a file or doc chain reaches it

Fixed:

- Rules: shell, heredoc, markup, Jinja and glob scans stay linear in input
- Rules: PCRE2 patterns are bounded against hostile lines
- Rules: a timed-out tool chunk reruns in halves instead of failing the run
- Check: tool threads and parallelism follow the available memory
- Check: SIGTERM kills tool processes and cleans up temporary directories
- Security: MEDUSA findings keep YAML line numbers and accepted rows
- Audit: runs are bound to their tree; accept commands stay exact
- Release: the tag is verified with the default branch's gate and signers
- Web: login flows are signed; renders, quotas and report storage are bounded
- Web: stored reports are charged their real inode cost
- Install: build backend and runtime dependencies are pinned by hash

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): rules, audit, web, SARIF

## [1.5.0] - 2026-12-01

Added:

- Bots: *repo.bots.missing-config* flags a missing bot file or default owner
- Bots: *repo.bots.config-drift* flags a bot file that differs from its export
- Bots: *quality export coderabbit* or *dependabot* prints or writes the file
- Bots: *quality check --github* reads check runs and security settings
- Bots: *repo.bots.missing-evidence* flags a required bot without a check run
- Bots: *repo.bots.setting-off* flags a GitHub security setting left off
- Bots: *quality bots apply --repo* switches those settings on
- Bots: *.quality/scanning.yml* opts a tool out, each entry with a reason
- Rules: *clean.embedded-code* flags code handed to an interpreter as text

Changed:

- Rules: *clean.inline-script* also measures YAML and Dockerfile scripts

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): bot baseline, embedded code

## [1.4.0] - 2026-11-30

Added:

- Rules: *version.spot-drift* flags a copy that differs from its source pin
- Rules: *version.spot-literal* flags a copy kept as a literal
- Rules: *version.duplicate-literal* hints at one version in several files
- Rules: *rules/spot.yml* lists the source and copy pairs

Fixed:

- Rules: *duplicate-key* no longer flags distinct YAML keys with escapes
- Rules: version rules keep every semver prerelease, end at a platform suffix
- Database: a failed *quality db update* names the masked Trivy error
- CI: the first push of a branch compares against its merge base
- Audit: the release scope follows nested includes and ignored submodules
- Audit: deleted paths and included manifests count in the release scope

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): version rules, audit, CI

## [1.3.0] - 2026-11-28

Added:

- Audit: *kvb-quality-audit* runs a release security audit of a tag range
- Audit: the pinned Cloudflare audit method, checked by sha256 per file
- Audit: *audit.py prepare* plans the range; *attest* writes the verdict
- Audit: MEDUSA findings seed it; traced rejections become waiver rows
- Audit: one attestation per tree with tokens, minutes and coverage

Fixed:

- Packaging: the wheel ships the *quality.image* subpackage again

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): release audit, packaging

## [1.2.0] - 2026-11-27

Added:

- Image: *quality image* scans local images offline, Trivy plus osv-scanner
- Image: *quality image report* gives one row per image, joining mirrors
- Image: rule *security.vulnerable-image*; it never pulls an image
- Database: *quality db update* also fetches Trivy's Java database

Fixed:

- Database: *quality db update* replaces a read-only bundle without an error

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): image scan, database

## [1.1.0] - 2026-11-27

Added:

- Rules: twelve pattern rules from core's generic lints, on added lines
- Rules: *security.workflow-fork-checkout* and *security.sudo-preserve-env*
- Rules: *coding.shell-or-true*, *coding.empty-except*, -latest runners
- Rules: workflow timeouts, syntax directives, codename tags, *timeout*
- Rules: private-use characters, line references, TODO without a link

Changed:

- Rules: *clean.default-value* flags a Dockerfile *ARG* with a real default

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): requirements

## [1.0.0] - 2026-11-26

Breaking:

- Score: *kvb-quality-score* prints one *Metrics:* block, one value per line
- Score: *--table* and the two-line output are gone
- Score: *--legal*, *--legal-blockers* and *--architecture* are required

Added:

- Score: legal and architecture lines; a legal blocker stops the commit
- Score: *--note metric=text* adds a marked note below the block
- Rules: *.quality/comments.yml* declares the directives of a repository
- Rules: *pragmas_allowed* lets declared tool pragmas pass
- Rules: *clean.em-dash* refuses an added em dash in every text kind

Upgrade notes:

- Callers of *score.py* pass the three new flags and read the new block

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): requirements

## [0.4.0] - 2026-11-26

Added:

- Skills: eight kvb-quality analysis skills, among them *kvb-quality-review*
- Install: *make install* sets up the skills and *kvb-quality-python*
- Package: *quality.agent* holds the helpers the skill scripts share
- Review: *exceptions.py* asks to confirm each added Exception comment
- Tests: live Playwright and e2e checks for the hosted scan stack

Fixed:

- Hosted scan: the scan image starts under the core CA trust wrapper

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): requirements

## [0.3.0] - 2026-11-26

Added:

- Rules: *test.text-presence* flags tests that only check a file holds text
- CLI: *--rule* runs only the named rules; an unknown id exits 2
- Waivers: a *.nocheck* file waives the soft rules it names in its folder

Fixed:

- Hosted scan: the role takes a free subnet and host port

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): requirements

## [0.2.0] - 2026-11-25

Added:

- CI: reusable *tool.yml* runs one bundled tool from the quality flake
- Distribution: every bundled tool is a package of the flake

Changed:

- CI: *quality-ref* is optional; the gate builds the commit it is called at

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): requirements

## [0.1.1] - 2026-11-25

Changed:

- Hosted scan: the scan image builds on *nixos/nix* 2.36.0

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): requirements

## [0.1.0] - 2026-11-25

Added:

- CLI: *quality check --staged*, *--base* and *--all* gate on new findings
- Rules: file, folder and inline script limits, defaults and clone detection
- Structural: ast-grep rules per language with a comment catalogue and waivers
- Security: gitleaks, hadolint, semgrep, trivy and osv-scanner adapters
- Legal: licence texts, copyright holders and registry licences, legal score
- Architecture: layer and cycle contracts via import-linter and depcruise
- Database: *quality db update* builds the offline vulnerability bundle
- Doctor: *quality doctor* names each missing or broken tool
- Distribution: Nix flake per system, PyPI package and an OCI image
- Hosted scan: *web-app-cst-quality-check* role, web app and egress proxy
- Web: interface in the language of the browser, switchable by *?lang=*
- CI: reusable quality gate workflow for other repositories

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): runner, rules, hosted scan
