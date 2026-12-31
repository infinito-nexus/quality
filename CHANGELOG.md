# Changelog

## [1.11.1] - 2026-12-31

Fixed:

- Rules: the rules on tests follow a method of a support module's class that
  starts a program, and no longer take its output for a repository text
- Rules: *test.value-pinning* no longer takes */proc*, */sys* or */dev* for
  a file of the repository
- Rules: *ux.cli-message* leaves alone a function that prints its caller's
  message behind a label

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): rules

## [1.11.0] - 2026-12-29

Added:

- Rules: *repo.skills.form* holds each skill against the open specification
- Rules: *repo.skills.place* keeps the skills of a repository at one place
- Rules: *repo.agents.push-rules* flags a right to push, merge or release
- Skills: *kvb-quality-explain* explains a finding without the code
- Skills: *kvb-quality-report* drafts the text on a scan for a customer
- Audit: the attestation names each scanner that took part
- Security: *security.py --json* names the linters that MEDUSA found

Changed:

- Database: trivy's come from *mirror.gcr.io* first, then from *ghcr.io*
- Audit: a scan that went without MEDUSA or one of its linters is refused
- Audit: it starts no scanner that lies in the repository it audits
- Audit: only one *prepare* or *attest* works in an output folder at a time
- Check: the three rules on tests take two thirds of the time
- Check: a stopped licence scan keeps the answers of its finished parts
- Hosted scan: the page of a finished scan shows its day
- Bots: *repo.bots.merge-signature* passes more right forms of the check
- Bots: it and *repo.bots.automerge-gate* see more ways past the check
- Bots: the lines it shows repair the workflow in three more cases
- Bots: the time it takes grows with the size of a workflow only
- Check: a *planned* waiver waits only as long as it waives no file
- Check: ruff reads lines as 320 wide for the order of imports alone
- Check: a message in a *--sarif* file holds each brace twice, as SARIF asks

Fixed:

- Audit: a refused run leaves no accept command of an earlier one behind
- Audit: a range that deletes or renames a document is audited
- Audit: a glob binds documents from the folder of its own file too
- Audit: it reads more spellings of a glob, and scripts marked as binary
- Audit: many lines with a bracket no longer slow it down
- Check, review, audit: git gets no folder of the repository on its *PATH*
- Skills: *kvb-quality-python* starts without the caller's *PYTHONPATH*
- Rules: *test.text-presence* sees more forms of work done before a test
- Rules: it follows a constant imported under another name
- Rules: it tells files of a build from committed ones in more forms
- Rules: a sourced script that counts with a blank sets the name as well
- Hosted scan: its fetch network leaves a range another role of core holds
- Database: an update goes on when one place never answers

Upgrade notes:

- Audit: put bandit, gitleaks, hadolint, semgrep and shellcheck on *PATH*
- Audit: remove an old attestation of the same tree and prepare again
- A repository with skills names their prefix in *.quality/skills.yml*
- Each folder in *skills* is a skill with a frontmatter that is valid YAML
- A tracked skill below *.claude/skills* or *.agents/skills* is a finding
- With *.quality/agents.yml* a missing *.claude/settings.json* is a finding
- So is each push, merge or release that file lets an agent do unasked
- A workflow that merges past the check of the signature can turn red
- A catalogue for *--rules* needs the new keys of *rules/tools.yml*:
  *line_lengths*, *part_files*, *place_timeout*, *db_repositories*
  and *java_db_repositories*
- MEDUSA and its linters no longer see the *PYTHONPATH* of the caller
- The hosted scan takes this version, and goes back, with its Ansible role

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): rules, skills, audit

## [1.10.3] - 2026-12-29

Fixed:

- Audit: it reads the range from checked copies of its objects alone
- Audit: more spellings of a glob in a script bind the document they name
- Audit: long lines and large repositories take less time and memory
- Check: a folder whose git config names another work tree is refused
- Check, review: no program or module of the scanned folder starts a tool

Upgrade notes:

- Audit: *--out* needs room for a copy of the range until the verdict
- Check: unset *core.worktree* in a folder it refuses, or set *GIT_WORK_TREE*

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): security

## [1.10.2] - 2026-12-28

Fixed:

- Audit: each object at both ends of the range holds the bytes of its id
- Audit: the diff of the plan names each changed submodule and reads no cache
- Audit: a document that a *{md,txt}* choice in a script names is never skipped
- Skills: a git config never points a check at another folder than the one read
- Check, review: a *trivy* or *medusa* of the scanned folder is never started

Upgrade notes:

- Audit: a clone it refuses for an object with other bytes needs a fresh clone
- Skills: a folder whose *core.worktree* names another is refused, unset it

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): security

## [1.10.1] - 2026-12-28

Fixed:

- Security: checks, audits, scores run no command from a folder's git config
- Security: git files that lie in a scanned tree do not make it a repository
- Skills: the added lines are read without a write to the index
- Skills: review, architecture and audit start no git of the scanned folder
- Skills: a relative entry of *PATH* never leads to a program of that folder
- Architecture: *principles.py* takes no *jscpd*, *lizard* settings from it
- Audit: the plan names the git calls agents may use, with their environment
- Audit: a document a symbolic link leads to is never skipped as docs-only

Upgrade notes:

- Update soon if you scan folders that others gave you with their *.git*
- Performance: *measure.py* still runs git as you set it up, for own trees only
- Audit: a clone whose own config sets a *gpg* program or trust needs *--range*
- Audit, score: nothing is fetched, a partial clone has to hold what they read

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): security

## [1.10.0] - 2026-12-28

Added:

- Rules: *repo.bots.merge-signature* flags a robot merge of an unverified commit
- Rules: *test.text-presence* flags web and shell tests of a missing text too
- Check: every check ends after ten minutes with exit 2 and names what was open
- Check: *check_seconds* and *--check-seconds* set that limit
- Check: the licence scan keeps its answers and reads a file only once
- Check: *--no-scan-store* goes without the kept answers
- Waivers: *planned: true* announces an entry before its file is there
- Audit: *--carry* takes over judgements on files that did not change

Changed:

- Audit: one verifier judges all findings of MEDUSA on one line
- Rules: *security.workflow-fork-checkout* names every line, not only the first
- Rules: an image a compose service builds itself needs no pin under its tag
- Rules: *coding.import-order* judges the order, not the width of a line
- Rules: *clean.prefix-groups* allows *call*, *cron* and *entry* in workflows
- Rules: the rules on automatic merges read scripts and conditions as GitHub
- Bots: patterns for branches are read as GitHub reads them
- Service: the docker image of the local stack stands in one file

Fixed:

- Rules: *test.text-presence* finds the same in every order of the files
- Rules: tests that read a file they or a build wrote are not reported
- Rules: a name that a sourced shell script sets is not called unassigned
- Rules: *clean.default-value* no longer reports *default null* in SQL
- Rules: *clean.inline-sql* passes a comment between the parts of a text
- Checks: texts and lists of thousands of parts no longer end a check
- Scan: a file scancode may have left early is named as unchecked
- Audit: an interrupted write leaves the earlier file whole

Version jumps:

- PyYAML 6.0.4 to 6.0.5, a security fix
- docker 29.10.1 to 29.10.2 and nixos/nix 2.36.0 to 2.36.1

Upgrade notes:

- A check over ten minutes needs *check_seconds* in *.quality/limits.yml*
- *check_seconds* takes 600 to 3000
- A workflow that merges without the check of the signature turns red
- Its finding shows the lines that repair it
- Read an audit with carried judgements with this version or a later one
- *quality check* refuses its default database folder inside the repository
- The hosted scan takes this version, and goes back, with its Ansible role

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): rules, checks, audit

## [1.9.0] - 2026-12-26

Added:

- Rules: *coding.workflow-caller-rights* flags a call with too few rights
- Rules: *.quality/defaults.yml* names where an empty default counts too
- Check: *--staged* names each rule it leaves to *--base* and *--all*

Changed:

- Rules: *coding.distro-codename-tag* knows eleven codenames and version keys
- Rules: *coding.empty-except* flags a named error that only passes too
- Rules: *clean.inline-shell-script* names the keyword it found
- Rules: *clean.default-value* passes an object made on its first use
- Rules: *security.workflow-fork-checkout* passes a job behind a trust gate
- Rules: *repo.bots.dependabot-coverage* reads *bun.lock* and *Containerfile*
- Export: *dependabot* writes each ecosystem the coverage rule asks for
- Images: base images are pinned by digest and Python packages by hash

Fixed:

- Settings: *waiver* and *files* of *pins.yml* are matched in linear time
- Settings: a glob with a line break at its end matches again
- Checks: large YAML, Dockerfiles and import lists no longer slow a check
- Checks: a manifest nested without measure no longer ends a check
- Scan: scancode leaves no folders in the temporary directory
- Rules: *coding.shell-lint* knows a function that a trap runs
- Rules: *clean.inline-sql* no longer reports *git update-ref*
- Waivers: an entry is not stale while a tool of its rule is switched off
- Bots: all pages of the branch rules are read, not only the first
- Review: a message with *Closes:#10* or a bold issue number is refused
- Skills: two review scripts ignore the git settings of the repository
- Audit: the MEDUSA scan of a large release may take six hours

Upgrade notes:

- A caller of *quality.yml* gives *actions: read* and *contents: read*
- The same caller gives *security-events: write* as well
- *waiver* in *pins.yml* takes no look-around and no backreference
- That *waiver* may expand to at most 1,000 steps
- Matching it may cost at most 2,000,000 steps over all lines read
- A regex of *pins.yml* or *comments.yml* holds at most 10,000 characters
- In *pins.yml*, *folder/\*\*/* names no file directly in the folder
- Run *quality export dependabot --write* where *config-drift* reports it
- Delete a *workflow-fork-checkout* waiver of a job behind the trust gate
- A dismissed alert of *workflow-fork-checkout* may open again
- The hosted scan takes this version together with its Ansible role

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): rules, settings, images

## [1.8.1] - 2026-12-24

Added:

- Rules: *security.unread-python* reports a changed Python file no rule can read
- Rules: *security.python-encoding* flags a coding line that hides other text

Changed:

- Rules: *legal.license-declared* judges each SPDX header and whole expressions
- Rules: *repo.bots.environment-policy* never counts "protected branches only"
- Security: MEDUSA starts five linters only, none from inside the repository
- Settings: a settings file over a size limit stops the check with exit 2
- Release: *make rendered* names the release tag it compares with

Fixed:

- Rules: a name bound twice hides no call of *eval*, of a shell or without TLS
- Rules: a YAML file with a tab behind a value is read, not skipped
- Rules: a large script on a slow runner is no false *security.partial-scan*
- Settings: a broken settings file ends in one sentence that names it
- Security: each changed file is scanned or named as not covered
- Security: no file and no git setting of a change steers its scan
- Security: a path the check refuses stops the MEDUSA scan with exit 2 too
- Hosted scan: a submitted file is data, whatever its name is
- Hosted scan: a report has a limit of entries, and a long text is cut
- Web: the report pages share a fixed amount of memory
- Web: the views of a report count per IPv6 line, a /48, not per /64

Upgrade notes:

- A changed Python file that is no UTF-8 or does not parse needs a repair
- Raise Quality first, then add waivers for the two new *security* rules
- A second licence in a header needs *allow* in *.quality/legal.yml*
- An environment names its branches or tags, not "protected branches only"
- *scanning.yml* and *comments.yml*: a tool named by a number needs quotes
- *comments.yml*: a *position* is *trailing* or names *first* and *last*
- A large *.yml* that quality does not read has to leave *.quality/*
- The MEDUSA scan no longer runs *ansible-lint*, *eslint* or *trivy*

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): rules, settings, hosted scan

## [1.8.0] - 2026-12-24

Added:

- Check: *--online* asks for each link and pinned image whether it still exists
- Rules: *repo.agents* checks the agent guide, locks, open secrets and labels
- Rules: *repo.bots* checks merge workflows, Dependabot and CodeQL coverage
- Rules: *convention* checks branch, test and workflow names and Makefiles
- Rules: *convention.own-ruff* runs ruff with the settings of the repository
- Rules: *coding* reads compose files, Makefiles, env files and workflows
- Rules: *ux* flags raw colours, icon-only buttons and vague CLI errors
- Rules: *test.presence-assertion* flags each check that only finds text
- Rules: *legal.credit-link-mismatch* flags a credit with a different link
- Rules: a test file inside an Ansible role counts as a test
- Export: *quality export agents* writes the common part of *AGENTS.md*
- Security: each MEDUSA hit shows what was decided about it before, and why
- Security: *accept --scan* records several judged hits of a scan in one call
- Score: a UX field, and a dash for a legal or architecture value not measured
- Review: the *ux* lens takes the judgement of the agent
- Release: *make rendered* compares each page by picture, axe-core and layout

Changed:

- Check: a commit check does each piece of work once, with the same findings
- Audit: it takes its own MEDUSA report and binds it with every run file
- Audit: an unfinished run, a small budget or an open rejection never passes
- Waivers: a check names every stale entry at once, not only the first
- Waivers: an entry of a GitHub bot rule is not stale outside GitHub

Fixed:

- Audit: a hit without a rule or a line can be accepted by the name a scan shows
- Rules: *test.value-pinning* passes an exit status and a file the test wrote
- Rules: a comment mark inside a string hides no line of an inline script
- Rules: a Python file in another encoding stops no check
- Rules: YAML with deep nesting or an endless alias is a finding, no crash
- Rules: a wrong pattern in *comments.yml* is named with its key
- Waivers: a removed waiver brings its finding back in the changed files
- Check: folders left behind by a killed run are removed at the next start
- Check: a run uses the cores it was granted, not all of the machine
- Tools: slow machines get 300 seconds before a quick tool is stopped
- DB: the run that fetches a missing bundle no longer refuses it
- Image: OCI layout folders and images with JAR files are scanned
- SARIF: a file name that is no UTF-8 is written like any other
- Launcher: a job whose place in the queue is taken fails alone

Upgrade notes:

- The *convention* rules run everywhere; *.quality/conventions.yml* stops them
- From 1.5.0 or older: the job that calls *quality.yml* needs three permissions
- They are *actions: read*, *contents: read* and *security-events: write*
- Without them the run ends as *startup_failure* and shows no failed check

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): rules, audit, export, online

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
