# Changelog

## [2.0.0] - 2026-12-31

quality now tells you whether your README and your changelog help their readers, and no crafted file keeps a check from ending.

⚠️ Breaking:

- README: 19 new rules judge the one at the root, from its picture to its licence
- Changelog: 16 new rules judge each entry from the release you name in *from*
- Bots: an `if:`, `case` or `[ ]` that names the operator only as a fallback, such as `${{ vars.OPERATOR || 'login' }}`, is reported
- Agents: a *.claude/settings.json* that keeps a cloud agent from *git add* or *git commit* is reported
- Not ready yet: keep your workflow at the commit of v1.11.1, then nothing changes

✨ Added:

- Review: it asks whether the reader of a changed guide can follow it
- Settings: *.quality/changelog.yml* names your first release in the new form
- Settings: *.quality/readme.yml* leaves out the quick start, with a reason
- Docs: one page welcomes you, and *docs/* holds the rest, with a page on what leaves your machine

🔧 Changed:

- Bots: new versions arrive without a waiting time
- Rules: the imports of a role are sorted as core sorts them
- Rules: *clean.folder-items* lets the archive of a changelog grow

🐛 Fixed:

- Check: long and deeply nested files end in bounded time, and a file that is refused is named
- Check: two findings without a line in one file stay two
- Hosted scan: the first download of the databases gets the time it needs

🔒 Security:

- Skills: they start no program that lies in the repository they examine
- Skills: the security scan leaves out a linter that misses a known fault, and says so
- Bots: a step that can fail halfway is followed to its end
- Bots: a signature check no longer counts behind shell options that skip a part of the script

⬆️ Upgrade notes:

- Raise the call to 2.0.0 and rebuild the README in the same pull request
- Add *from* with the version of your next release, older entries stay as they are
- Export your Dependabot file again with *quality export dependabot --write*

👥 Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): rules, skills, documentation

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

## Older Releases

- [001.009.000-2026-12-26.md](docs/changelog/001.009.000-2026-12-26.md)
- [001.008.001-2026-12-24.md](docs/changelog/001.008.001-2026-12-24.md)
- [001.008.000-2026-12-24.md](docs/changelog/001.008.000-2026-12-24.md)
- [001.007.000-2026-12-21.md](docs/changelog/001.007.000-2026-12-21.md)
- [001.006.000-2026-12-19.md](docs/changelog/001.006.000-2026-12-19.md)
- [001.005.000-2026-12-01.md](docs/changelog/001.005.000-2026-12-01.md)
- [001.004.000-2026-11-30.md](docs/changelog/001.004.000-2026-11-30.md)
- [001.003.000-2026-11-28.md](docs/changelog/001.003.000-2026-11-28.md)
- [001.002.000-2026-11-27.md](docs/changelog/001.002.000-2026-11-27.md)
- [001.001.000-2026-11-27.md](docs/changelog/001.001.000-2026-11-27.md)
- [001.000.000-2026-11-26.md](docs/changelog/001.000.000-2026-11-26.md)
- [000.004.000-2026-11-26.md](docs/changelog/000.004.000-2026-11-26.md)
- [000.003.000-2026-11-26.md](docs/changelog/000.003.000-2026-11-26.md)
- [000.002.000-2026-11-25.md](docs/changelog/000.002.000-2026-11-25.md)
- [000.001.001-2026-11-25.md](docs/changelog/000.001.001-2026-11-25.md)
- [000.001.000-2026-11-25.md](docs/changelog/000.001.000-2026-11-25.md)
