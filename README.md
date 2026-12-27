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

`--staged` needs no database. It leaves out the deep tier, the rules that take long or read that database, and prints one line for each, such as `not_covered: clean.clones: runs only with --base or --all`. `--base` and `--all` add the deep tier, which reads the bundle of `quality db update`: mount it with `- <db>:/db:ro` and pass `--db /db`. `--rule <id>`, repeatable, runs only the named catalogue rules in any of the three modes, the checks the runner does itself and `.qualityignore.yml` staleness included; the database is then needed only when a named rule runs trivy or osv-scanner, so `quality check --base origin/main --rule test.text-presence` runs without `--db`, and an id outside the catalogue stops the check with exit 2. A check plans its memory budget as `memory_share` of `rules/limits.yml` of the available memory, the smaller of the host's `MemAvailable` and the room its cgroup's `memory.max` leaves, measured once when the session opens for the thread count and again after the snapshot is written, so a snapshot on a tmpfs such as `/tmp` counts against it. A killed run cannot remove its temporary folder, so the next run of the same command by the same user on the same machine does; it never touches the folder of a run that is still going, nor one that was renamed or copied. Each tool in `rules/tools.yml` names its `memory_mib`, the MiB it takes at start and per thread; the external tools start side by side while their estimates fit that budget, and a tool that does not fit waits until running ones end. Without `--threads`, each tool gets as many threads as the hungriest tool fits into the budget, at most the cores the check may run on, which `taskset` or a cpuset cuts below the host's; `--threads N` sets the count. The budget only schedules: the estimates are estimates, nothing limits a process's memory, and a tool whose estimate alone exceeds the budget, at `--threads N` or at the minimum of one thread, still starts once it runs alone, so set the container's `memory.max` for a hard limit. `quality db update --licenses <repo>`, repeatable, also stores the registry licences of the exact pins at each named repository's HEAD and in its staging index for `legal.dependency-license`; a pin without an SPDX licence there stays `unchecked`, and an update without `--licenses` keeps the stored licences. Run the service from a main checkout, because a linked worktree's `.git` file points outside `/src`.

### Refresh timer for a shared database

Without `--db` the bundle lives in `$XDG_STATE_HOME/quality/db` (`~/.local/state/quality/db`), a directory cleanups of the cache do not wipe. When that place lies in the checked repository, `quality check` stops with exit 2, since a repository never brings the databases that judge it; a folder you name with `--db` is taken as it is. A bundle an older release left in `$XDG_CACHE_HOME/quality/db` (`~/.cache/quality/db`) is copied there once, verified against its digest, by the first command that opens the databases while the new location is empty; until then `--staged` reads its licence index in place, verified against the index's own digest; the old copy stays for older releases that still read it, and `rm -rf ~/.cache/quality/db` frees its space once none runs any more. When `quality check` or `quality image` finds no bundle at all, it runs `quality db update` once and goes on; when that fails (no network, a read-only sandbox), it stops with exit 2 and the same `run quality db update` message. A corrupt or stale bundle is never replaced that way. `--no-db-update` turns the update off for offline and hermetic runs, such as the hosted scan.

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

### Kept answers of the licence scan

scancode, which serves `legal.foreign-origin` and `legal.foreign-copyright`, takes longer than all other tools together, so `quality check` keeps what it said about each file in `$XDG_CACHE_HOME/quality/scancode` (`~/.cache/quality/scancode`). A later check starts it only for the files it has no answer for, and not at all when it has them all ([requirement 032](docs/requirements/scan/032-fast-checks.md)).

- **What is kept**: per file the report of scancode: which of its licence rules matched on which lines, with the text of those rules, and the copyright lines, holders and authors it read, names and mail addresses included. The path of the file and the findings are not; the licence of the project, the waivers and the rules are applied anew in every check.
- **How long it counts**: for the same bytes, file name suffix, scancode with its rule data, options and calendar year. A file on which scancode timed out or may have stopped early is not kept, and the report names it as unchecked beside what was found in it.
- **Who can read it**: only you. An entry that is damaged or belongs to another user counts as absent, and a folder inside the checked repository, or reached through it, is never used, so no repository brings answers of its own.
- **How large it gets**: each run that adds answers cuts the store back to `store_mib` of `rules/tools.yml`, 256 MiB; the answers nobody used for the longest time go first. You can remove the folder at any time.
- **How to go without it**: `--no-scan-store`, as the hosted scan does. scancode also reads every file, without a word about it, where the folder cannot be made, as in a read-only container, and where it or the `quality` folder above it is a link, belongs to another user or is writable by others.

## Image scan

`quality image <ref|archive|dir>... [--json]` scans container images with Trivy and osv-scanner, offline, on the bundle of `quality db update` ([requirement 010](docs/requirements/scan/010-image-vulnerability-scan.md)). It writes one `security.vulnerable-image` finding per vulnerable package and image, in the schema of `quality check --json` plus `package`, `installed`, `fixed`, `vulnerabilities`, `engines` and `message`, and exits 1 when an image has a finding or stays unscanned.

- **Local only**: quality never pulls. A reference is exported from the local Docker daemon with `docker save`, once per image id; a `docker save` tar or an OCI layout directory is read as it is; for osv-scanner, which reads only the `docker save` form, the layout goes into a tar with a `manifest.json` naming its first image. A reference the daemon does not hold is listed as unscanned with the reason `not local`, as is an image an engine could not read, with the engine's first error line.
- **Bundle**: `quality db update` fetches Trivy's vulnerability and Java databases and the osv-scanner databases of every ecosystem in `rules/tools.yml`, the Debian, Alpine and Ubuntu packages included; an image with JAR files stays unscanned on a bundle without the Java database or without the Maven ecosystem, so run `quality db update` once after an upgrade that adds one of them.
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
    permissions:
      actions: read
      contents: read
      security-events: write
    uses: infinito-nexus/quality/.github/workflows/quality.yml@<commit> # <release-tag>
  ruff:
    uses: infinito-nexus/quality/.github/workflows/tool.yml@<commit> # <release-tag>
    with:
      tool: ruff
      args: check src tests
```

`quality.yml` needs all three permissions since v1.6.0. A caller that grants fewer ends as `startup_failure`: GitHub starts no job, so the pull request shows no failed check, only a missing one.

## Settings files

`.qualityignore.yml` and the files below `.quality/` tell quality what a repository wants. Quality also checks repositories of other people, so it reads these files as untrusted input ([requirement 036](docs/requirements/scan/036-settings-files.md)). What they may hold stands under [Code scanning](#code-scanning), [Layer contracts](#layer-contracts), [Pins](#pins), [Conventions](#conventions), [Waivers](#waivers), [Agent repositories](#agent-repositories), [Version SPOT](#version-spot) and [Time limit](#time-limit).

A settings file that quality cannot read stops the check with exit 2 and a sentence that names the file. `is not valid YAML` also stands for a repeated key, a list as a key and lists or mappings nested deeper than 100 levels. A link in place of a settings file is refused, and so is a NUL character (`"\0"`) in a text.

The limits below are checked before any tool runs, for `.qualityignore.yml` and every `.yml` file below `.quality/`, and no setting raises them. The sentence names the line where the part that is too large starts, except for the size and the `%` lines. Each key, text, number, list and mapping counts as one value. An alias (`*name`) counts as everything it stands for, and entries merged in with `<<` count too.

| Limit | At most |
| --- | --- |
| size of a file, and of the files below `.quality/` together | 524,288 bytes |
| entries of a mapping | 512 |
| keys and values of a file below `.quality/` | 2,000 |
| keys and values of `.qualityignore.yml` | 20,000 |
| characters of all texts of a file | 524,288 |
| length of a key or a number | 1,024 characters |
| directives, lines that start with `%` such as `%TAG` | 10 |

### Time limit

A check ends after 600 seconds, counted from the moment its databases are there ([requirement 042](docs/requirements/scan/042-run-time-limit.md)). At the limit it ends every tool and git call it started, prints no finding, leaves the file of an earlier `--sarif` as it was and exits 2 with a sentence that names the limit and each rule, file and tool that was still open, or says that none was, between two steps. With `--json` it prints `{"stopped": {"seconds": 600, "open": [{"rule": "clean.clones", "file": "a.py"}, {"tool": "ruff", "files": 12}]}}` instead; `file` is null for a rule that compares many files, and `files` is null for a program that gets none, such as git.

A repository that needs longer sets `check_seconds` in `.quality/limits.yml`, a whole number from 600 to 3000:

```yaml
check_seconds: 1800
```

`--base` takes the value from the base side and `--all --waivers-from <ref>` from the merge base with `<ref>`, so a change cannot raise its own limit; a faulty file there counts as absent, one on the checked side stops the check. `quality check --check-seconds <n>` lowers the limit for one run and never raises it. A tool still ends at its own `timeout` of `rules/tools.yml` when that comes first, so a repository that needs scancode's 1800 seconds sets a higher limit.

## Code scanning

`quality check --all --sarif <file>` also writes the full scan as SARIF 2.1.0 with one run per tool ([requirement 013](docs/requirements/scan/013-code-scanning-results-per-tool.md)): each tool of `rules/tools.yml` that ran gets a run whose `tool.driver.name` is its key there and whose `automationDetails.id` is `quality/<tool>/`, and the checks the runner does itself go to the run `builtin`. A result carries the catalogue rule as `ruleId`, a level from its severity (critical and high `error`, medium `warning`, low `note`) and the repository-relative path with its line, the first line for a finding on a whole file or folder. A waived finding, by a `.qualityignore.yml` entry or an inline `nocheck`, is left out, since code scanning keeps a result with a suppression open as an alert. A finding of a group, such as one side of a `clean.clones` clone, names every other side: as `relatedLocations` with path, first and last line in SARIF, as `related` entries of `path`, `start` and `end` in `--json`, and as `(related <path>:<start>-<end>, ...)` in the text report. `--waivers-from <ref>`, only with `--all`, reads the entries for hard and changed_only rules from `.qualityignore.yml` at the merge base with `<ref>`, as `--base` does, so a pull request's upload cannot mark its own hard finding as suppressed; such a head entry is then never stale, and `quality.yml` passes the pull request's base. `--audit <out>/run-<tree>` adds the `kvb-quality-audit` run of that audit: its confirmed and unvalidated findings, those it carried over from an earlier audit included, and the attestation's verdict, range and tree in `run.properties`, and exits 2 unless that tree is HEAD's and the index scanned equals it; `kvb-release-cut` keeps reading the attestation file, never the alerts. That tree check binds the index only: the run of a tool that lints the work tree, such as `passledger`, carries `"input": "worktree"` in its `run.properties`, so it never claims the attested tree.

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

Pin discovery and `.quality/pins.yml` are the input of `version.image-pin-class`, `version.unwatched-pin` and `version.waiver-placement` ([requirement 017](docs/requirements/rules/017-generic-checks-from-core.md), decision 3). Discovery finds pins by itself: each `FROM` of a Dockerfile or Containerfile, `services.*.image` of a compose file (`compose.yml`, `docker-compose.*.yaml` and their templates), and `jobs.*.container` and the job and step `uses:` of a workflow. A value built from a variable or a Jinja tag pins nothing. A repository whose pins live elsewhere declares them in `.quality/pins.yml`: `sources` lists entries of `files` (globs in `.gitignore` syntax) and the keys of one mapping that hold the image, `image`, and its version, `version`, at least one of the two, and with both of them a mapping that names only an image without a tag pins nothing; `updater`, optional, lists keys one of which stands beside a version that the repository's own updater moves, so `version.unwatched-pin` counts it as watched; `waiver`, optional, is the regex of the repository's own marker that keeps a pin as it is, matched on the pin's line or the nearest non-blank line above it in linear time, so it follows the limits of a regex of `.quality/comments.yml` and may cost at most 2,000,000 steps over all lines read. Discovery refuses a malformed file with an error naming the key, and the check stops with exit 2:

```yaml
sources:
  - files: [roles/*/meta/services.yml]
    image: image
    version: version
    updater: [update]
waiver: 'nocheck:\s*docker-version'
```

The `dockerfile` kind holds `Dockerfile`, `Containerfile`, `<name>.Dockerfile`, `Dockerfile.<variant>` such as `Dockerfile.ci` or `Containerfile.base`, and their `.j2` templates (decision 8). hadolint reads plain files only; quality's own Dockerfile enforcers read a template with every Jinja tag blanked, so its lines and columns stay those of the template. `coding.dockerfile-arg-scope` flags a `FROM` that expands a variable no `ARG` before the first `FROM` declares, since an `ARG` inside a stage is invisible to it; `${NAME:-default}`, `${NAME:+text}` and BuildKit's own platform arguments such as `$BUILDPLATFORM` need no declaration.

Four rules read compose files, found by a top-level `services` mapping whatever the file is called. `coding.compose-build-host-network` flags `network: host` in a `build`, which buildx bake refuses. `coding.compose-bind-missing` flags a relative bind source the repository does not hold, since Docker silently creates an empty directory for it: a source counts as held when it exists below the folder of the file or a folder above it, stands below a link or submodule, or is named by a `.gitignore` and so generated. Variables are filled in from the `env_files` of its enforcer, and a source with an unknown one is not judged. `coding.compose-override-undefined` flags a service of an `*.override.yml` that no compose file of the repository defines with an `image`, `build`, `extends` or `provider`. `coding.compose-bare-dollar` also reads templates and flags a `$` that opens no variable, which `docker stack` refuses; `$$` is one dollar for both runtimes.

Two rules read what a workflow depends on. `coding.workflow-missing-file` flags a line naming a workflow, a local action or a script the repository does not hold: the `uses: ./` and the scripts of the `run:` blocks of a workflow, and in shell scripts and Makefiles too the workflow files named by their path or handed to `gh workflow run`, which must also have a `workflow_dispatch` trigger. A script counts where its first folder exists, and not where a step writes it, tests for it or checks it out, or a `.gitignore` names it. A shell script's `source "${SCRIPT_DIR}/..."` is checked the same way. `coding.workflow-input-undocumented` flags a line reading a secret or a variable that the page for it does not name; the `pages` of its enforcer say where, and a repository without that page is not judged.

`coding.workflow-caller-rights` flags a job that calls a workflow and gives it fewer rights than its jobs ask for, which GitHub answers with a run that starts no job ([requirement 041](docs/requirements/rules/041-caller-rights.md)). It reads `permissions` as GitHub does, through calls of calls, and passes over a job without any, since the default of the repository is in no file. A call of `quality.yml` from another repository is judged with the rights of the installed version, unless its ref or the comment behind its commit names an older one; any other call of another repository is not judged. A note below the finding names both jobs and the missing right and shows the `permissions` the job needs:

```text
coding.workflow-caller-rights: .github/workflows/ci.yml:9 job quality gives too few rights: job check of infinito-nexus/quality/.github/workflows/quality.yml@v1.9.0 asks for actions: read, security-events: write; let job quality say
    permissions:
      actions: read
      contents: read
      security-events: write
```

## Online checks

A dead link and a deleted image look fine in a file; only a request shows them. `quality check --online`, with `--all`, `--staged` or `--base REF`, sends those requests for three rules ([requirement 017](docs/requirements/rules/017-generic-checks-from-core.md), wave 2):

| Rule | Asks | Finding |
| --- | --- | --- |
| `clean.unreachable-url` | the server of each literal URL in a tracked text file | 404, 410, or a host without a DNS entry |
| `version.image-missing` | the registry of each pinned image, `.quality/pins.yml` included | the registry does not serve the tag or digest |
| `version.image-pin-class` | the registry of each image pinned by a digest without a tag | the registry publishes a version tag |

- **No verdict is no finding**: without `--online`, without a network and behind a proxy each rule is `not_covered`. So is a host that times out or answers 401, 403, 429 or 5xx, with the reason and the number of its links or images. The DNS counts as reachable once one of the `canaries` in the rule answers.
- **A change answers for what it adds**: `--staged` and `--base` leave out every target that the files of the change held before.
- **What counts as a link**: a URL that starts with `http://` or `https://` and is written out in full. One with a placeholder, a pattern or a private host in it is no link. An escaped spelling such as `https:\/\/` and an IPv6 address are not read.
- **Waivers**: `.qualityignore.yml` and a nocheck keep a target from being asked for. One for `clean.unreachable-url` or `version.image-missing`, or for the whole group `clean` or `version`, is never called unused, because a check without requests cannot know.
- **A digest that is meant**: mark it with the `waiver` marker of `.quality/pins.yml`. Any other waiver of `version.image-pin-class` counts as unused there, because without `--online` the rule finds nothing in a digest. The marker does not hide an image that is gone: `version.image-missing` still asks for it.
- **The files choose the addresses, so they are not trusted**: only http and https on ports 80 and 443, only public addresses, none of this machine or its own IPv6 network. The address is checked on the connection itself and again after each of at most five redirects. No token, cookie, `.netrc` or user name of yours leaves. A link whose query names a secret, such as `token` or `X-Amz-Signature` (`secrets` in the rule), is not sent but `not_covered`; a secret in the path of a link cannot be told apart and is sent. A registry gets the anonymous token that the token service it names hands to anybody. One request at a time goes to a host, HEAD first, and only status and headers are read, apart from the token and the tag list of a registry.
- **Bounds**: the `online` settings of each rule in `rules/clean.yml` and `rules/version.yml` limit the time per request, and the time and the number of requests per rule, and the size of an answer. What a bound cuts off is `not_covered`, with the count. The requests also end 30 seconds before the [time limit](#time-limit) of the whole check.
- **Behind a proxy**: when one of `HTTP_PROXY`, `HTTPS_PROXY` or `ALL_PROXY` is set, nothing is asked. The proxy would look up the name itself, so nothing could check which address a request reaches.
- **What a host learns**: the address of the machine, as with any request, and which link or image was asked for. So the flag is off unless it is given. Before the first link or image of a rule, the hosts of its `canaries`, such as github.com or registry-1.docker.io, are asked in turn until one answers, even when no file names them; that request names no link or image.
- **Code scanning**: `--sarif` refuses `--online`. An upload replaces the earlier results, so the next one that gets no answer would close the alert of a dead link.
- **Hosted scan**: it never sends these requests. Only the command line sets the flag, no file of the repository and no variable, and its scan container has no network.

## Conventions

The `convention.*` rules check house style and run in every repository (decision 6). `.quality/conventions.yml` turns them off: `enabled: false` silences all of them, `disabled` lists single rule ids, each of which must name a catalogue `convention.*` rule. Each side of a `--base` check reads its own file, and a malformed one on the checked side stops the check with exit 2:

```yaml
enabled: false
```

`convention.own-ruff` runs the bundled ruff once more with the settings the repository chose itself ([requirement 031](docs/requirements/rules/031-own-linter-settings.md)), so its own linter speaks before the commit. For each Python file the closest `.ruff.toml`, `ruff.toml` or `pyproject.toml` with a `[tool.ruff]` table counts, with its rule selection, `per-file-ignores`, `exclude`, `include` and `noqa` comments; a repository without such settings gets nothing, and notebooks stay out. Under `--staged` and `--base` a finding counts when the change adds a line of the range ruff names, and it prints ruff's own code, such as `(value SIM117)`. What a catalogue rule reports there already is left out: F401 comes as `coding.unused-import` alone.

The settings are untrusted. ruff runs in a tree of its own, without cache, fixes or ignore files, within limits of time, memory and output, and gets no settings that reach outside the repository. Settings it may not or cannot use leave their files uncovered, and the report names the reason, such as `not_covered: convention.own-ruff: ruff.toml: required-version does not admit the bundled ruff`: an `extend`, `src` or `namespace-packages` that is absolute, climbs out over `..` or holds `~` or `$`, an `extend` that names a link or itself, a file that is a link, larger than 128 KiB or no TOML 1.0, an unknown setting or rule, and a pattern that is absolute, holds an escape or more than 16 choices or matches the temporary folder, as `*tmp*.py` does.

Two readers serve the conventions on Makefiles and env files ([requirement 017](docs/requirements/rules/017-generic-checks-from-core.md)). `convention.make-target-order` reports each target that stands behind one its name sorts before; without `.DEFAULT_GOAL` the first target, which a bare `make` runs, may have any name. `convention.make-comment-schema` wants the comment block above a target to be one line that says what the target does, then only `Usage:`, `Example:`, `Note:`, `Param <name>:` and `Param: <name> - text` lines, and a `.PHONY` line that names one target to stand directly above that block. `convention.env-key-order` reports each entry of a `.env` or `.env.j2` file that stands behind one its key sorts before, unless the template holds a `{% %}` statement. `convention.env-comment-lines` allows one comment line of at most `width` characters, 140, directly above an entry, and wants one above every entry of a file its `documented` patterns name, `env/*.env` and the root `.env`.

`clean.comment` accepts a tool directive, a parameter doc, an `Exception:` note and two kinds of prose ([requirement 027](docs/requirements/rules/027-file-header-and-docstring-summary.md)): a file header, the comments before the first code of a file (a shebang aside) or a Python module docstring, of at most `header_lines` lines of text, 3, without a list item; and a Python function or class docstring of one summary line, optionally followed by its parameter-doc sections after a blank line. Each such line holds at most `summary_width` characters, 100; both caps live in `rules/comments.yml`. Every other comment, a comment inside a body included, is a finding, an over-long header or summary too.

These conventions on names and documents come from core's tests ([requirement 017](docs/requirements/rules/017-generic-checks-from-core.md)):

- `convention.docs-only-documents`: `docs/` holds documents, pictures, diagrams and the data of a page, but no scripts apart from the `conf.py` and `Makefile` of Sphinx. A site with scripts of its own in `docs/` turns the rule off.
- `convention.test-file-prefix`: a Python file below `tests/` or `roles/<role>/tests/` starts with `test_`, or with `_` for a helper. `conftest.py`, the top-level `tests/utils/`, `fixtures/` folders and the `e2e` tests of a role are free.
- `convention.test-file-location`: a `test_*.py` lies below `tests/` or, for the tests of one Ansible role, below `roles/<role>/tests/`.
- `convention.branch-name`: the checked-out branch is named `<prefix>/<topic>`, and the prefix says what the change is, not who made it: `feature`, `fix`, `update`, `chore`, `documentation` or `agent` ([requirement 034](docs/requirements/repo/034-branch-names-and-labels.md)). The default branch, release branches and the names GitHub or a bot gives are allowed too. Only a check of every file, as `--all` is, judges it, and never on a detached commit, as a pull request in CI is.
- `convention.workflow-step-name`: the name of a workflow, job or step and the description of a dispatch input do not start with A to Z or a digit, so an emoji can lead, and fit into 80 characters.
- `convention.workflow-dispatch-name`: the name of a workflow a person starts fits into the 25 characters of the menu.
- `convention.workflow-file-prefix`: the file name says what starts the workflow: `cron-` for a schedule, `call-` for `workflow_call`, else `entry-`. The `run-name` of a scheduled workflow shows ⏰ for its scheduled runs only, and its `name` does not start with it.
- `convention.claude-settings-order`: the lists of `.claude/settings.json` are in ascending order.
- `convention.package-changelog`: a `debian/changelog` or RPM `%changelog` holds each release of `CHANGELOG.md` and of the file names in `docs/changelog/`, from its oldest entry on, and no other. A missing release is reported on the next older entry, also when the change touches only `CHANGELOG.md`. An `UNRELEASED` entry may name a release to come.
- `convention.requirement-state`: a `docs/requirements/**/NNN-*.md` has a section "Acceptance Criteria" with a box `[ ]` or `[x]` per criterion. An open box is a state and no finding; no box at all, or one such as `[]`, is one.

`legal.credit-link-mismatch` reads the `## Credits` sections. It reports a person or project that is linked to another address than in more than half of its linked credits, or that stands there in bold without that link. A page below the same address is no other address, and a tie between two addresses is not reported.

## Waivers

A comment on the finding's line waives it: `nocheck: <rule> -- <reason>` behind the comment marker `rules/kinds.yml` gives the file's kind, where a group such as `coding` names all its rules. A `.nocheck` file waives rules for its folder and every folder below it, one `# nocheck: <rule> -- <reason>` per line; a line naming nothing in the catalogue is left to the project's own lints, and a catalogue line without a reason stops the check with exit 2. It also waives a measure of the folder itself, such as `clean.folder-items`, but no other finding on it, so a foreign folder cannot excuse its own missing licence. In `.qualityignore.yml`, `/pkg` is the folder and all that lies in it, `/pkg/` only what lies in it. A hard rule is waived only in `.qualityignore.yml`, a changed_only rule there or inline; the `--base` entries of that file come from the base side, so a change cannot waive its own finding there: a `.nocheck` line naming a group waives only its other rules, and one naming nothing else exits 2. Under `--staged` and `--base` an inline `nocheck` of a changed_only rule counts only on a line the base side already holds, never on one the change adds; the added lines come from a text diff that reads quoted names and ignores `-diff` attributes, and a file whose content the change alters but that diff holds no header for counts as added on every line, for these nochecks and for the pairs of the differential gate alike. Both modes compare the findings that waivers leave open: on the new side its own waivers, on the old side its own and the `.qualityignore.yml` and `.nocheck` entries of the new one. So a waived old finding hides no new one of its kind, and a change that removes a waiver, or moves a file out of its reach, gets the finding back in the files it changes. A change that waives an old finding with an inline nocheck makes room for one like it in the same file, or for the same line in another changed file, as fixing it would. `--all` stops on a `.nocheck` or `.qualityignore.yml` entry that waives nothing.

A changed Python file the hard rules for Python cannot judge is itself a finding ([requirement 001](docs/requirements/scan/001-language-agnostic-quality-check.md), decision 30). `security.unread-python` reports a changed file ruff cannot decode or parse, and a Python script named `Pipfile` or `poetry.lock`, which ruff takes for TOML. Save the file as UTF-8, repair its syntax or rename it; a file whose syntax is newer than the Python that runs Quality needs a newer Python there; a file that has to stay as it is, such as a test fixture, needs an entry with its path in the `.qualityignore.yml` of the base side. A name the file binds more than once, as in `except ImportError: os = None`, hides no call: `security.eval-exec`, `security.tls-disabled` and `security.shell-exec` judge a call through it by every import that binds the name in its scope and by the builtin of that name (decision 31), so define a function named `eval` above the functions that call it. A file with more such names than `names_max` in `rules/security.yml` allows counts as one the rules cannot judge. A second name for the function or its module, such as `e = eval`, `getattr` and `globals()` stay unseen. `security.python-encoding` reports the coding line of a file Python reads as another text than the UTF-8 one every tool judges, as with `# coding: utf-7`, or that names a codec Quality does not know (decision 32); save the file as UTF-8 and drop that line.

A catalogue entry that sets `waivable: false`, such as `test.fixture-copy`, `test.text-presence`, `test.presence-assertion`, `test.value-pinning` and `clean.refused-waiver`, takes no waiver at all ([requirement 020](docs/requirements/rules/020-fixture-copy.md) decision 6, [requirement 021](docs/requirements/rules/021-text-presence-without-waivers.md)): no nocheck, `.nocheck` line or `.qualityignore.yml` entry clears its finding, not even through a group name. `clean.refused-waiver` reports each nocheck, `.nocheck` line or entry naming such a rule by its id at its own line, with a note naming that rule, and `--all` does not treat such an entry as stale. `--rule` naming such a rule also reports the refused waivers that name it. An entry without `waivable` stays waivable, and any value but a boolean stops the check with exit 2.

A repository with its own waiver markers declares their spelling in `.quality/comments.yml` ([requirement 007](docs/requirements/rules/007-repo-directive-spellings.md)): `directives` lists groups in the schema of `rules/comments.yml` (`tool`, `spellings`, optional `languages`, `marker`, `tight`, `position`), whose comments `clean.comment` then accepts, and `pragmas_allowed` lists the tool pragmas `clean.tool-pragma` lets through. A regex of either key, `marker` included, must compile in Python and in Rust's regex crate and is matched in time linear in the comment, so it may use no backreference, look-around, atomic group or possessive quantifier, and its counted repeats may expand to at most the `pattern_steps` of `rules/comments.yml`, 1000 steps. `position` is `trailing` or, as in `{first: 5, last: 0}`, how many lines at the start and at the end of a file may hold the comment. A declared directive waives nothing; each side of a `--base` check reads its own file, and a malformed one on the checked side stops the check with exit 2:

```yaml
directives:
  - tool: core lint waivers
    spellings: ['nocheck:\s*[a-z0-9-]+(?:,\s*[a-z0-9-]+)*']
pragmas_allowed: ['noqa:\s*[A-Z]+\d+(?:,\s*[A-Z]+\d+)*']
```

`clean.default-value` lets an empty default pass (`""`, `false`, `null`, an empty container), since it sets no value of its own. In JavaScript and TypeScript `x ??= new Y()` passes too, an object made on its first use, but not with an argument, which would be a value. `.quality/defaults.yml` lists the files where it counts too ([requirement 017](docs/requirements/rules/017-generic-checks-from-core.md)): each entry of `strict` holds `paths` as gitignore patterns and, if only some names count, `names` as globs. Read there are `${NAME:-}`, the `ARG` of a Dockerfile, and `.get("NAME", "")` and `getenv` in Python; without `names`, every such `.get` counts, also one on a plain dictionary. In a shell script `${NAME:-}` and `${NAME-}` still pass, since they only read an unset name under `set -u`, while `${NAME:=}` and `${NAME:-""}` are findings. The entries hold at most 256 globs together. Each side of a `--base` check reads its own file, and a malformed one on the checked side stops the check with exit 2. For example:

```yaml
strict:
  - paths: [Dockerfile, "/compose/*.yml"]
  - paths: ["*.py", "*.sh"]
    names: ["INFINITO_*"]
```

`clean.em-dash` refuses an added em dash in every kind `coding.conflict-marker` covers ([requirement 008](docs/requirements/rules/008-no-em-dash.md)); translation catalogues (`.po`) have no kind and stay out.

`clean.markdown-broken-link` reports an inline Markdown link to a file that is not there, to a folder without an index page, and to a heading its Markdown file does not hold ([requirement 017](docs/requirements/rules/017-generic-checks-from-core.md)). The anchors of a file are those GitHub makes from its headings, a repeated heading numbered, plus an explicit `{#id}` behind a heading and the `id` and `name` of its tags, all compared without case. A change that rewords a heading is told each link it breaks, also in a file it does not touch; a link to a file the change removes is found there only by `--all`. Not looked up are reference links, HTML links, line anchors such as `#L12`, files that are not Markdown, a file with a heading such as `# {{ title }}`, and an anchor that a template of the file's name holds, as `README.md.j2` does for every `README.md`.

Three rules find Python names nothing reads ([requirement 017](docs/requirements/rules/017-generic-checks-from-core.md)). `coding.unused-global` reports a module-level variable that its module neither reads nor lists in `__all__`; it judges a module with a literal `__all__`, and in an `__init__.py` without one each computed constant such as `ROOT`. `coding.unused-import` and `coding.unused-local` add to ruff what ruff takes for intended: an `import x as x` outside `__init__.py`, and a local such as `_name`; a package that ships `py.typed` hands such an import on. A global or import that another file of the repository imports, reads as an attribute or names in a string such as `patch("app.settings.LIMIT")` or `run("app.web:app")`, or that a Dockerfile, service or script starts as `app.web:app`, is used, and names such as `_`, `__version__` and `unused_token` say it themselves.

Style sheets, templates and browser tests have rules of their own. `coding.css-split-var-fallback` reports a `var(--a, 0 0 ) red` whose last value fell out of the parentheses, and `coding.css-vendor-pseudo-list` a selector list that holds a pseudo such as `::-moz-selection` beside a selector without that vendor's prefix, since another browser drops the whole rule, a `::-webkit-` element aside, which every browser accepts; both read `.css`, `.scss` and their templates. `coding.jinja-leaked-expression` reports template text such as `(' ~ scope ~ ')` or `a' if x else 'b` outside every tag, Python templates and templates with delimiters of their own aside, `coding.syntax-error` a template Jinja cannot parse, read by a reader of Quality's own that knows the `do`, loop control, `trans` and `debug` tags and leaves a template with another extension's tag unjudged, and `clean.static-template` a `.j2` file below `roles/<role>/templates/` without any tag. `coding.env-empty-fallback` reports a `const base = process.env.BASE || ""` in JavaScript or TypeScript where neither the statement nor the rest of the file asks whether the value is empty, and `coding.playwright-ignored-timeout` a `timeout` handed to `isVisible()` or `isHidden()`, which Playwright ignores.

`coding.python-shebang` wants `#!/usr/bin/env python3` in line 1 of a Python script, also as `env -S python3 -u`, and `#!/usr/bin/python` in an Ansible module below one of its `module_folders`, `library` and `plugins/modules`, since Ansible replaces only that spelling by the interpreter of the host. `coding.shell-not-executable` reports a script below a root folder of `folders`, `bin`, `script` and `scripts`, that starts with `#!` and has no execute bit in git; a file without `#!` is a library. `coding.sh-pipefail` reports a text that sets `pipefail` and runs under `sh`, which is dash on Debian and Ubuntu and refuses the option: in a Python list such as `["sh", "-c", TEXT]`, with `TEXT` followed through the variables of the module, in the `command:`, `shell:`, `raw:`, `argv` and `entrypoint:` of a YAML file, also behind `docker exec`, and through `executable: /bin/sh`; a body that hands its text to `bash -c` or first asks in a subshell whether the shell knows the option is none, and neither is a container of an alpine or busybox image, whose `sh` knows it. `coding.dnf-no-assume-yes` reports a `command:`, `shell:` or `raw:` task that runs `dnf`, `dnf5`, `microdnf` or `yum` without `-y`, a reading subcommand such as `list` and a call that gets its answer through a pipe or `stdin:` aside. `clean.self-path-reference` reports each line with the file's own path, which goes stale when the file moves; the name of a root file, a workflow's path filter and `hashFiles()`, a link to the file at one commit, `CODEOWNERS` and passledger's `covers:` line stay allowed. `test.empty-test-file` reports a `test_*.py` below `tests/`, `test/` or `roles/<role>/tests/` in which no runner finds a test; a file that imports tests, inherits them, hands its `globals()` on or calls the `scenarios()` of pytest-bdd has some.

`coding.structural` reports a repeated YAML mapping key through a builtin that composes every document with PyYAML, constructing nothing, and compares the tag and decoded value of each key within its mapping, so `"a \"x\""` and `'a "x"'` are one key while `1` and `"1"` are two; the finding stands on the later key's line. A merge key `<<` is not compared, so a merged key may be overridden, each anchored node is read once however many aliases name it, and a file PyYAML cannot compose has no such finding, since `coding.syntax-error` reports it, as it does a file that nests more than 100 levels or whose tags, written out, hold more than 5,000,000 characters. ast-grep compared the text of a key node only through its named children, which in a double-quoted scalar are its escape sequences alone, so it took distinct escaped keys for one, and skipping escaped keys missed repeated ones; a repeated JSON key stays with ast-grep.

`coding.make-phony` reports a Makefile target that no `.PHONY` line declares and whose rule builds no file of its name (the recipe writes neither `$@` nor the name, and not every prerequisite is a path), and a `.PHONY` name no rule defines or needs. `coding.make-missing-target` reports a `make <target>` in a shell script, a workflow `run:` step or a recipe that no Makefile there defines, also one run into the variable after it as in `make deploy-mode=fast`. In `AGENTS.md`, `CLAUDE.md` and `GEMINI.md` it reads the code spans and shell blocks, so an agent guide names no command that is gone. It follows `cd`, `-C`, `working-directory:` and `include`; quoted text and heredocs are no calls, and where a folder or the names a Makefile defines cannot be read from the text, as after `cd "$project"` or with `$(eval …)`, or where `docker` or `kubectl` runs the call elsewhere, it stays silent.

`coding.env-file-syntax` reports each line of an env file or env template that is neither blank, comment nor `KEY=value`, a key that is no name, a `#` outside quotes in the value, which some parsers take for a comment and others for text, and in a plain file blanks around the `=`; in a template `coding.env-value-whitespace` reports those. A line whose key only Jinja knows is not judged.

`clean.embedded-code` flags a body of two or more non-blank lines handed to an interpreter as text ([requirement 018](docs/requirements/rules/018-embedded-code.md)): the code argument of `sh`, `bash`, `dash` or `zsh` with a flag holding `c` such as `-c` or `-lc`, of `python -c`, `node -e`, `php -r`, `perl -e` or `ruby -e`, and a heredoc or here-string fed to one of them. It reads workflow `run:` blocks, the YAML script keys (Ansible `shell:`, `command:`, `script:`, `raw:`, `cmd:` and `argv` lists in their `ansible.builtin.*` and `community.*` forms, compose `command:` and `entrypoint:`), shell scripts, Makefile recipes, Dockerfiles, Python `subprocess`, `os` and `asyncio` calls and JavaScript `execa` and `child_process` calls. In Python, JavaScript and TypeScript a string written to a file (`write_text`, `write`, `fs.writeFileSync`, `writeFile`, `appendFile`) is a finding too when it starts with a shebang or `<?php`, the target ends in `.sh`, `.bash`, `.zsh` or `.php` and the text has two or more lines, or the same path is made executable; the string may be a literal or a name its scope binds to one just once, and YAML, JSON and plain-message writes stay clean. The body of a shell, and a heredoc fed to no interpreter such as `RUN <<EOF`, is read once more, so each nesting level is a finding of its own. No comment can follow the opening quote of a body, so its nocheck may also stand alone on the line above the call. `clean.inline-script` measures the same YAML script keys and every Dockerfile RUN body against its limit of 11 logical lines. `clean.inline-shell-logic` flags a workflow `run:` block that holds shell logic, however short: `if`, `for`, `while`, `until`, `case`, `select`, `function` or `[[` where a command starts, a pipe, `&&` or `||`, also inside a `$( )` or backtick substitution within double quotes. The logic belongs in a script file the step calls; a plain sequence of commands stays inline. Only steps that bash or sh runs are read, so a `shell: python` step is not; a step whose shell an expression picks, such as `${{ matrix.shell }}`, is read, since the value is unknown before the run, and a step that jobs with different shells share is read when one of them is bash or sh. In a literal block (`run: |`) the finding sits on the line of the logic and its nocheck is a shell comment on the line above it; a folded or plain block joins its lines, so there the finding sits on the `run:` line and its nocheck is a YAML comment on that line or alone on the line above it.

`clean.inline-shell-script` flags a shell script written inside YAML, workflows aside ([requirement 028](docs/requirements/rules/028-inline-shell-script.md)): a shell text that runs two or more commands one after another, split by `;`, `&`, a line break or a second `&&` or `||`, or that holds `if`, `for`, `while`, `until`, `case`, `select`, `function` or `[[` where a command starts. A single command or pipeline stays allowed, also with one `&&` or `||` fallback such as `bao auth list | grep -q x || bao auth enable x`. It reads the value of Ansible `shell:`, `raw:` and `cmd:`, the body an `sh -c` or `bash -c` runs in any script key or `argv` list, nested bodies included, and the value of a key of the same file that an `sh -c {{ NAME }}` names in what the file runs, directly or through a var it reaches by `{{ NAME }}`; a `debug` message that merely spells `sh -c` runs nothing. The script belongs in a shell file the task runs, such as `files/shell/<name>.sh` fed to `sh -s` through `lookup('file')`. The finding sits on the line of the YAML value. Where a keyword such as `while` gave the finding, the text report, `--json` and `--sarif` name it as the finding's `value`; a plain sequence of commands has none.

`clean.inline-sql` flags a SQL statement handed to a database call as a string literal ([requirement 026](docs/requirements/rules/026-inline-sql.md)): a literal, raw string, template literal or literal concatenation that starts, after whitespace and SQL comments, with `SELECT`, `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `WITH`, `CREATE`, `ALTER`, `DROP`, `TRUNCATE`, `REPLACE` or `UPSERT`, in any case. It reads Rust `sqlx::query`, `query_as`, `query_scalar`, `query_with`, `query_as_with` and the macros `query!`, `query_as!` and `query_scalar!` with their `_unchecked` forms plus `.execute`, `.prepare` and `.query`; Python `.execute`, `.executemany`, `.executescript`, `.mogrify`, `.raw` and SQLAlchemy `text`; JavaScript and TypeScript `.query`, `.execute`, `.raw`, `.prepare` and `.exec`; Go `Query`, `QueryRow`, `Exec`, `Prepare` and their `Context` forms; Java and Kotlin JDBC `prepareStatement`, `prepareCall`, `addBatch`, `execute*`, `createNativeQuery` and `@Query`; PHP `->query`, `->prepare` and `->exec`. A query from a `.sql` file (`sqlx::query_file!`, `include_str!`, a read file), a query builder and SQL in `.sql` files stay clean. No comment can follow the opening quote of a multi-line query, so its nocheck may also stand alone on the line above the call.

Markup keeps only configuration and loaders inline ([requirement 025](docs/requirements/rules/025-inline-css-js-in-markup.md)). In `.html`, `.htm`, `.xhtml`, `.svg`, `.php`, `.phtml`, `.md`, `.mdx`, `.vue` and `.svelte` files, and in templates of the first four (`.j2`, `.jinja`, `.jinja2`, `.twig`, `.erb`, `.hbs`, `.handlebars`, `.mustache`, `.njk`, `.ejs`, `.liquid`), `clean.inline-script` measures each script the browser runs and `clean.inline-style` each `<style>` body; a block fails above `limit` logical lines or above `characters` characters, counted on those lines without their indentation. Blank lines and lines holding only a `//`, `/* */` or `<!-- -->` comment do not count; a template tag inside a block counts as text. Scripts with `src` or a data type such as `application/json`, `application/ld+json`, `importmap` or `speculationrules` are never measured. `clean.inline-style` also flags a `style` attribute with more than `declarations` declarations, and `clean.inline-handler` flags every `on*=` event handler attribute. Fenced Markdown code blocks and code spans are skipped. The nocheck stands on the opening tag or attribute line or alone on the line above, written as an HTML comment, in `.mdx` as `{/* */}`, in `.php` after `//`.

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

The bots apply only to a repository hosted on GitHub: without a remote on `github.com` (https, ssh or `git@github.com:` form) every `repo.bots.*` rule is `not_covered` and reports nothing, except the two that only compare files of the tree, `repo.bots.dependabot-coverage` and `repo.bots.codeql-languages`.

- **Offline** (`quality check` in every mode): `repo.bots.missing-config` reports a missing bot file and a CODEOWNERS without a default owner, `repo.bots.config-drift` a `.coderabbit.yaml` or `.github/dependabot.yml` whose YAML differs from `quality export <coderabbit|dependabot>`. Both go through the differential gate, so a change is blamed only for what it adds. CodeRabbit's file depends on the visibility, so without `--github` it is reported as `not_covered`.
- **Coverage**: `repo.bots.dependabot-coverage` reports a manifest no update of an existing `.github/dependabot.yml` reads. A directory there covers the folders below it, only `pip` reads just the folder it names and the requirements files one folder below, so a `pip` directory that reads nothing is a finding on its line. A file whose directories and `exclude-paths` hold more than 50,000 characters is itself the one finding, and no manifest is judged. `repo.bots.codeql-languages` compares the languages the workflows hand to `github/codeql-action/init`, directly or through the matrix, with the languages of the repository: a missing one is a finding on the step, one no file is written in on its own line; languages CodeQL detects itself are not judged. The manifests of each ecosystem and the files of each language are settings of the two rules.
- **Export**: `quality export <coderabbit|dependabot>` prints the file, `--write` writes it at its path. The Dependabot file holds weekly version updates for every ecosystem with a manifest, minor and patch updates grouped per ecosystem and each major update in a pull request of its own. The export takes the ecosystems and their manifests from the settings of `repo.bots.dependabot-coverage`. A file that rule skips adds none. A `pip` or `npm` project below a folder with a `uv.lock` or `bun.lock` counts as a member of its workspace and gets no entry of its own, even one that holds another lockfile; only a requirements file in a folder below still gets one.
- **Tool configs** ([requirement 015](docs/requirements/rules/015-tool-config-export.md)): `quality export <ruff|prospector|bandit|lizard|codacy>` prints that tool's config from the rule catalogue, `--write` writes it. Every number comes from a metric rule (`clean.complexity`, `clean.function-length`, `clean.parameters`), `tests/` is exempt from Bandit and Prospector, and `.codacy.yml` switches off each Codacy engine whose tool quality runs itself, Lizard excepted; settings Codacy keeps in its UI, such as the Lizard thresholds, print as operator steps. `docstring_style: args-returns` in `.quality/scanning.yml` makes the ruff and prospector exports ignore the Google docstring set. `repo.tool-config-drift` reports an exported file whose content differs from a fresh export; `tools: {codacy: {enabled: false, reason: ...}}` switches an export off.
- **Online**: `quality check --all --github [--repo OWNER/NAME]` (or `--staged`, `--base REF`) reads `GITHUB_TOKEN` or `GH_TOKEN` and the repository from `--repo` or `GITHUB_REPOSITORY`. It reads the visibility, then `repo.bots.missing-evidence` reports a required bot without a check run on the newest pull request's head (Scorecard: on the default branch's head, since its workflow runs on push and schedule, never on pull requests) and `repo.bots.setting-off` each of Dependabot alerts, Dependabot security updates, secret scanning, push protection and private vulnerability reporting that is off. Without a token every online rule is `not_covered`, never a guess. The token needs read access; the two secret scanning states need admin rights and are `not_covered` without them. Dependabot alerts need Administration read access: a 403 leaves them `not_covered`, while GitHub's 404 for a token without access to the repository reads the same as alerts off.

**Auto-merge standard** (decisions 8 to 12 of the requirement; every breach is a `high` finding, and a read GitHub refuses with HTTP 403 or 404 is `not_covered`, never a pass). The operator's login and the label come from `auto_merge` in `rules/bots.yml`. The first two rules judge every workflow step that can merge a pull request: `gh pr merge`, the merge API, `pulls.merge()` in `actions/github-script`, an action whose name says that it merges, the commands a step gives another action to run, such as a retry, and whatever the step runs from the repository, that is shell scripts, programs and local actions.

- `repo.bots.automerge-gate`: such a step runs only when the operator set the label `operator-approved`. The `if:` of its job or step tests the label, `github.event.label.name == 'operator-approved'`, and who set it, `github.event.sender.login` or `github.actor` against the operator's login. The second test may stand in a script instead: an earlier step that compares the two and fails when they differ, or the merging script itself, which compares them and leaves. Quality follows that script the way the shell runs it, through `set -e`, chains, loops, functions, arguments and the scripts it starts, as if someone else had set the label, and the test counts only when no merge is reached then. An expression that can be true for another label or sender, such as `label || sender`, proves nothing, and neither does a comparison behind `set +e`, in front of `|| true` or in a command given to another action, which may ignore its failure. With `--github` the rule also reports an open pull request whose label someone else set, as its issue events tell.
- `repo.bots.merge-pin`: such a step runs only in the `labeled` event, only for a pull request into the default branch (`github.event.pull_request.base.ref == github.event.repository.default_branch` in an `if:`, or `main` or `master` as the only entry under `branches:` of the trigger), and gives `github.event.pull_request.head.sha` of that event as the expected head, with `--match-head-commit` or the API's `sha`, directly, through a variable or a step output, or read from `$GITHUB_EVENT_PATH`. A variable or an output counts only when it can hold nothing else: one that is written in a branch, or by a step that can be skipped or may fail, can also be empty, and one that another program may write over can be anything. A head fetched again, a literal, the head of another event and `--admin` are reported. With `--github` the rule also reports a default branch without required status checks, and a required check that the merging app or user may bypass, unless branch protection or a ruleset that binds it requires the same check of the same app.
- `repo.bots.workflow-owner`: the last rule of the CODEOWNERS file GitHub uses (`.github/`, then the root, then `docs/`) that covers a file under `.github/workflows/` names `@kevinveenbirkenbach`, for every such file, so a later `* @someone-else` is reported. Code-owner review is not required: the operator is the only code owner, and a required code-owner review would block the operator's own pull requests.
- `repo.bots.environment-policy` (only with `--github`): an environment that holds a secret, or that a job with `id-token: write` uses, restricts the branches or tags that may deploy to it. "Protected branches only" never counts, because a protection of every branch then lets every branch deploy; neither does a pattern such as `*`. An environment that a workflow on `push: tags` uses needs a tag policy such as `v*.*.*`. A called workflow takes over the permission and the tag from the job that calls it.

What the auto-merge rules cannot see, or judge more strictly than needed:

- **Tests**: the label and the base count only in an `if:` or the trigger. The conditions of a job named in `needs:` are not read, and a called workflow needs the tests in its own `if:`, because any caller can start it.
- **Comparisons**: one with `=`, `==`, `!=` or `case` is worked out. A `grep` without `-v` and an `awk` program that calls `exit` are trusted to fail when they are given both names and these differ. Any other program proves nothing.
- **Languages**: only shell and JavaScript can prove a pin, so a merge in Python is always reported as not pinned. A script that is too long or too unusual to follow, for example one with aliases, `lastpipe` or `declare -n`, counts as a merge without a pin when it, or a file it starts, names a merge.
- **Not followed**: `make` targets, npm scripts, a script whose name only shows at run time, and code that a step writes at run time.
- **Hidden merges**: a `gh` alias, the text of a `trap`, a variable read as `${!NAME}`, and a program that writes over a step output without naming its file. The rules find mistakes; a workflow that hides something is for the code owner's review to catch.
- **Tags**: only `push: tags` counts as a start by a tag, not `release` and not a `push` without a filter.
- **`gh pr merge --auto`** checks the pinned head once, when it switches auto-merge on, so a later push by someone with write access is merged after the checks unless a required check ties the approval to the commit.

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

## Agent repositories

A repository in which agents work says so with `.quality/agents.yml` ([requirement 033](docs/requirements/repo/033-agent-guide.md)); an empty file is enough. Without it no `repo.agents.*` rule reports a finding, and a change that deletes it is still judged. `repo.agents.guide` runs in every mode. The others ask GitHub, so they run only with `quality check --github` and a token; a read GitHub refuses is `not_covered`, never a pass.

- `repo.agents.guide` (`medium`): every such repository holds one `AGENTS.md`, whose common part, `rules/agents.md`, is the same everywhere. `quality export agents` prints it, `--write` puts it between two marks behind the `# ` title of `AGENTS.md`, or at the top without one, creates the file where there is none and leaves everything outside the marks as it was. The rule reports a missing file, a missing part and a part of another release, so a new text reaches a repository with the quality release it pins. A `CLAUDE.md` or `GEMINI.md` beside it holds nothing but a title and one line that is `AGENTS.md`, the import `@AGENTS.md` or a link to it, with `Read`, `See` or `Follow` before it where you like; anything more is a finding.
- `repo.agents.branch-lock` (`high`, [requirement 035](docs/requirements/repo/035-lock-exceptions.md)): somebody the repository does not name can merge into, push to or delete the default branch or a branch below `release/`, can overwrite or delete another branch, or can set, move or delete a version tag (`v` and a digit). Of the versions nobody has set yet it checks the next major one. A lock counts only when everybody who may pass it stands under `spared`. A deploy key does not count, nor does somebody who may pass the lock of another branch or a tag only in a pull request. Rulesets hold the lock. Branch protection is read for the default branch only, and its list of who may push proves nothing about administrators. Branches below `dependabot/` and `update/` stay free, because bots renew them with a forced push, and so does what matches `free_refs`, but never the default branch or a release branch. `open_locks` names what a repository leaves open on purpose: `merge`, where an app or everybody who may push merges pull requests, and `branch-deletion`, where merged branches go by themselves; no other lock can stay open. GitHub shows branch protection and bypass actors only to a token with administration or write access. Without one the rule proves that a lock is there, not who may pass it, and says so as `not_covered`:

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
- `repo.agents.open-secret` (`high`): a secret of the repository, or one the organization shares with it, lies outside an environment, so a workflow on any branch can read it. Quality asks only for the lists of names. A secret that every branch has to read stands in the file with the reason, and an entry whose secret is gone is reported:

```yaml
open_secrets:
  - name: DOCKERHUB_TOKEN
    reason: Read-only login, so the jobs of a pull request do not run into the pull limit.
```

## Text presence tests

`test.text-presence` flags a test that reduces a source file to the presence of text, which core's `docs/contributing/actions/testing/regression.md` forbids: parse, render or run the file and assert on the result instead. It flags a test function (Python `test*`, a JavaScript or TypeScript `test` or `it` callback, PHP `test*` or `#[Test]`, Rust `#[test]`, Go `Test*(t *testing.T)`, Java `@Test`, Ruby `test_*` or an `it` block, a shunit2 `test*()` shell function) that reads a file, asserts at least once that the read text contains something, in Python, JavaScript, TypeScript, TSX and shell also that one named file lacks it, asserts nothing but containment, and neither parses, renders, writes nor runs anything. A test whose containment checks are all negative stays clean as a policy scan over a walk, a listing or a glob, as does one on runtime output or on a fixture it writes itself; in the other languages it always does. In JavaScript, TypeScript, TSX and shell a test whose every check and call is known is reported for a missing text where each searched text is that of a file the test file names and the repository holds and each path and word is spelled out in the test file; a text that must be there is also reported in the forms the rule knew before, whatever else stands around them. So `.not.toContain`, `doesNotMatch`, `! grep -q` or a `grep` whose success fails the test is reported on a named file, and stays clean on an imported or computed path, a list filled at run time, a file the repository does not hold such as a build result or one below `/etc`, a read behind a helper function, a call no pattern knows, in a file that runs, writes or builds something before its tests, and in one with a line of some 10,000 characters or brackets nested more than 1,000 deep. A subtest, a table of `test.each`, a check of `$?` and a brace list stay unseen. In JavaScript and TypeScript a test for a text that must be there stays clean over a file its build made: a `before`, `beforeEach` or `beforeAll` hook of its group writes or builds, or the test reads `__filename`, a path below a folder named like `outputPath`, or a path that names a file and no tracked file has that name. A path that reaches the test from outside, as a constant of its file does, is not followed, and a test whose file only shares its name with a tracked one is still reported. For Python the check is a builtin that follows the read text through assignments, slices, splits, regex extracts, comprehensions and line filters, through module constants, class attributes and `setUp`/`setUpClass`, and through helpers of the same file or of other modules of the repository it imports; a lint scan that collects the files missing a text and asserts the list empty counts as a positive check, one that collects the files holding a text as a negative one, also where it first narrows the scan to the files holding a scope text. Two kinds of bookkeeping carry no text: an `is None` test of a sentinel set to `None`, on an `if` without `else`, whose body only refills that sentinel and below which the sentinel is read only against `None` or as the value `(end if end is not None else index) + 1` picks; and an integer `+=` or `-=` step of a `while` cursor that nothing after the loop reads, standing in the body of an `if` that ends in `continue`, as a cursor skipping past a line. Any other use of a sentinel or counter keeps its text. What production code returns stays clean unless its name says it reads, and a lexer or address parse counts as running code, as does a test helper named for evaluating a condition or an order, such as `holds` or `*_precedes_*`. A YAML, JSON or TOML parse counts only where the condition that produces a finding uses the structure itself, a key, a type, a count bound or a leaf's equality with a value; a containment, regex, `startswith` or `endswith` on a string leaf of the parsed data is text presence, also where parsed structure merely selects or exempts files. A text read from one file and looked for in another is a cross-reference, and text the test plants into a read file, by `+`, `replace`, `re.sub`, a literal line beside it or a `copy.deepcopy` of parsed data, makes its check a different one, as does a comparison with a module of the code under test. The finding sits on the test's first line, and the rule takes no waiver, see [Waivers](#waivers): delete or rewrite the test.

## Value-pinning tests

`test.presence-assertion` flags each Python assertion that only finds text in a repository file ([requirement 024](docs/requirements/rules/024-presence-assertion.md)): `assertIn`, `assertRegex`, `assertTrue(x in y)`, `assert x in y` and a regex extract compared with a value, on text read from a repository path, also through an attribute set in `setUp`. It reports the assertion's own line, so a mixed test keeps its behaviour lines clean. Not reported: run output, rendered text, a file under a temporary directory, an absence check, a test `test.text-presence` already reports on its def line, and an `assertIn(x, source)` directly followed by a used `source.replace(x, ...)`, the precondition guard of a mutation control. It takes no waiver.

`ux.*` rules flag changed lines of UI files and user-facing text ([requirement 023](docs/requirements/score/023-ux-score.md)), all changed_only with `changed_lines`, so the gate judges only the lines a change adds, while a changed_only rule without it, such as `coding.parse-incomplete`, judges the whole changed file: `ux.raw-value` (a px size above 0 or a colour literal in CSS outside a custom-property definition and an at-rule's own header and declarations; a rule nested in `@media` counts), `ux.icon-only-control` (a button holding only an icon or one symbol, without `aria-label` or `title`), `ux.symbol-word` (a button showing one word an icon serves, such as Close), `ux.button-states` (a `button` or `.btn*` rule without `:hover` and `:focus-visible` rules in the file), `ux.control-height` (a `height` on a control rule other than `var(--control-h)`) and `ux.cli-message` (a Python error message literal of `error`, `exit`, `SystemExit` or a print to `sys.stderr` that names no next step).

`test.value-pinning` flags a Python or Rust test that restates configuration instead of proving logic ([requirement 019](docs/requirements/rules/019-value-pinning-tests.md)): one assertion (`assert ... ==`, `assertEqual` and its kin) holds data read from a repository path against a literal, a constant of the module or class, or a collection of them, such as `sorted(declared_caps()) == ["web-app-wordpress"]`. Data counts as read from the repository when the test or a helper reads, lists, loads, parses or renders a repository path (one climbing above the test's own folder from `__file__`, or a string literal), or hands such a path to code under test that reads it. Allowed stay: a temporary directory, a fixture beside the test, a file the test wrote itself, a path code under test returned, a program run by its path or on a temporary repository, a number that its `main()` returns, which is its exit status, data a test hands to code under test as input, the whole result of a template rendered with a value the test wrote, repository data that only filters, a comparison of two computed values such as two lengths, an empty or boolean literal that states an invariant, a literal asserted for every entry inside a loop over the read data, and code under test called with literal inputs. It reuses the taint analysis of `test.text-presence` and reports on the test's def line and takes no waiver, see [Waivers](#waivers). For Rust it flags a `#[test]` where one side of an `assert_eq!` is a literal, or a constant or local name holding one, and the other comes from `include_str!`, `include_bytes!` or an `fs` read of a repository path, also through up to three `let` bindings or a constant of the file. Allowed are the same cases as above, a file beside the source or in a `tests` or `fixtures` folder among them. A read behind a helper function is not followed.

## UX value

`quality check --staged` and `--base` print `ux` beside `architecture`, in the text and in `--json` ([requirement 023](docs/requirements/score/023-ux-score.md)): 100 less the `ux` weight of each finding, as `rules/ux.yml` sets it. A change nobody sees has `null` in JSON and `–` in the text. A change is seen when it touches a template, a style sheet or a page script, or when a program, hook or skill says something else than before: help, errors, prompts, the front matter of a skill. Tests are left out. Python is parsed; the other languages are read by a pattern per call, so a message built somewhere else is missed.

- **Per commit**: `kvb-quality-review` runs the lens `ux` on such a change. What no rule can see is judged by the agent that runs the review, after [ux.md](skills/kvb-quality-review/ux.md); quality itself calls no model. No `ux.*` rule reads Sass, Less, JSX, TSX or a template language such as Pug, so there the value rests on that agent alone. Its answer goes back through `--ux-judgement <file>`, is refused as a whole when it names an unknown key, a file outside the change or a line that does not exist, and marks the value with `~`. The accepted-findings ledger never hides a judged finding.
- **Before a release**: `make rendered` takes pictures of each page of the web app at the last release and now, runs axe-core and measures the layout (one height per toolbar, no overlaps). `report.json` and the pictures and reports of each page land in `build/rendered/result`; look at the pictures and pass `ux` to `score.py --ux`. A page that could not be judged leaves no value and exits 2. Every fault of a page counts, also one the last release had; `new` in the report tells them apart. Three things need your own eye: a `not loaded` line and what axe-core could not decide (`incomplete` in its report) lower no value, and a bar fixed over the page counts as an overlap with every line below it. For other pages call `service/rendered/check.py --before <dir> --after <dir> --out <dir>` in `nix develop .#rendered`.

The browser and axe-core live in that development shell only, pinned by hash in `flake.lock`, and in no package or image: axe-core is MPL-2.0, Playwright Apache-2.0, Chromium BSD-3-Clause. The pages are data: they are judged without a network, by scripts they cannot reach, and in the browser's sandbox unless root runs it.

## Fixture copies

`test.fixture-copy` flags test data that holds a verbatim copy of a static repository file ([requirement 020](docs/requirements/rules/020-fixture-copy.md)): a file below a `tests`, `test` or `__tests__` folder whose kind is not code, whole or as one string value of its JSON or YAML, that equals a file outside those folders once both are trimmed of whitespace at both ends, CRLF line ends read as LF and a byte order mark dropped, where that file has at least three lines and no template suffix of `rules/kinds.yml` such as `.j2`. A rendered template, a value holding the file plus more text and a copy of another file below the test folders stay clean. The finding sits on the value's line, a whole file on line 1, and a note names the copied file; `--staged` and `--base` report a pair only when its test-data or its static file changed. The rule takes no waiver, see [Waivers](#waivers).

## Declared test inputs

A repository whose root `pyproject.toml` holds a `[tool.passledger]` table on the checked side, the index under `--all` and `--staged` and `HEAD` under `--base` like every file quality reads, gets `test.declares-inputs` (high): quality runs `passledger -C <root> lint` in the repository root and reports each line it prints, `<path>: <message>` on the whole file or `<path>:<line>: <message>` on that line, so quality never reads `covers:` or passledger's configuration itself. Without the table the rule is silent, also when only the work tree holds it. passledger is not bundled (`unbundled: true` in `rules/tools.yml`): it comes from the `PATH` of quality's own environment, never from the checked repository, and without it the run notes `not_covered: test.declares-inputs: passledger not on PATH` and `quality doctor` names no gap. passledger lints the work tree, so the rule runs on the checked side only and every finding counts in every mode, untracked files included. passledger's wording stays in the runner like every tool's (requirement 001 decision 23); run `passledger lint` for it. Exit 2 stops the check naming the rule and `[tool.passledger]`; any other exit, a timeout, output beside exit 0, exit 1 without output, anything on stderr beside exit 0 or 1 or a line outside that form is a tool failure. A finding with a line takes `nocheck: test.declares-inputs -- <reason>` on that line; a finding in a file whose work-tree copy differs from the checked side's loses its line and lands on the whole file, since its waivers come from the checked side; a `.nocheck` line waives a folder.

## Version SPOT

`rules/spot.yml` keeps one source of truth per pinned version ([requirement 016](docs/requirements/rules/016-version-spot-drift.md)). Its pair catalogue, under `pairs` of `version.spot-drift`, names a source pin (an `npm` package in `package-lock.json` or `npm-shrinkwrap.json`, or a `pip` package pinned with `==` in a requirements file) and the copy of its version, such as `mcr.microsoft.com/playwright:v<version>` for `@playwright/test`; a pair without `name`, `source`, `ecosystem`, `package` or `copy`, or a copy without exactly one `<version>`, stops the check with exit 2. Where the snapshot pins a pair's source, `version.spot-drift` (medium) reports each copy in a build file (Makefile, Dockerfile, `*.env*` and `env.example`, compose, workflow, shell) whose version no source pin names, and `version.spot-literal` (medium) each copy spelled as a literal at all, since only a copy the build computes from the source, as a script that reads the lockfile does, follows a Dependabot bump. A change to a source file checks the copies of every build file, so a lockfile bump reports the copies it leaves behind; any other change checks the copies of the build files it touches. `version.duplicate-literal` (low) reports a version literal (`major.minor.patch`) of one name, such as `NODE_VERSION := 20.11.1` and `NODE_VERSION: 20.11.1`, that two or more build files spell, on the lines of the files the change touches; a workflow `uses:` line counts for none, since Dependabot bumps an action in every workflow at once, and changelogs, documentation, lockfiles and translations are no build files and stay out. `clean.duplicate-port` (medium) keeps one source of truth per port: a port number named in a port context (an `EXPOSE` list, `-p` or `--publish A:B`, a compose `ports:` block item `A:B`, a key or flag such as `PORT`, `HTTP_PORT`, `server.port`, `listenPort` or `--port`, a `published`, `target` or `listen` key, each followed by `:`, `=`, a Make assignment, a comma or a space, the port of a URL other than `docker://`, credentials included, of localhost or of an IP address) on two or more lines of the config or build files, in one file or in several (those of `version.duplicate-literal` plus `*.conf`, `*.ini`, `*.toml`, `*.cfg` and an Ansible role's `defaults/*.yml`, `vars/*.yml`, `meta/*.yml` but `meta/main.yml`, and `templates/*.j2`), is a finding; the files of one role (`roles/<name>/`) are compared only with each other, so independent apps of one repository that pick the same port never match, unless the repository holds exactly one role, whose files then count with those outside it. It is a finding on each line outside a port source that names the port's other lines and files, since a port source, or inside one Dockerfile an `ARG` or `ENV`, is the port's one definition and every other place references it; a `#` comment, whole or trailing, and a `;` comment line name no port. The port sources are the env files (`*.env*`, `env.example`) and the files a repository names as gitignore-style globs under `sources` in `.quality/ports.yml`, such as `meta/services.yml` of a role repository whose Ansible lookups and Makefile read every port from there; in such a declared source a key that assigns a number as its whole value, such as `http: 8080`, also names that port. An env file stays a port source even where a `!` glob of `sources` excludes it. A finding names the port sources that define its port; a `.quality/ports.yml` with another key, a repeated key, or `sources` other than a non-empty list of globs, or more globs than the `count` of `declared_globs` allows, stops the check with exit 2, also in a run without any config or build file, since the file itself selects the rule. `--all` scans the index, which equals HEAD when nothing is staged, never unstaged edits, and `--base HEAD` reports changed lines only, so run the rule after `git add` to see a fix. `clean.duplicate-id` (medium) keeps one source of truth per user or group id inside a Dockerfile (`Dockerfile`, `Containerfile`, `Dockerfile.*`, `*.Dockerfile`): a numeric id in an owner context (`-u`, `--uid`, `-g` or `--gid` of `groupadd`, `addgroup`, `useradd`, `adduser`, `groupmod` or `usermod`, `-o`, `--owner`, `-g` or `--group` of `install`, the owner argument of `chown` or `chgrp`, in shell or exec form, `--chown=` of `COPY` and `ADD`, and `USER`, each as `N`, `N:N`, `N:` or `:N`, quoted or not, a short flag's value attached or not) that the same file spells twice or more is a finding on each line spelling it, which names the other lines, since an `ARG` or `ENV` defines the id once and every other place references it as `${NAME}`; a reference, a name, a `#` comment line, a command quoted inside another one's argument, the body of a `COPY` or `ADD` heredoc and the reserved ids 0 (root) and 65534 (nobody) count for none.

## Hosted scan

The role `web-app-cst-quality-check` serves the scan as a web page ([requirement 002](docs/requirements/scan/002-hosted-quality-scan.md)).

| Command | What it does |
| --- | --- |
| `make up` | Builds the images and serves the page at <http://localhost:18098/>, or on the port of `make up QUALITY_DEV_PORT=<port>`; `make down` removes the stack and its volumes. Needs a vulnerability bundle in the folder `bundle` of the make argument `QUALITY_DEV_DB` (default `~/.cache/quality-check/dev-db`), created once with `quality db update --db <QUALITY_DEV_DB>/bundle`. An exported `INFINITO_CACHE_PACKAGE_URL` makes the Nix builds use that package cache's `raw-nixos-cache` repository. |
| `make test-service` | Unit tests of the web app and the launcher, in a virtual environment under `.venv/service`. |
| `make test-egress INFINITO_CORE_DIR=<core> EGRESS_RUNTIMES="<runtimes>"` | Egress tests against the stack of `make up`; the step flags run through that core checkout's container wrapper, and every launcher and test-proxy test runs once under each runtime of `EGRESS_RUNTIMES`, such as `"runc sysbox-runc"`, which `docker info` must offer. |
| `make verify-test INFINITO_CORE_DIR=<core>` | Pulls the role into a core checkout with custom-role support and runs core's full test suite, lints included. |
| `make verify-compose INFINITO_CORE_DIR=<core>` | Runs `verify-test` first, then deploys the role with Keycloak through that checkout and runs its Playwright spec. |
| `make verify-playwright INFINITO_CORE_DIR=<core>` | Pulls the role into that checkout again and reruns its Playwright spec against the stack `verify-compose` left running; the scans the deploy skips while the launcher timer is stopped run here. |
| `make test-live INFINITO_CORE_DIR=<core> QUALITY_LIVE_MEMBER=<user> QUALITY_LIVE_MEMBER_PASSWORD_FILE=<file>` | Live tests against the stack `verify-compose` deployed in that checkout: socket, fetch network, state mount, upload limits, rate limits, realm sign-in. |

A new text of the page is one `key: "text"` line in `locale/quality.yml`, the text JSON-escaped, and a template asks for it with `t("key")`; a text that is only a name, an abbreviation, a version or a URL also needs the line `# nocheck: untranslatable` above it, else core leaves it out and the page offers English only ([requirement 039](docs/requirements/repo/039-locale-source.md)). In a checkout of infinito-nexus/core, `make i18n-extract root=<checkout> domain=quality` adds it to every catalog `locale/<lang>/LC_MESSAGES/quality.po`, and `make i18n-translate root=<checkout> domain=quality gateway=<url>` fills in the translations. The page offers a language as soon as its catalog translates every text.

Each base image in `service/*/Dockerfile` is named by tag and digest, and each package in `service/web/requirements.txt` and `tests/service/requirements.txt` by version and hashes ([requirement 037](docs/requirements/repo/037-image-digests.md)); Dependabot updates tag, digest and hashes together, in separate pull requests for the Dockerfiles, `service/compose.yml` and the packages. To update an image by hand, replace the tag and the digest, since Docker pulls by the digest and never notices a tag that does not fit it: `docker buildx imagetools inspect <image>:<tag>` prints the new digest on its `Digest:` line, and `docker:<version>-cli` changes in both `service/dev/Dockerfile` and `service/compose.yml`. To update a package by hand, change its version, leave the old hashes and run `nix run --inputs-from . nixpkgs#uv -- pip compile --python-version 3.15 --no-deps --upgrade --generate-hashes --no-annotate --no-header <file> -o <file>`, where `--upgrade` replaces the old hashes and moves no pinned version. Then `make up` checks an image and `make test-service` a package, which stops when the new version needs a package the files do not name yet; the first such change after a release also raises the [image version](ansible/roles/web-app-cst-quality-check/README.md#image-versions).

## Tests

Run them in the flake's dev shell, `nix develop`, which brings the bundled tools and the Python the tests need.

| Command | What it does |
| --- | --- |
| `make test-unit` | Tests of the program, the skills and the workflows on fixtures. |
| `make test-integration` | Runs `quality` with the real tools on temporary repositories and fetches the vulnerability databases once; `TEST_WORKERS=<n>` sets its parallel workers. |
| `make test-service`, `make test-egress`, `make test-live` | The web app, see [Hosted scan](#hosted-scan). |
| `make test-distribution`, `make test-e2e` | What the flake builds, see [Distribution](#distribution). |
| `make test-rendered` | The comparison of rendered pages on a sample page, see [Distribution](#distribution). |

A test that needs something of the machine says so, and the need is checked by its use ([requirement 038](docs/requirements/repo/038-test-needs.md)): nix has to write into its store, gpg and ssh-keygen have to make a key, docker has to reach its daemon, a tool has to print its version, a host has to answer. Where it does not work, the test is skipped and names it, such as `needs nix: nix exits 1: error: cannot connect to socket at '/nix/var/nix/daemon-socket/socket'`, so a red test is a real failure. git, bash and coreutils are taken for granted.

- `TEST_NEEDS=fail`, which `tests.yml` and `update.yml` pass to every suite, turns each such skip into a failure (`--missing-need fail` of pytest), so CI is red when a tool gets lost. What CI goes without on purpose stays skipped and gives the reason that `OUTSIDE_CI` of `tests/unit/needs.py` holds. `make test-bench`, `test-distribution`, `test-e2e`, `test-egress`, `test-live` and `test-rendered` run with it unless told otherwise, so a missing nix, docker or browser fails there; a live stack that is down or full and a busy host are skipped.
- In a new test, `@pytest.mark.needs("nix")` names what is known beforehand, and `demand("nix")` of `tests/unit/needs.py` what a fixture finds out. A tool that `quality` misses during a run is named without a mark. `make test-unit` reports pytest's and unittest's own ways to skip.

## Distribution

| Command | What it does |
| --- | --- |
| `make test-distribution` | Builds `packages.default` and `packages.image`, then checks pins, notices, `quality doctor` and the image. |
| `make test-e2e QUALITY_E2E_SKILLS=<repo> QUALITY_E2E_PACKAGE_MANAGER=<repo> QUALITY_E2E_RUNTIME=<runtime>` | Builds both outputs and checks that the host binary and the image, run under that Docker runtime (core's `SANDBOX_RUNTIME`, such as `runsc`), print the same `quality doctor` output and report the same findings on both repositories; needs Docker and the test bundle `make test-integration` fetches. |
| `make rendered RENDERED_BASE=<ref>` | Pictures, axe-core report and layout of the web app's pages at that ref, the nearest release tag such as `v1.2.3` by default, and in this checkout ([UX value](#ux-value)); prints the ref and its commit, and fails when a page has a fault. |
| `make test-rendered` | Runs that check on a sample page with an uneven toolbar and an unlabelled button, and on the corrected page. |

## Benchmarks

The speed criteria of [requirement 001](docs/requirements/scan/001-language-agnostic-quality-check.md) and its recall bound on core run apart from `test-unit` and `test-integration`. The core checkout is only read.

| Command | What it does |
| --- | --- |
| `make test-bench QUALITY_CORE_DIR=<core> QUALITY_DB_DIR=<db>` | Times `quality --version` of the built `packages.default` against 0.15 s as the median of 9 runs and its `quality check --all` on core, deep tier included, against 600 s on 20 CPUs, both timings skipped with the measured load as the reason when 50 % or more of the CPUs are busy in the 5 s before or after them, and checks that `clean.default-value` finds every shell, Python and JavaScript default of `tests/bench/default-value-hits.json`, the hits of `defaults.py` of the kvb-code-clean skill that are default values, on the core commit named there, which `QUALITY_CORE_DIR` must hold. Needs `nix build .#default` of this tree and a fresh bundle of `quality db update`. |

## Author
Kevin Veen-Birkenbach <kevin@veen.world>
