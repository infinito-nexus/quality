# quality

Homepage: https://github.com/infinito-nexus/quality

## Install

`flake.lock` is the only pin source ([requirement 001](docs/requirements/scan/001-language-agnostic-quality-check.md), decision 18). On a host with Nix, install `packages.default`, the runner wrapped with every tool by absolute store path, and call it by absolute path:

```sh
nix profile install github:infinito-nexus/quality/<release-tag>
~/.nix-profile/bin/quality check --staged
```

### Agent skills

The `kvb-quality-*` analysis skills ([requirement 003](docs/requirements/audit/003-analysis-skills-in-quality.md)) install from a checkout:

```sh
make install
```

It mirrors `skills/kvb-quality-*` into `~/.claude/skills`, `~/.agents/skills` and, when `~/.codex` exists, `~/.codex/skills`; installs the checkout into `~/.local/share/kvb-quality/venv`; and writes `~/.local/bin/kvb-quality-python`, the interpreter every skill script starts with.

`kvb-quality-audit` ([requirement 011](docs/requirements/audit/011-release-security-audit.md)) audits the code a release changes and writes one attestation per tree; skills' `kvb-release-cut` runs it before every release. Its `upstream/` folder is Cloudflare's [security-audit-skill](https://github.com/cloudflare/security-audit-skill), MIT, vendored unchanged at a pinned commit with its licence; see `skills/kvb-quality-audit/README.md`.

## Dev stack

Hosts without Nix, CI and dev stacks use `packages.image` (`nix build .#image`), the OCI image of the same closure, published to ghcr by digest; the digest is in the release notes. A dev stack adds it as a compose service under the profile `tools` and a make target that runs it:

```yaml
services:
  quality:
    image: ghcr.io/infinito-nexus/quality@sha256:<digest>
    profiles: [tools]
    network_mode: none
    read_only: true
    tmpfs: [/tmp]
    user: "65534"
    working_dir: /src
    volumes:
      - .:/src:ro
```

```make
quality-check:
	docker compose --profile tools run --rm quality check --staged
```

`--staged` needs no database. `--base` and `--all` add the deep tier, which reads the bundle of `quality db update`: mount it with `- <db>:/db:ro` and pass `--db /db`. `--rule <id>`, repeatable, runs only the named catalogue rules in any of the three modes, the checks the runner does itself and `.qualityignore.yml` staleness included; the database is then needed only when a named rule is of the deep tier, so `quality check --base origin/main --rule test.text-presence` runs without `--db`, and an id outside the catalogue stops the check with exit 2. A check plans its memory budget as `memory_share` of `rules/limits.yml` of the available memory, the smaller of the host's `MemAvailable` and the room its cgroup's `memory.max` leaves, measured once when the session opens for the thread count and again after the snapshot is written, so a snapshot on a tmpfs such as `/tmp` counts against it. Each tool in `rules/tools.yml` names its `memory_mib`, the MiB it takes at start and per thread; the external tools start side by side while their estimates fit that budget, and a tool that does not fit waits until running ones end. Without `--threads`, each tool gets as many threads as the hungriest tool fits into the budget, at most the cores the check may run on, which `taskset` or a cpuset cuts below the host's; `--threads N` sets the count. The budget only schedules: the estimates are estimates, nothing limits a process's memory, and a tool whose estimate alone exceeds the budget, at `--threads N` or at the minimum of one thread, still starts once it runs alone, so set the container's `memory.max` for a hard limit. `quality db update --licenses <repo>`, repeatable, also stores the registry licences of the exact pins at each named repository's HEAD and in its staging index for `legal.dependency-license`; a pin without an SPDX licence there stays `unchecked`, and an update without `--licenses` keeps the stored licences. Run the service from a main checkout, because a linked worktree's `.git` file points outside `/src`.

### Refresh timer for a shared database

Without `--db` the bundle lives in `$XDG_STATE_HOME/quality/db` (`~/.local/state/quality/db`), a directory cleanups of the cache do not wipe. A bundle an older release left in `$XDG_CACHE_HOME/quality/db` (`~/.cache/quality/db`) is copied there once, verified against its digest, when the new location is empty; the old copy stays for older releases that still read it, and `rm -rf ~/.cache/quality/db` frees its space once none runs any more. When `quality check` or `quality image` finds no bundle at all, it runs `quality db update` once and goes on; when that fails (no network, a read-only sandbox), it stops with exit 2 and the same `run quality db update` message. A corrupt or stale bundle is never replaced that way. `--no-db-update` turns the update off for offline and hermetic runs, such as the hosted scan.

A bundle older than 5 days makes `quality check` warn on stderr with the date it expires and `quality db update`; at 7 days the check refuses it. On a host where several users or agents share one bundle, run the update daily from a systemd user timer. Sandboxed agents mount the bundle read-only and cannot refresh it themselves.

Keep the shared bundle one level below a directory, here `/srv/quality/db/bundle`, and give agents and containers the parent read-only, for example `- /srv/quality/db:/db:ro` with `--db /db/bundle`. An update swaps the bundle directory by a rename, so a mount of the bundle itself keeps the replaced copy. The timer and every agent name the same bundle with `--db`; without it, the update writes to the timer owner's `$XDG_STATE_HOME/quality/db` (default `~/.local/state/quality/db`, not the cache directory, which cleanups wipe). The update stages the new bundle in that parent, so the timer's owner needs write access to it: `sudo install -d -m 0755 -o "$USER" /srv/quality/db`.

`~/.config/systemd/user/quality-db-update.service`, with the absolute path that `command -v quality` prints; `UMask=0022` keeps the bundle readable for other users and containers, and a failed run, for example while a check holds the bundle, retries an hour later:

```ini
[Service]
Type=oneshot
UMask=0022
ExecStart=/usr/bin/flock /srv/quality/db/update.lock /usr/local/bin/quality db update --db /srv/quality/db/bundle
Restart=on-failure
RestartSec=1h
```

`~/.config/systemd/user/quality-db-update.timer`:

```ini
[Timer]
OnCalendar=daily
Persistent=true

[Install]
WantedBy=timers.target
```

Enable it with `systemctl --user enable --now quality-db-update.timer`, and run `loginctl enable-linger` once, so the user manager and its timer keep running while the timer's owner is logged out. Cron alternative, with the same absolute path: `0 3 * * * umask 022 && /usr/bin/flock /srv/quality/db/update.lock /usr/local/bin/quality db update --db /srv/quality/db/bundle`; cron does not retry, so after a run that a check blocked, run that command again once the check ends. Two updates of one bundle must not overlap, since the later one replaces the earlier one's bundle with the licence index it read at its start: run every manual update, `--licenses` included, under the same `flock /srv/quality/db/update.lock`.

## Image scan

`quality image <ref|archive|dir>... [--json]` scans container images with Trivy and osv-scanner, offline, on the bundle of `quality db update` ([requirement 010](docs/requirements/scan/010-image-vulnerability-scan.md)). It writes one `security.vulnerable-image` finding per vulnerable package and image, in the schema of `quality check --json` plus `package`, `installed`, `fixed`, `vulnerabilities`, `engines` and `message`, and exits 1 when an image has a finding or stays unscanned.

- **Local only**: quality never pulls. A reference is exported from the local Docker daemon with `docker save`, once per image id; a `docker save` tar or an OCI layout directory is read as it is. A reference the daemon does not hold is listed as unscanned with the reason `not local`, as is an image an engine could not read, with the engine's first error line.
- **Bundle**: `quality db update` fetches Trivy's vulnerability and Java databases and the osv-scanner databases of every ecosystem in `rules/tools.yml`, the Debian, Alpine and Ubuntu packages included; an image with JAR files stays unscanned on a bundle without the Java database, so update a bundle older than v1.2.0 first.
- **Pull limits stay with the caller**: pull the images first, through a registry mirror or a pull-through cache, so a scan of many images costs no registry quota.

```sh
docker pull mirror.example/library/nginx:1.27
quality image mirror.example/library/nginx:1.27 ./build/app.tar --json > images.json
quality image report images.json ci-images.json
```

`quality image report <json>... [--json]` reduces such reports to one row per image, keyed by the last path segment and the tag, so `registry.example/x/nginx:1.27` and `mirror.example/nginx:1.27` join. A row shows the image, tag, its distinct ids per severity (`C`, `H`, `M`, `L`, `?`), the ids with a fixed-in version over all ids with the two packages that fix the most and their highest fixed-in version, the ids without a fix and the engines; unscanned images follow in their own list. It proposes no fix: bumping, rebuilding and suppressing stay with the caller.

## CI

Another repository calls the reusable workflows by the commit of a release tag. Each workflow builds its tools from the flake at the commit it is called at (`job.workflow_sha`), so that `uses:` line is the only pin, and Dependabot's `github-actions` ecosystem moves it to the next release. `quality.yml` gates the range a pull request or push adds and scans every commit of it for secrets; `tool.yml` runs one tool of the flake, under its package name, over the whole tree:

```yaml
jobs:
  quality:
    uses: infinito-nexus/quality/.github/workflows/quality.yml@<commit> # <release-tag>
  ruff:
    uses: infinito-nexus/quality/.github/workflows/tool.yml@<commit> # <release-tag>
    with:
      tool: ruff
      args: check src tests
```

## Code scanning

`quality check --all --sarif <file>` also writes the full scan as SARIF 2.1.0 with one run per tool ([requirement 013](docs/requirements/scan/013-code-scanning-results-per-tool.md)): each tool of `rules/tools.yml` that ran gets a run whose `tool.driver.name` is its key there and whose `automationDetails.id` is `quality/<tool>/`, and the checks the runner does itself go to the run `builtin`. A result carries the catalogue rule as `ruleId`, a level from its severity (critical and high `error`, medium `warning`, low `note`) and the repository-relative path with its line, the first line for a finding on a whole file or folder. A waived finding, by a `.qualityignore.yml` entry or an inline `nocheck`, is left out, since code scanning keeps a result with a suppression open as an alert. A finding of a group, such as one side of a `clean.clones` clone, names every other side: as `relatedLocations` with path, first and last line in SARIF, as `related` entries of `path`, `start` and `end` in `--json`, and as `(related <path>:<start>-<end>, ...)` in the text report. `--waivers-from <ref>`, only with `--all`, reads the entries for hard and changed_only rules from `.qualityignore.yml` at the merge base with `<ref>`, as `--base` does, so a pull request's upload cannot mark its own hard finding as suppressed; such a head entry is then never stale, and `quality.yml` passes the pull request's base. `--audit <out>/run-<tree>` adds the `kvb-quality-audit` run of that audit: its confirmed and unvalidated findings, and the attestation's verdict, range and tree in `run.properties`, and exits 2 unless that tree is HEAD's and the index scanned equals it; `kvb-release-cut` keeps reading the attestation file, never the alerts. That tree check binds the index only: the run of a tool that lints the work tree, such as `passledger`, carries `"input": "worktree"` in its `run.properties`, so it never claims the attested tree.

- **Full scan only**: `--sarif` with `--staged`, `--base` or `--rule` exits 2, because an upload replaces the earlier results of its tool and category, so a differential or filtered one would close every alert outside it.
- **Limits**: more than `sarif_max_runs` (20) runs, more than `sarif_max_results` (25,000) results in one run, more than `sarif_max_gzip_bytes` (10 MB) gzipped, or two runs of one tool and category exit 2 naming the limit, and no file is written. The values sit in `rules/limits.yml`.
- **Opt-out**: every repository gets every bundled tool. `.quality/scanning.yml` switches one off with a reason; it then runs on no file, emits no run and prints as `not_covered: tool <tool>: <reason>`, and an entry without a reason exits 2. Names outside `rules/tools.yml` are left to the other users of the file:

```yaml
tools:
  semgrep: {enabled: false, reason: the repository holds no JavaScript}
```

`quality.yml` runs that scan on pull requests and on pushes to the default branch and uploads it with `github/codeql-action/upload-sarif` pinned by commit, so its job holds `security-events: write` and `actions: read`, which the upload needs in a private repository to read the workflow run; the calling workflow must grant both too. Where code scanning is not available, as on a private repository without GitHub Advanced Security, the step prints a notice, keeps the SARIF as the artifact `quality-sarif` and the job stays green.

The ruleset "Require code scanning results" names a tool only after its upload ran green on the default branch of every repository that enables it; until then a pull request would wait for results that never come.

## Layer contracts

A repository that holds `.quality/architecture.yml` gets the rules `architecture.layer` and `architecture.cycle` ([requirement 005](docs/requirements/score/005-architecture-score.md), decision 3); each new hit lowers the architecture score by 25. Python runs through `lint-imports` of import-linter, JavaScript through `depcruise` of dependency-cruiser, both bundled like every other tool. Each section is optional, every key inside it is required, and a malformed file stops the check with an error naming the key. `source` is the directory holding the code, `.` for the root, and for JavaScript also the scope of the cycle check; `layers` lists the highest layer first, and no layer may import one above it:

```yaml
python:
  source: src
  packages: [shop]
  layers: [shop.web, shop.domain]
  forbidden:
    - {from: [shop.domain], to: [shop.web]}
javascript:
  source: web
  layers: [web/ui, web/core]
  forbidden: []
```

## Pins

Pin discovery and `.quality/pins.yml` are the input of the `version.*` rules that sub-wave 1a of [requirement 017](docs/requirements/rules/017-generic-checks-from-core.md) adds (decision 3); no rule reads them yet, so `quality check` neither reads the file nor fails on it today. Discovery finds pins by itself: each `FROM` of a Dockerfile or Containerfile, `services.*.image` of a compose file (`compose.yml`, `docker-compose.*.yaml` and their templates), and `jobs.*.container` and the job and step `uses:` of a workflow. A value built from a variable or a Jinja tag pins nothing. A repository whose pins live elsewhere declares them in `.quality/pins.yml`: `sources` lists entries of `files` (globs in `.gitignore` syntax) and the keys of one mapping that hold the image, `image`, and its version, `version`, at least one of the two; `waiver`, optional, is the regex of the repository's own marker that keeps a pin as it is, matched on the pin's line or the nearest non-blank line above it. Discovery refuses a malformed file with an error naming the key:

```yaml
sources:
  - files: [roles/*/meta/services.yml]
    image: image
    version: version
waiver: 'nocheck:\s*docker-version'
```

The `dockerfile` kind holds `Dockerfile`, `Containerfile`, `<name>.Dockerfile`, `Dockerfile.<variant>` such as `Dockerfile.ci` or `Containerfile.base`, and their `.j2` templates (decision 8). hadolint reads plain files only; quality's own Dockerfile enforcers read a template with every Jinja tag blanked, so its lines and columns stay those of the template.

## Conventions

The `convention.*` rules check house style and run in every repository (decision 6). `.quality/conventions.yml` turns them off: `enabled: false` silences all of them, `disabled` lists single rule ids, each of which must name a catalogue `convention.*` rule. Each side of a `--base` check reads its own file, and a malformed one stops the check with exit 2:

```yaml
enabled: false
```

Two readers serve the conventions on Makefiles and env files ([requirement 017](docs/requirements/rules/017-generic-checks-from-core.md)). `convention.make-target-order` reports each target that stands behind one its name sorts before; without `.DEFAULT_GOAL` the first target, which a bare `make` runs, may have any name. `convention.make-comment-schema` wants the comment block above a target to be one line that says what the target does, then only `Usage:`, `Example:`, `Note:`, `Param <name>:` and `Param: <name> - text` lines, and a `.PHONY` line that names one target to stand directly above that block. `convention.env-key-order` reports each entry of a `.env` or `.env.j2` file that stands behind one its key sorts before, unless the template holds a `{% %}` statement. `convention.env-comment-lines` allows one comment line of at most `width` characters, 140, directly above an entry, and wants one above every entry of a file its `documented` patterns name, `env/*.env` and the root `.env`.

`clean.comment` accepts a tool directive, a parameter doc, an `Exception:` note and two kinds of prose ([requirement 027](docs/requirements/rules/027-file-header-and-docstring-summary.md)): a file header, the comments before the first code of a file (a shebang aside) or a Python module docstring, of at most `header_lines` lines of text, 3, without a list item; and a Python function or class docstring of one summary line, optionally followed by its parameter-doc sections after a blank line. Each such line holds at most `summary_width` characters, 100; both caps live in `rules/comments.yml`. Every other comment, a comment inside a body included, is a finding, an over-long header or summary too.

## Waivers

A comment on the finding's line waives it: `nocheck: <rule> -- <reason>` in any comment syntax, where a group such as `coding` names all its rules. A `.nocheck` file waives rules for its folder and every folder below it, one `# nocheck: <rule> -- <reason>` per line; a line naming nothing in the catalogue is left to the project's own lints, and a catalogue line without a reason stops the check with exit 2. Hard and changed_only rules are waived only in `.qualityignore.yml`, whose `--base` entries come from the base side, so a change cannot waive its own finding there: a `.nocheck` line naming a group waives only its other rules, and one naming nothing else exits 2. Under `--staged` and `--base` an inline `nocheck` of a changed_only rule counts only on a line the base side already holds, never on one the change adds; the added lines come from a text diff that reads quoted names and ignores `-diff` attributes, and a file whose content the change alters but that diff holds no header for counts as added on every line, for these nochecks and for the pairs of the differential gate alike. `--all` stops on a `.nocheck` or `.qualityignore.yml` entry that waives nothing.

A catalogue entry that sets `waivable: false`, such as `test.fixture-copy`, `test.text-presence`, `test.presence-assertion`, `test.value-pinning` and `clean.refused-waiver`, takes no waiver at all ([requirement 020](docs/requirements/rules/020-fixture-copy.md) decision 6, [requirement 021](docs/requirements/rules/021-text-presence-without-waivers.md)): no nocheck, `.nocheck` line or `.qualityignore.yml` entry clears its finding, not even through a group name. `clean.refused-waiver` reports each nocheck, `.nocheck` line or entry naming such a rule by its id at its own line, with a note naming that rule, and `--all` does not treat such an entry as stale. `--rule` naming such a rule also reports the refused waivers that name it. An entry without `waivable` stays waivable, and any value but a boolean stops the check with exit 2.

A repository with its own waiver markers declares their spelling in `.quality/comments.yml` ([requirement 007](docs/requirements/rules/007-repo-directive-spellings.md)): `directives` lists groups in the schema of `rules/comments.yml` (`tool`, `spellings`, optional `languages`, `marker`, `tight`, `position`), whose comments `clean.comment` then accepts, and `pragmas_allowed` lists the tool pragmas `clean.tool-pragma` lets through. A `pragmas_allowed` regex is matched in time linear in the comment, so it may use no backreference, look-around, atomic group or possessive quantifier, and its counted repeats may expand to at most the `pattern_steps` of `rules/comments.yml`, 1000 steps. A declared directive waives nothing; each side of a `--base` check reads its own file, and a malformed one stops the check with exit 2:

```yaml
directives:
  - tool: core lint waivers
    spellings: ['nocheck:\s*[a-z0-9-]+(?:,\s*[a-z0-9-]+)*']
pragmas_allowed: ['noqa:\s*[A-Z]+\d+(?:,\s*[A-Z]+\d+)*']
```

`clean.em-dash` refuses an added em dash in every text kind ([requirement 008](docs/requirements/rules/008-no-em-dash.md)); translation catalogues (`.po`) have no kind and stay out.

Three rules find Python names nothing reads ([requirement 017](docs/requirements/rules/017-generic-checks-from-core.md)). `coding.unused-global` reports a module-level variable that its module neither reads nor lists in `__all__`; it judges a module with a literal `__all__`, and in an `__init__.py` without one each computed constant such as `ROOT`. `coding.unused-import` and `coding.unused-local` add to ruff what ruff takes for intended: an `import x as x` outside `__init__.py`, and a local such as `_name`; a package that ships `py.typed` hands such an import on. A global or import that another file of the repository imports, reads as an attribute or names in a string such as `patch("app.settings.LIMIT")` or `run("app.web:app")`, or that a Dockerfile, service or script starts as `app.web:app`, is used, and names such as `_`, `__version__` and `unused_token` say it themselves.

Style sheets, templates and browser tests have rules of their own. `coding.css-split-var-fallback` reports a `var(--a, 0 0 ) red` whose last value fell out of the parentheses, and `coding.css-vendor-pseudo-list` a selector list that holds a pseudo such as `::-moz-selection` beside a selector without that vendor's prefix, since another browser drops the whole rule, a `::-webkit-` element aside, which every browser accepts; both read `.css`, `.scss` and their templates. `coding.jinja-leaked-expression` reports template text such as `(' ~ scope ~ ')` or `a' if x else 'b` outside every tag, Python templates and templates with delimiters of their own aside, `coding.syntax-error` a template Jinja cannot parse, read by a reader of Quality's own that knows the `do`, loop control, `trans` and `debug` tags and leaves a template with another extension's tag unjudged, and `clean.static-template` a `.j2` file below `roles/<role>/templates/` without any tag. `coding.env-empty-fallback` reports a `const base = process.env.BASE || ""` in JavaScript or TypeScript where neither the statement nor the rest of the file asks whether the value is empty, and `coding.playwright-ignored-timeout` a `timeout` handed to `isVisible()` or `isHidden()`, which Playwright ignores.

`coding.python-shebang` wants `#!/usr/bin/env python3` in line 1 of a Python script, also as `env -S python3 -u`, and `#!/usr/bin/python` in an Ansible module below one of its `module_folders`, `library` and `plugins/modules`, since Ansible replaces only that spelling by the interpreter of the host. `coding.shell-not-executable` reports a script below a root folder of `folders`, `bin`, `script` and `scripts`, that starts with `#!` and has no execute bit in git; a file without `#!` is a library. `coding.sh-pipefail` reports a text that sets `pipefail` and runs under `sh`, which is dash on Debian and Ubuntu and refuses the option: in a Python list such as `["sh", "-c", TEXT]`, with `TEXT` followed through the variables of the module, in the `command:`, `shell:`, `raw:`, `argv` and `entrypoint:` of a YAML file, also behind `docker exec`, and through `executable: /bin/sh`; a body that hands its text to `bash -c` or first asks in a subshell whether the shell knows the option is none, and neither is a container of an alpine or busybox image, whose `sh` knows it. `coding.dnf-no-assume-yes` reports a `command:`, `shell:` or `raw:` task that runs `dnf`, `dnf5`, `microdnf` or `yum` without `-y`, a reading subcommand such as `list` and a call that gets its answer through a pipe or `stdin:` aside. `clean.self-path-reference` reports each line with the file's own path, which goes stale when the file moves; the name of a root file, a workflow's path filter and `hashFiles()`, a link to the file at one commit, `CODEOWNERS` and passledger's `covers:` line stay allowed. `test.empty-test-file` reports a `test_*.py` below `tests/` or `test/` in which no runner finds a test; a file that imports tests, inherits them, hands its `globals()` on or calls the `scenarios()` of pytest-bdd has some.

`coding.structural` reports a repeated YAML mapping key through a builtin that composes every document with PyYAML, constructing nothing, and compares the tag and decoded value of each key within its mapping, so `"a \"x\""` and `'a "x"'` are one key while `1` and `"1"` are two; the finding stands on the later key's line. A merge key `<<` is not compared, so a merged key may be overridden, each anchored node is read once however many aliases name it, and a file PyYAML cannot compose has no such finding, since `coding.syntax-error` reports it. ast-grep compared the text of a key node only through its named children, which in a double-quoted scalar are its escape sequences alone, so it took distinct escaped keys for one, and skipping escaped keys missed repeated ones; a repeated JSON key stays with ast-grep.

`coding.make-phony` reports a Makefile target that no `.PHONY` line declares and whose rule builds no file of its name (the recipe writes neither `$@` nor the name, and not every prerequisite is a path), and a `.PHONY` name no rule defines or needs. `coding.make-missing-target` reports a `make <target>` in a shell script, a workflow `run:` step or a recipe that no Makefile there defines, also one run into the variable after it as in `make deploy-mode=fast`. It follows `cd`, `-C`, `working-directory:` and `include`; quoted text and heredocs are no calls, and where a folder or the names a Makefile defines cannot be read from the text, as after `cd "$project"` or with `$(eval …)`, or where `docker` or `kubectl` runs the call elsewhere, it stays silent.

`coding.env-file-syntax` reports each line of an env file or env template that is neither blank, comment nor `KEY=value`, a key that is no name, a `#` outside quotes in the value, which some parsers take for a comment and others for text, and in a plain file blanks around the `=`; in a template `coding.env-value-whitespace` reports those. A line whose key only Jinja knows is not judged.

`clean.embedded-code` flags a body of two or more non-blank lines handed to an interpreter as text ([requirement 018](docs/requirements/rules/018-embedded-code.md)): the code argument of `sh`, `bash`, `dash` or `zsh` with a flag holding `c` such as `-c` or `-lc`, of `python -c`, `node -e`, `php -r`, `perl -e` or `ruby -e`, and a heredoc or here-string fed to one of them. It reads workflow `run:` blocks, the YAML script keys (Ansible `shell:`, `command:`, `script:`, `raw:`, `cmd:` and `argv` lists in their `ansible.builtin.*` and `community.*` forms, compose `command:` and `entrypoint:`), shell scripts, Makefile recipes, Dockerfiles, Python `subprocess`, `os` and `asyncio` calls and JavaScript `execa` and `child_process` calls. The body of a shell, and a heredoc fed to no interpreter such as `RUN <<EOF`, is read once more, so each nesting level is a finding of its own. No comment can follow the opening quote of a body, so its nocheck may also stand alone on the line above the call. `clean.inline-script` measures the same YAML script keys and every Dockerfile RUN body against its limit of 11 logical lines. `clean.inline-shell-logic` flags a workflow `run:` block that holds shell logic, however short: `if`, `for`, `while`, `until`, `case`, `select`, `function` or `[[` where a command starts, a pipe, `&&` or `||`, also inside a `$( )` or backtick substitution within double quotes. The logic belongs in a script file the step calls; a plain sequence of commands stays inline. Only steps that bash or sh runs are read, so a `shell: python` step is not; a step whose shell an expression picks, such as `${{ matrix.shell }}`, is read, since the value is unknown before the run, and a step that jobs with different shells share is read when one of them is bash or sh. In a literal block (`run: |`) the finding sits on the line of the logic and its nocheck is a shell comment on the line above it; a folded or plain block joins its lines, so there the finding sits on the `run:` line and its nocheck is a YAML comment on that line or alone on the line above it.

`clean.inline-shell-script` flags a shell script written inside YAML, workflows aside ([requirement 028](docs/requirements/rules/028-inline-shell-script.md)): a shell text that runs two or more commands one after another, split by `;`, `&`, a line break or a second `&&` or `||`, or that holds `if`, `for`, `while`, `until`, `case`, `select`, `function` or `[[` where a command starts. A single command or pipeline stays allowed, also with one `&&` or `||` fallback such as `bao auth list | grep -q x || bao auth enable x`. It reads the value of Ansible `shell:`, `raw:` and `cmd:`, the body an `sh -c` or `bash -c` runs in any script key or `argv` list, nested bodies included, and the value of a key of the same file that an `sh -c {{ NAME }}` names in what the file runs, directly or through a var it reaches by `{{ NAME }}`; a `debug` message that merely spells `sh -c` runs nothing. The script belongs in a shell file the task runs, such as `files/shell/<name>.sh` fed to `sh -s` through `lookup('file')`. The finding sits on the line of the YAML value.

`clean.inline-sql` flags a SQL statement handed to a database call as a string literal ([requirement 026](docs/requirements/rules/026-inline-sql.md)): a literal, raw string, template literal or literal concatenation that starts, after whitespace and SQL comments, with `SELECT`, `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `WITH`, `CREATE`, `ALTER`, `DROP`, `TRUNCATE`, `REPLACE` or `UPSERT`, in any case. It reads Rust `sqlx::query`, `query_as`, `query_scalar`, `query_with` and their macros plus `.execute`, `.prepare` and `.query`; Python `.execute`, `.executemany`, `.executescript`, `.mogrify`, `.raw` and SQLAlchemy `text`; JavaScript and TypeScript `.query`, `.execute`, `.raw`, `.prepare` and `.exec`; Go `Query`, `QueryRow`, `Exec`, `Prepare` and their `Context` forms; Java and Kotlin JDBC `prepareStatement`, `execute*`, `createNativeQuery` and `@Query`; PHP `->query`, `->prepare` and `->exec`. A query from a `.sql` file (`sqlx::query_file!`, `include_str!`, a read file), a query builder and SQL in `.sql` files stay clean. No comment can follow the opening quote of a multi-line query, so its nocheck may also stand alone on the line above the call.

Markup keeps only configuration and loaders inline ([requirement 025](docs/requirements/rules/025-inline-css-js-in-markup.md)). In `.html`, `.htm`, `.xhtml`, `.svg`, `.php`, `.phtml`, `.md`, `.mdx`, `.vue` and `.svelte` files, and in templates of the first four (`.j2`, `.jinja`, `.jinja2`, `.twig`, `.erb`, `.hbs`, `.handlebars`, `.mustache`, `.njk`, `.ejs`, `.liquid`), `clean.inline-script` measures each script the browser runs and `clean.inline-style` each `<style>` body; a block fails above `limit` logical lines or above `characters` characters, counted on those lines without their indentation. Blank lines and lines holding only a `//`, `/* */` or `<!-- -->` comment do not count; a template tag inside a block counts as text. Scripts with `src` or a data type such as `application/json`, `application/ld+json`, `importmap` or `speculationrules` are never measured. `clean.inline-style` also flags a `style` attribute with more than `declarations` declarations, and `clean.inline-handler` flags every `on*=` event handler attribute. Markdown code blocks and code spans are skipped. The nocheck stands on the opening tag or attribute line or alone on the line above, written as an HTML comment, in `.mdx` as `{/* */}`, in `.php` after `//`.

## Repository bots

`rules/bots.yml` is the bot catalogue of [requirement 014](docs/requirements/repo/014-repository-bot-baseline.md): each bot's kind, whether it is free for public repositories with the source and the date that was checked, the evidence quality looks for, and where it is required. A bot that is not free for public repositories is never required on them; the catalogue refuses such an entry. Public repositories need every required bot; private ones need Dependabot and CODEOWNERS and get the other bots only by opt-in.

| Bot | Kind | Free for public (checked) | Required for | Evidence |
| --- | --- | --- | --- | --- |
| CodeRabbit | app | yes, [pricing](https://www.coderabbit.ai/pricing) (2026-11-28) | public | check run of `coderabbitai`, `.coderabbit.yaml` |
| Dependabot | native | yes, [docs](https://docs.github.com/en/code-security/dependabot/dependabot-security-updates/about-dependabot-security-updates) (2026-11-28) | public and private | `.github/dependabot.yml`, alerts and security updates on |
| CODEOWNERS | file | yes, [docs](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners) (2026-11-28) | public and private | `.github/CODEOWNERS`, `CODEOWNERS` or `docs/CODEOWNERS` with a `*` owner |
| CodeQL | native | yes, [docs](https://docs.github.com/en/code-security/code-scanning/introduction-to-code-scanning/about-code-scanning-with-codeql) (2026-11-28) | public | check run `CodeQL` of `github-advanced-security` |
| OpenSSF Scorecard | file | yes, [scorecard-action](https://github.com/ossf/scorecard-action) (2026-11-28) | public | check run `Scorecard analysis` of `github-actions` |
| Greptile | app | no, [pricing](https://www.greptile.com/pricing) (2026-11-28) | opt-in | check run of `greptile-apps` |
| Strix | app | no, [repository](https://github.com/usestrix/strix) (2026-11-28) | opt-in | check run of `strix-security` |
| Vercel | app | no, [pricing](https://vercel.com/pricing) (2026-11-28) | opt-in | check run of `vercel` |

The bots apply only to a repository hosted on GitHub: without a remote on `github.com` (https, ssh or `git@github.com:` form) every `repo.bots.*` rule is `not_covered` and reports nothing.

- **Offline** (`quality check` in every mode): `repo.bots.missing-config` reports a missing bot file and a CODEOWNERS without a default owner, `repo.bots.config-drift` a `.coderabbit.yaml` or `.github/dependabot.yml` whose YAML differs from `quality export <coderabbit|dependabot>`. Both go through the differential gate, so a change is blamed only for what it adds. CodeRabbit's file depends on the visibility, so without `--github` it is reported as `not_covered`.
- **Export**: `quality export <coderabbit|dependabot>` prints the file, `--write` writes it at its path. The Dependabot file holds weekly version updates for every ecosystem with a manifest, minor and patch updates grouped per ecosystem and each major update in a pull request of its own.
- **Tool configs** ([requirement 015](docs/requirements/rules/015-tool-config-export.md)): `quality export <ruff|prospector|bandit|lizard|codacy>` prints that tool's config from the rule catalogue, `--write` writes it. Every number comes from a metric rule (`clean.complexity`, `clean.function-length`, `clean.parameters`), `tests/` is exempt from Bandit and Prospector, and `.codacy.yml` switches off each Codacy engine whose tool quality runs itself; settings Codacy keeps in its UI, such as the Lizard thresholds, print as operator steps. `docstring_style: args-returns` in `.quality/scanning.yml` makes the ruff and prospector exports ignore the Google docstring set. `repo.tool-config-drift` reports an exported file whose content differs from a fresh export; `tools: {codacy: {enabled: false, reason: ...}}` switches an export off.
- **Online**: `quality check --all --github [--repo OWNER/NAME]` (or `--staged`, `--base REF`) reads `GITHUB_TOKEN` or `GH_TOKEN` and the repository from `--repo` or `GITHUB_REPOSITORY`. It reads the visibility, then `repo.bots.missing-evidence` reports a required bot without a check run on the newest pull request's head (Scorecard: on the default branch's head, since its workflow runs on push and schedule, never on pull requests) and `repo.bots.setting-off` each of Dependabot alerts, Dependabot security updates, secret scanning, push protection and private vulnerability reporting that is off. Without a token every online rule is `not_covered`, never a guess. The token needs read access; the two secret scanning states need admin rights and are `not_covered` without them. Dependabot alerts need Administration read access: a 403 leaves them `not_covered`, while GitHub's 404 for a token without access to the repository reads the same as alerts off.

`.quality/scanning.yml` is the one opt-out file, shared with requirement 013. Every entry needs a reason; an entry without one stops the check with exit 2. A tool switched off is reported as `not_covered`, not as a finding; `enabled: true` opts a private repository into an optional bot:

```yaml
tools:
  coderabbit: {enabled: false, reason: the code must not leave for third parties}
  greptile: {enabled: true, reason: accepted into the open-source programme}
paths:
  exclude: [vendor/]
```

`quality bots apply --repo OWNER/NAME` plans by default (`--dry-run`): it prints each API call, the config pull request and the operator steps, and writes nothing. `--apply` runs only those calls: it switches on the settings above and opens one pull request on `chore/quality-bot-baseline` with the exported files the default branch lacks or drifts from. It exits 1 while calls or operator steps remain. Run it as an operator row outside the sandbox, with a token that may administer the repository. What no API call can do comes out as an operator step:

- **App installation**: `install CodeRabbit: https://github.com/apps/coderabbitai/installations/new`; each install URL is the one `GET /apps/<slug>` returns, and an unknown slug stops the plan.
- **CodeQL and Scorecard**: the setup page of the bot, the repository's code security settings or the Scorecard workflow setup.
- **CODEOWNERS**: add the file with a default owner line; quality never generates it.

## Text presence tests

`test.text-presence` flags a test that reduces a source file to the presence of text, which core's `docs/contributing/actions/testing/regression.md` forbids: parse, render or run the file and assert on the result instead. It flags a test function (Python `test*`, a JavaScript or TypeScript `test` or `it` callback, PHP `test*` or `#[Test]`, Rust `#[test]`, Go `Test*(t *testing.T)`, Java `@Test`, Ruby `test_*` or an `it` block, a shunit2 `test*()` shell function) that reads a file, asserts at least once that the read text contains something, asserts nothing but containment, and neither parses, renders, writes nor runs anything. A test whose containment checks are all negative, such as a policy scan, stays clean, as does one on runtime output or on a fixture it writes itself. For Python the check is a builtin that follows the read text through assignments, slices, splits, regex extracts, comprehensions and line filters, through module constants, class attributes and `setUp`/`setUpClass`, and through helpers of the same file or of other modules of the repository it imports; a lint scan that collects the files missing a text and asserts the list empty counts as a positive check, one that collects the files holding a text as a negative one, also where it first narrows the scan to the files holding a scope text. Two kinds of bookkeeping carry no text: an `is None` test of a sentinel set to `None`, on an `if` without `else`, whose body only refills that sentinel and below which the sentinel is read only against `None` or as the value `(end if end is not None else index) + 1` picks; and an integer `+=` or `-=` step of a `while` cursor that nothing after the loop reads, standing in the body of an `if` that ends in `continue`, as a cursor skipping past a line. Any other use of a sentinel or counter keeps its text. What production code returns stays clean unless its name says it reads, and a lexer or address parse counts as running code, as does a test helper named for evaluating a condition or an order, such as `holds` or `*_precedes_*`. A YAML, JSON or TOML parse counts only where the condition that produces a finding uses the structure itself, a key, a type, a count bound or a leaf's equality with a value; a containment, regex, `startswith` or `endswith` on a string leaf of the parsed data is text presence, also where parsed structure merely selects or exempts files. A text read from one file and looked for in another is a cross-reference, and text the test plants into a read file, by `+`, `replace`, `re.sub`, a literal line beside it or a `copy.deepcopy` of parsed data, makes its check a different one, as does a comparison with a module of the code under test. The finding sits on the test's first line, and the rule takes no waiver, see [Waivers](#waivers): delete or rewrite the test.

## Value-pinning tests

`test.presence-assertion` flags each Python assertion that only finds text in a repository file ([requirement 024](docs/requirements/rules/024-presence-assertion.md)): `assertIn`, `assertRegex`, `assertTrue(x in y)`, `assert x in y` and a regex extract compared with a value, on text read from a repository path, also through an attribute set in `setUp`. It reports the assertion's own line, so a mixed test keeps its behaviour lines clean. Not reported: run output, rendered text, a file under a temporary directory, an absence check, a test `test.text-presence` already reports on its def line, and an `assertIn(x, source)` directly followed by a used `source.replace(x, ...)`, the precondition guard of a mutation control. It takes no waiver.

`ux.*` rules flag changed lines of UI files and user-facing text ([requirement 023](docs/requirements/score/023-ux-score.md)), all changed_only with `changed_lines`, so the gate judges only the lines a change adds, while a changed_only rule without it, such as `coding.parse-incomplete`, judges the whole changed file: `ux.raw-value` (a px size above 0 or a colour literal in CSS outside a custom-property definition or an at-rule), `ux.icon-only-control` (a button holding only an icon or one symbol, without `aria-label` or `title`), `ux.symbol-word` (a button showing one word an icon serves, such as Close), `ux.button-states` (a `button` or `.btn*` rule without `:hover` and `:focus-visible` rules in the file), `ux.control-height` (a `height` on a control rule other than `var(--control-h)`) and `ux.cli-message` (a Python error message literal of `error`, `exit`, `SystemExit` or a print to `sys.stderr` that names no next step).

`test.value-pinning` flags a Python test that restates configuration instead of proving logic ([requirement 019](docs/requirements/rules/019-value-pinning-tests.md)): one assertion (`assert ... ==`, `assertEqual` and its kin) holds data read from a repository path against a literal, a constant of the module or class, or a collection of them, such as `sorted(declared_caps()) == ["web-app-wordpress"]`. Data counts as read from the repository when the test or a helper reads, lists, loads, parses or renders a repository path (one climbing above the test's own folder from `__file__`, or a string literal), or hands such a path to code under test that reads it. Allowed stay: a temporary directory, a fixture beside the test, a file the test wrote itself, a path code under test returned, a program run by its path or on a temporary repository, data a test hands to code under test as input, repository data that only filters, a comparison of two computed values such as two lengths, an empty or boolean literal that states an invariant, a literal asserted for every entry inside a loop over the read data, and code under test called with literal inputs. It reuses the taint analysis of `test.text-presence` and reports on the test's def line and takes no waiver, see [Waivers](#waivers).

## Fixture copies

`test.fixture-copy` flags test data that holds a verbatim copy of a static repository file ([requirement 020](docs/requirements/rules/020-fixture-copy.md)): a file below a `tests`, `test` or `__tests__` folder whose kind is not code, whole or as one string value of its JSON or YAML, that equals a file outside those folders once both are trimmed of whitespace at both ends, CRLF line ends read as LF and a byte order mark dropped, where that file has at least three lines and no template suffix of `rules/kinds.yml` such as `.j2`. A rendered template, a value holding the file plus more text and a copy of another file below the test folders stay clean. The finding sits on the value's line, a whole file on line 1, and a note names the copied file; `--staged` and `--base` report a pair only when its test-data or its static file changed. The rule takes no waiver, see [Waivers](#waivers).

## Declared test inputs

A repository whose root `pyproject.toml` holds a `[tool.passledger]` table on the checked side, the index under `--all` and `--staged` and `HEAD` under `--base` like every file quality reads, gets `test.declares-inputs` (high) (requirement 030): quality runs `passledger -C <root> lint` in the repository root and reports each line it prints, `<path>: <message>` on the whole file or `<path>:<line>: <message>` on that line, so quality never reads `covers:` or passledger's configuration itself. Without the table the rule is silent, also when only the work tree holds it. passledger is not bundled (`unbundled: true` in `rules/tools.yml`): it comes from the `PATH` of quality's own environment, never from the checked repository, and without it the run notes `not_covered: test.declares-inputs: passledger not on PATH` and `quality doctor` names no gap. passledger lints the work tree, so the rule runs on the checked side only and every finding counts in every mode, untracked files included. passledger's wording stays in the runner like every tool's (requirement 001 decision 23); run `passledger lint` for it. Exit 2 stops the check naming the rule and `[tool.passledger]`; any other exit, a timeout, output beside exit 0, exit 1 without output, anything on stderr beside exit 0 or 1 or a line outside that form is a tool failure. A finding with a line takes `nocheck: test.declares-inputs -- <reason>` on that line; a finding in a file whose work-tree copy differs from the checked side's loses its line and lands on the whole file, since its waivers come from the checked side; a `.nocheck` line waives a folder.

## Version SPOT

`rules/spot.yml` keeps one source of truth per pinned version ([requirement 016](docs/requirements/rules/016-version-spot-drift.md)). Its pair catalogue, under `pairs` of `version.spot-drift`, names a source pin (an `npm` package in `package-lock.json` or `npm-shrinkwrap.json`, or a `pip` package pinned with `==` in a requirements file) and the copy of its version, such as `mcr.microsoft.com/playwright:v<version>` for `@playwright/test`; a pair without `name`, `source`, `ecosystem`, `package` or `copy`, or a copy without exactly one `<version>`, stops the check with exit 2. Where the snapshot pins a pair's source, `version.spot-drift` (medium) reports each copy in a build file (Makefile, Dockerfile, `*.env*` and `env.example`, compose, workflow, shell) whose version no source pin names, and `version.spot-literal` (medium) each copy spelled as a literal at all, since only a copy the build computes from the source, as a script that reads the lockfile does, follows a Dependabot bump. A change to a source file checks the copies of every build file, so a lockfile bump reports the copies it leaves behind; any other change checks the copies of the build files it touches. `version.duplicate-literal` (low) reports a version literal (`major.minor.patch`) of one name, such as `NODE_VERSION := 20.11.1` and `NODE_VERSION: 20.11.1`, that two or more build files spell, on the lines of the files the change touches; a workflow `uses:` line counts for none, since Dependabot bumps an action in every workflow at once, and changelogs, documentation, lockfiles and translations are no build files and stay out. `clean.duplicate-port` (medium) keeps one source of truth per port: a port number named in a port context (an `EXPOSE` list, `-p` or `--publish A:B`, a compose `ports:` block item `A:B`, a key or flag such as `PORT`, `HTTP_PORT`, `server.port`, `listenPort` or `--port`, a `published`, `target` or `listen` key, each followed by `:`, `=`, a Make assignment, a comma or a space, the port of a URL other than `docker://`, credentials included, of localhost or of an IP address) on two or more lines of the config or build files, in one file or in several (those of `version.duplicate-literal` plus `*.conf`, `*.ini`, `*.toml`, `*.cfg` and an Ansible role's `defaults/*.yml`, `vars/*.yml`, `meta/*.yml` but `meta/main.yml`, and `templates/*.j2`), is a finding; the files of one role (`roles/<name>/`) are compared only with each other, so independent apps of one repository that pick the same port never match, unless the repository holds exactly one role, whose files then count with those outside it. It is a finding on each line outside a port source that names the port's other lines and files, since a port source, or inside one Dockerfile an `ARG` or `ENV`, is the port's one definition and every other place references it; a `#` comment, whole or trailing, and a `;` comment line name no port. The port sources are the env files (`*.env*`, `env.example`) and the files a repository names as gitignore-style globs under `sources` in `.quality/ports.yml`, such as `meta/services.yml` of a role repository whose Ansible lookups and Makefile read every port from there; in such a declared source a key that assigns a number as its whole value, such as `http: 8080`, also names that port. An env file stays a port source even where a `!` glob of `sources` excludes it. A finding names the port sources that define its port; a `.quality/ports.yml` with another key, a repeated key, or `sources` other than a non-empty list of globs, or more globs than the `count` of `declared_globs` allows, stops the check with exit 2, also in a run without any config or build file, since the file itself selects the rule. `--all` scans the index, which equals HEAD when nothing is staged, never unstaged edits, and `--base HEAD` reports changed lines only, so run the rule after `git add` to see a fix. `clean.duplicate-id` (medium) keeps one source of truth per user or group id inside a Dockerfile (`Dockerfile`, `Containerfile`, `Dockerfile.*`, `*.Dockerfile`): a numeric id in an owner context (`-u`, `--uid`, `-g` or `--gid` of `groupadd`, `addgroup`, `useradd`, `adduser`, `groupmod` or `usermod`, `-o`, `--owner`, `-g` or `--group` of `install`, the owner argument of `chown` or `chgrp`, in shell or exec form, `--chown=` of `COPY` and `ADD`, and `USER`, each as `N`, `N:N`, `N:` or `:N`, quoted or not, a short flag's value attached or not) that the same file spells twice or more is a finding on each line spelling it, which names the other lines, since an `ARG` or `ENV` defines the id once and every other place references it as `${NAME}`; a reference, a name, a `#` comment line, a command quoted inside another one's argument, the body of a `COPY` or `ADD` heredoc and the reserved ids 0 (root) and 65534 (nobody) count for none.

## Hosted scan

The role `web-app-cst-quality-check` serves the scan as a web page ([requirement 002](docs/requirements/scan/002-hosted-quality-scan.md)).

| Command | What it does |
| --- | --- |
| `make up` | Builds the images and serves the page at <http://localhost:18098/>, or on the port `QUALITY_DEV_PORT` names; `make down` removes the stack and its volumes. Needs a vulnerability bundle at `$QUALITY_DEV_DB/bundle` (default `~/.cache/quality-check/dev-db/bundle`), created once with `quality db update --db <that path>`. An exported `INFINITO_CACHE_PACKAGE_URL` makes the Nix builds use that package cache's `raw-nixos-cache` repository. |
| `make test-service` | Unit tests of the web app and the launcher, in a virtual environment under `.venv/service`. |
| `make test-egress INFINITO_CORE_DIR=<core> EGRESS_RUNTIMES="<runtimes>"` | Egress tests against the stack of `make up`; the step flags run through that core checkout's container wrapper, and every launcher and test-proxy test runs once under each runtime of `EGRESS_RUNTIMES`, such as `"runc sysbox-runc"`, which `docker info` must offer. |
| `make verify-test INFINITO_CORE_DIR=<core>` | Pulls the role into a core checkout with custom-role support and runs core's full test suite, lints included. |
| `make verify-compose INFINITO_CORE_DIR=<core>` | Runs `verify-test` first, then deploys the role with Keycloak through that checkout and runs its Playwright spec. |
| `make verify-playwright INFINITO_CORE_DIR=<core>` | Pulls the role into that checkout again and reruns its Playwright spec against the stack `verify-compose` left running; the scans the deploy skips while the launcher timer is stopped run here. |
| `make test-live INFINITO_CORE_DIR=<core> QUALITY_LIVE_MEMBER=<user> QUALITY_LIVE_MEMBER_PASSWORD_FILE=<file>` | Live tests against the stack `verify-compose` deployed in that checkout: socket, fetch network, state mount, upload limits, rate limits, realm sign-in. |

## Distribution

| Command | What it does |
| --- | --- |
| `make test-distribution` | Builds `packages.default` and `packages.image`, then checks pins, notices, `quality doctor` and the image. |
| `make test-e2e QUALITY_E2E_SKILLS=<repo> QUALITY_E2E_PACKAGE_MANAGER=<repo> QUALITY_E2E_RUNTIME=<runtime>` | Builds both outputs and checks that the host binary and the image, run under that Docker runtime (core's `SANDBOX_RUNTIME`, such as `runsc`), print the same `quality doctor` output and report the same findings on both repositories; needs Docker and the test bundle `make test-integration` fetches. |

## Benchmarks

The speed criteria of [requirement 001](docs/requirements/scan/001-language-agnostic-quality-check.md) and its recall bound on core run apart from `test-unit` and `test-integration`. The core checkout is only read.

| Command | What it does |
| --- | --- |
| `make test-bench QUALITY_CORE_DIR=<core> QUALITY_DB_DIR=<db>` | Times `quality --version` of the built `packages.default` against 0.15 s as the median of 9 runs and its `quality check --all` on core, deep tier included, against 360 s on 20 CPUs, both timings skipped with the measured load as the reason when 50 % or more of the CPUs are busy in the 5 s before or after them, and checks that `clean.default-value` finds every shell, Python and JavaScript default of `tests/bench/default-value-hits.json`, the hits of `defaults.py` of the kvb-code-clean skill on the core commit named there, which `QUALITY_CORE_DIR` must hold. Needs `nix build .#default` of this tree and a fresh bundle of `quality db update`. |

## Author
Kevin Veen-Birkenbach <kevin@veen.world>
