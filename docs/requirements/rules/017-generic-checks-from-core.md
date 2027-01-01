# 017 - Generic Checks from Core

## User Story

As the maintainer of core, gui and the other repositories, I want every check in core's test suite that does not read core's own role schema to run as a quality rule, still triggered from core, so that every repository gets the same checks from one place and core keeps only what is about core.

## Decisions (operator-confirmed 2026-11-29; do not re-litigate)

1. **Analysis decides the cut** (operator denial of the first draft: "alles durch analysten analysieren lassen"): three analysts classified every policy test file of core main under `tests/lint` (465 files with `tests/external`), `tests/integration`, `tests/unit` and `tests/regression`. Result: 65 move offline, 3 move online, 30 are already covered by quality rules, the rest stay in core. A check is generic when its subject exists in any repository (a Dockerfile, a workflow, a compose file, a Makefile, a Python module); it stays in core when it reads `roles/*/meta`, `group_vars`, `default.env` or core's own `utils` and updater code.
2. **Pin checks: the analysts' cut** (pick "Analysts' cut"): `test_pip_no_version_pins`, `test_dependabot_coverage`, `test_image_pin_policy`, `test_image_reachable`, `test_version_pins_are_watched` and `test_docker_version_marker_placement` move. `test_image_versions`, `test_repository_versions`, `test_pip_pins`, `test_version_sources`, `test_image_architectures`, `test_arm64_images`, `test_sha_pins_follow_tags` and `test_opentofu_pins` stay in core: each exists because its pin sits where Dependabot cannot see it in core's role schema, and other repositories get that coverage from Dependabot (requirement 014). Rejected: Stage 2.0's list of 15 as is, since quality would then carry core's schema; only the two clear-cut ones, since the pin-source file below makes the other four generic.
3. **Pin source** (pick "Declarative .quality/pins.yml"): quality finds pins by itself in `FROM`, compose `image:`, workflow `container:` and `uses:`. A repository whose pins live elsewhere declares in `.quality/pins.yml` the file globs, the YAML keys that hold an image or version, and its waiver marker; core points it at `roles/*/meta/services.yml`. Rejected: a Python plugin in core, since core code would run inside quality.
4. **One requirement for all** (pick "All in 017, retitled"): the pin checks and the other generic checks share this document and one catalogue. Rejected: a separate 018, since that means two parity rounds over the same core suite; pins and security only, since the order was "alles".
5. **Sub-wave order** (pick "Pins, SPOT, security first"): 1a pins, SPOT and security (operator order 617f2ca6); 1b workflows, compose and Dockerfile; 1c Python, shell, env, Makefile, CSS, Jinja and JavaScript; 1d docs, naming and conventions; wave 2 the online checks. Rejected: cheapest first (pins come late), one wave (biggest diff).
6. **Conventions on by default, off per repository** (operator answer "2 aber deaktivierbar in repo"): the `convention.*` rules (house style such as sorted Makefile targets) run everywhere; a repository turns all of them or single rule ids off in `.quality/conventions.yml`.
7. **Already covered: delete after parity** (pick "Delete after parity"): quality first closes each listed difference, core's waiver slugs are rewritten to the quality rule id (requirement 009), a parity test shows the same findings on core main, and only then the core test goes, in the same change.
8. **Dockerfile kind widened** (pick "Widen kind, mask Jinja"): the `dockerfile` kind also matches `Dockerfile.*`, `Containerfile.*` and their `.j2` templates; quality's own enforcers mask Jinja before they parse, hadolint still sees plain files only. Rejected: core keeps the template checks, since that splits the SPOT.
9. **Core keeps triggering** (operator order 617f2ca6): core's gate calls `quality check --all --rule <id>...` for the moved rules; gui and the other repositories get them through the reusable workflow. At no point is a check missing from core's gate: a core test goes only in the change that wires its rule in.
10. **Online rules**: wave 2 adds `quality check --online`; without it, or without network or token, an online rule reports `not_covered`, never clean.
11. **Co-owners**: Quality builds the rules and the parity tests, Stage 2.0 wires them into core and deletes the old tests, Store reacts in gui.
12. **A YAML file is read or reported** (proposed by an agent on 2026-12-24, not confirmed yet): a builtin reads what `coding.syntax-error` accepts. Where it asked PyYAML's own reader alone, it now asks libyaml for text that one refuses, such as a tab behind a value, which Docker Compose reads and actionlint passes. So a file a builtin reads nothing from is a finding of `coding.syntax-error`, never silence, and `.qualityignore.yml` is read the same way by the waivers and by `clean.refused-waiver`. A file that nests too deep is refused by both. Rejected: libyaml alone, which refuses other text than PyYAML; a finding for each file one of the two refuses, since other programs run those files.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 017"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🧱 A · Foundations"]
        A1["🐳 dockerfile kind widened, Jinja masked"] --> A2["📌 .quality/pins.yml and discovery"]
        A2 --> A3["🎛️ .quality/conventions.yml switch"]
        A3 --> A4{"🧪 Unit tests green?"}
        A4 -- "🔴 no: fix" --> A1
    end
    A4 -- "🟢 yes" --> W1
    subgraph W["📄 W · Sub-waves 1a to 1d, one loop each"]
        W1["🧩 Rules of the sub-wave"] --> W2{"🔍 Parity with core's tests on core main?"}
        W2 -- "🔴 no: fix" --> W1
        W2 -- "🟢 yes" --> W3["🔗 Stage 2.0 wires the rules, deletes the tests"]
        W3 --> W4{"🧪 Core gate green?"}
        W4 -- "🔴 no: fix" --> W1
        W4 -- "🟢 yes" --> WF{"💬 Operator feedback?"}
        WF -- "✏️ changes" --> W1
        WF -- "➡️ next sub-wave" --> W1
    end
    WF -- "👍 1d done" --> O1
    subgraph O["🌐 O · Wave 2 online"]
        O1["🧩 --online rules"] --> O2{"🧪 Parity on recorded responses?"}
        O2 -- "🔴 no: fix" --> O1
        O2 -- "🟢 yes" --> O3{"🧪 Core update suite green, old tests gone?"}
        O3 -- "🔴 no: fix" --> O1
    end
    O3 -- "🟢 yes" --> D1["🏁 Review, commit with operator OK, release, hand-over to Stage 2.0 and Store"]
```

## Acceptance Criteria

Every moved row is proved by one parity test that runs the old core test and the new rule on a read-only core main checkout and lists the same files and lines; the core test is gone from core main afterwards. Paths are relative to core's `tests/`.

### Foundations

- [x] `quality check --all` reports a hadolint-free finding of a quality Dockerfile rule in `Dockerfile.j2`, `Dockerfile.ci` and `Containerfile.base` fixtures, and hadolint is never called on a `.j2` file.
- [x] A repository with `.quality/pins.yml` naming `roles/*/meta/services.yml` and the key `image`/`version` gets `version.*` findings there; without the file only built-in discovery runs.
- [x] `.quality/conventions.yml` with `enabled: false` silences every `convention.*` rule, and with `disabled: [<id>]` only that rule.
- [x] `test_a_tab_behind_a_value_changes_no_finding`: a workflow, a CodeQL workflow, a compose file and a task list give the same findings with a tab behind a value as without it.
- [x] `test_text_only_the_fast_reader_takes_is_read_like_any_other` and `test_text_only_one_reader_takes_is_read_by_that_one`: text one of the two YAML readers refuses is read by the other.
- [x] `test_an_entry_that_waives_nothing_is_reported_whatever_reads_the_file`: a tab behind a value of `.qualityignore.yml` hides no refused entry.
- [x] `test_an_image_jinja_ends_is_no_pin`: in a template with a byte order mark a tab turns no image Jinja builds into a pin.

### Sub-wave 1a: pins, SPOT, security

- [x] `lint/docker/dockerfile/test_pip_no_version_pins.py` → `version.dockerfile-pip-pin`, scope widened beyond `roles/`.
- [ ] `external/update/docker/test_image_pin_policy.py` (pin class, offline) → `version.image-pin-class`. Open: core main (`3d5c729d`) still holds the old test, which asks the registries and was not run beside the rule; the rule reports nothing there.
- [x] `lint/repository/test_version_pins_are_watched.py` → `version.unwatched-pin`.
- [x] `lint/repository/test_docker_version_marker_placement.py` → `version.waiver-placement`.
- [x] `integration/meta/workflows/test_dependabot_coverage.py` → `repo.bots.dependabot-coverage`.
- [ ] `integration/meta/workflows/test_security_coverage.py` → `repo.bots.codeql-languages`; workflow file and matrix path are settings. Open: core main (`3d5c729d`) still holds the old test. Side by side on 2026-12-28 both find nothing there, and both name `python` once it is taken out of the matrix.
- [x] `lint/docker/dockerfile/apt/test_update_purge_lists.py` → `security.apt-stale-lists`.
- [x] `lint/repository/network/test_no_deprecated_http_security_headers.py` → `security.deprecated-http-header`.

### Sub-wave 1b: workflows, compose, Dockerfile

- [ ] `lint/repository/test_workflow_references.py` and the class `TestCancelHelperReferences` of `integration/meta/workflows/test_cancel_superseded_workflow.py` → `coding.workflow-missing-file` (every repository-local path a `run:` or `uses: ./` names exists). Open: core main (`3d5c729d`) still holds the old tests. Side by side on 2026-12-28 both find nothing there; of an action and a script that do not exist the rule names both, the old tests neither, while only the old test reads a workflow named in a Python file.
- [x] `lint/repository/test_workflow_cancellable_jobs_no_always.py` → `coding.workflow-cancel-always`.
- [x] `integration/meta/workflows/test_ci_inputs_documented.py` → `coding.workflow-input-undocumented`; the docs pages are a setting.
- [x] `lint/repository/test_compose_bind_sources_exist.py` → `coding.compose-bind-missing`.
- [x] `lint/repository/test_compose_build_needs_no_host_network.py` → `coding.compose-build-host-network`.
- [x] `lint/repository/test_compose_override_services_defined.py` → `coding.compose-override-undefined`.
- [x] `lint/ansible/jinja/test_compose_template_no_bare_dollar.py` → `coding.compose-bare-dollar`.
- [x] `lint/docker/dockerfile/apt/test_retries.py` → `coding.apt-no-retries`.
- [x] `lint/docker/dockerfile/test_arg_scope.py` → `coding.dockerfile-arg-scope`.

### Sub-wave 1c: Python, shell, env, Makefile, CSS, Jinja, JavaScript

- [x] `lint/repository/python/test_all_declares_no_import.py` → `coding.all-imported-name`.
- [x] `lint/repository/python/test_import_and_import_from.py` → `coding.import-both-forms`.
- [x] `lint/repository/python/test_mixed_tuple_returns.py` → `coding.mixed-tuple-return`.
- [x] `lint/repository/python/test_unused_global_variables.py` → `coding.unused-global`.
- [x] `lint/repository/python/test_unused_imports_hidden_from_ruff.py` → `coding.unused-import` (redundant-alias enforcer added).
- [x] `lint/repository/python/test_unused_local_variables.py` → `coding.unused-local`.
- [x] `lint/filesystem/python/test_python_shebangs.py` → `coding.python-shebang`.
- [x] `lint/filesystem/python/test_no_self_path_reference.py` → `clean.self-path-reference`.
- [x] `lint/repository/naming/test_all_test_files_have_tests.py` → `test.empty-test-file`.
- [x] `lint/filesystem/shell/test_executable.py` → `coding.shell-not-executable`.
- [x] `lint/filesystem/shell/test_no_inline_multiline_php_in_sh.py` → `clean.embedded-code` (built by requirement 018, whose decision 2 lets a body of one line pass): `test_every_interpreter_flags_a_body_from_two_lines`, `test_fed_and_wrapped_interpreters_are_found`.
- [x] `lint/repository/test_shell_download_retry.py` → `coding.download-no-retry`.
- [x] `lint/ansible/shell/test_no_sh_lc_pipefail.py` and `lint/ansible/shell/test_no_sh_pipefail_in_ansible_tasks.py` → one rule `coding.sh-pipefail`.
- [x] `lint/ansible/tasks/test_dnf_commands_assume_yes.py` → `coding.dnf-no-assume-yes`.
- [x] `lint/filesystem/env/test_env_file_schema.py` and `lint/ansible/jinja/test_env_file_template_dotenv_syntax.py` → `coding.env-file-syntax`.
- [x] `lint/ansible/jinja/test_env_j2_no_value_whitespace.py` → `coding.env-value-whitespace`.
- [x] `lint/filesystem/env/test_env_value_space_quoted.py` → `coding.env-unquoted-words`.
- [x] `lint/filesystem/env/test_alphabetical_sort.py` → `convention.env-key-order`.
- [x] `lint/filesystem/env/test_single_line_comments.py` → `convention.env-comment-lines`.
- [x] `lint/filesystem/makefile/test_phony_declarations.py` → `coding.make-phony`.
- [x] `lint/filesystem/makefile/test_referenced_targets_exist.py` → `coding.make-missing-target`.
- [x] `lint/filesystem/makefile/test_alphabetical_targets.py` → `convention.make-target-order`.
- [x] `lint/filesystem/makefile/test_single_line_comments.py` → `convention.make-comment-schema`; `test_target_re.py` moves with the shared Makefile parser as its unit test.
- [x] `lint/repository/test_css_split_var_fallbacks.py` → `coding.css-split-var-fallback`.
- [x] `lint/repository/test_css_vendor_pseudo_lists.py` → `coding.css-vendor-pseudo-list`.
- [x] `integration/ansible/jinja/test_syntax.py` → `coding.syntax-error` (new `jinja` enforcer).
- [x] `lint/ansible/jinja/test_no_leaked_jinja_expression.py` → `coding.jinja-leaked-expression`.
- [x] `lint/ansible/roles/test_template_has_jinja_logic.py` → `clean.static-template` (low).
- [x] `lint/filesystem/playwright/test_unguarded_env_default.py` → `coding.env-empty-fallback`.
- [x] `lint/repository/test_playwright_ignored_timeout.py` → `coding.playwright-ignored-timeout`.

### Sub-wave 1d: docs, naming, conventions

- [x] `lint/repository/documentation/test_markdown_links.py` → `clean.markdown-broken-link`.
- [x] No core test: `clean.markdown-broken-link` also reports a `#heading` no heading, `<a id>` or `<a name>` of the named Markdown file carries, in the same file and in other files; line anchors, other file kinds and headings a template fills in stay unchecked.
- [x] `lint/repository/documentation/test_markdown_code_span_links.py` → `clean.markdown-unlinked-path`.
- [x] `lint/repository/documentation/test_credits_attribution.py` → `legal.credit-link-mismatch`; a tie between two addresses is not reported, since nobody knows the right one.
- [x] `lint/repository/documentation/test_package_changelog_completeness.py` → `convention.package-changelog`; a release older than the first packaged one is not missing.
- [x] `lint/repository/documentation/test_requirements_completeness.py` → `convention.requirement-state`; core deleted its test in 88960418c3, since it only printed the open criteria and never failed. The rule reports a requirement whose state cannot be read: no box at all, or one Markdown does not know.
- [x] `lint/filesystem/test_docs_holds_only_documents.py` → `convention.docs-only-documents`.
- [x] `lint/filesystem/test_filename_conventions.py` → `convention.upper-case-readme`.
- [x] `lint/repository/naming/test_branch_name.py` → `convention.branch-name`; prefixes are a setting, and only a check of every file, as `--all` is, judges the name, since a change does not name its branch.
- [x] `lint/repository/naming/test_test_file.py` → `convention.test-file-prefix`.
- [x] `lint/repository/naming/test_test_files_location.py` → `convention.test-file-location`.
- [x] `lint/repository/settings/test_claude_sorted.py` → `convention.claude-settings-order`.
- [x] `lint/repository/test_name_emoji_and_length.py` (workflow half; the Ansible half stays in core) → `convention.workflow-step-name`.
- [x] `lint/repository/test_workflow_dispatch_name_length.py` → `convention.workflow-dispatch-name`.
- [x] `lint/repository/test_workflow_trigger_prefix.py` → `convention.workflow-file-prefix`.

### Already covered (delete after parity)

- [ ] Each of these core tests is deleted after its parity test passes and its waiver slugs carry the quality rule id; before those of `clean.default-value`, core names its strict places in `.quality/defaults.yml`: `lint/filesystem/env/test_no_env_defaults_in_javascript.py`, `lint/filesystem/python/test_no_infinito_get_defaults.py`, `lint/filesystem/shell/test_no_infinito_defaults.py`, `lint/filesystem/shell/test_no_path_defaults.py`, `lint/repository/python/test_environ_get_has_no_default.py`, `lint/docker/dockerfile/test_arg_without_default.py`, `integration/infrastructure/compose/test_no_default_substitutions.py` (all `clean.default-value`); `lint/filesystem/python/test_import_contracts.py` (`architecture.layer`); `lint/filesystem/python/test_noqa_only_ruff_codes.py`, `lint/filesystem/python/test_security_noqa_justified.py` (`clean.tool-pragma`); `lint/filesystem/shell/test_no_or_true.py` (`coding.shell-or-true`); `lint/filesystem/test_init_files.py` (`coding.implicit-namespace`); `lint/filesystem/test_yaml_syntax.py` (`coding.syntax-error`); `lint/repository/documentation/test_todo_transparency.py` (`clean.todo-without-link`); `lint/repository/python/test_empty_except.py` (`coding.empty-except`); `lint/repository/python/test_import_cycles.py` (`architecture.cycle`); `lint/repository/python/test_timeout_argv_runs_in_foreground.py` (`coding.timeout-foreground`); `lint/repository/structure/test_folder_item_limit.py` (`clean.folder-items`); `lint/repository/structure/test_inline_script_block_size.py` (`clean.inline-script`); `lint/repository/structure/test_prefix_grouped_files.py` (`clean.prefix-groups`); `lint/repository/structure/test_python_file_size.py` (`clean.file-lines`); `lint/repository/test_comments_valid.py` (`clean.comment`); `lint/repository/test_no_debian_codename_tags.py` (`coding.distro-codename-tag`); `lint/repository/test_no_external_cdn.py` (`legal.external-request`); `lint/repository/test_no_sudo_preserve_whole_env.py` (`security.sudo-preserve-env`); `lint/repository/test_reusable_workflow_inputs.py` (`coding.workflow-lint`); `lint/repository/test_workflow_fork_checkout_gated.py` (`security.workflow-fork-checkout`); `lint/repository/test_workflow_runner_pinned.py` (`coding.workflow-runner-latest`); `lint/repository/test_workflow_timeout_headroom.py` (`coding.workflow-timeout`); `lint/docker/dockerfile/test_no_syntax_directive.py` (`coding.dockerfile-syntax-directive`). Open: core main (`3d5c729d`) still holds 29 of the 30, only `test_todo_transparency.py` is gone. The lint job of core runs quality with the single rule `test.text-presence` (`make lint-quality`), so a deleted test would leave its own rule unchecked on a pull request until that call names it. Its image is v0.3.0, which stops on a rule it does not know, such as `coding.shell-or-true` and `coding.empty-except` of 1.1.0, so the image has to be raised first.
- [x] The known differences are closed before their deletion: `clean.default-value` in core's run flags `""`, `false` and `null` defaults too (a strict setting, `strict` in `.quality/defaults.yml`: `test_an_empty_default_counts_only_where_the_repository_says_so`); `coding.distro-codename-tag` covers older and newer codenames and `*version:`/`*tag:` values, and `clean.todo-without-link` accepts the open.project link (cases of `tests/integration/rules/patterns/test_patterns.py`); `coding.empty-except` covers typed excepts that only pass (`test_typed_passes`); `security.workflow-fork-checkout` honours the gate job (`test_a_job_that_waits_for_the_trust_gate_may_check_out_the_fork`). Compared with core main 33be668b9f; one form of a JavaScript default is left, named in [requirement 009](009-pattern-rules-from-core.md).
- [ ] The halves that read core's schema stay in core as smaller tests: the "no `__init__.py` under non-Python trees" half of `test_init_files.py` and the CSP-whitelist half of `test_no_external_cdn.py`. Open: core main (`3d5c729d`) still holds both tests whole. `test_init_files.py` passes over the non-Python trees and does not report an `__init__.py` below them, so that half has to be written.

### Wave 2: online

- [ ] `external/repository/test_urls_reachable.py` with `_host_gate.py` → `clean.unreachable-url --online`, one concurrency gate per host. Built; open until a machine without a proxy has asked all links of core main, because the parity run could ask 219 of 2497.
- [x] `external/update/docker/test_image_reachable.py` → `version.image-missing --online`. The parity run could not ask for 21 pins of core main, whose six registries the cloud blocks.
- [x] The digest half of `external/update/docker/test_image_pin_policy.py` → `version.image-pin-class --online` (a digest only where the registry publishes no semver tag).
- [x] Without `--online`, network or token each of them reports `not_covered`.

### Stays in core

- [ ] Core still has, unchanged: `external/update/docker/test_image_versions.py`, `test_image_architectures.py`, `test_arm64_images.py`, `external/update/repository/test_repository_versions.py`, `test_sha_pins_follow_tags.py`, `external/update/pip/test_pip_pins.py`, `external/update/source/test_version_sources.py`, `lint/repository/dependencies/test_baudolo_pin.py`, `test_deploy_toolchain_pin.py`, `test_requires_python_followers.py`, and `test_opentofu_pins.py` on the IAM line. Open: core main (`3d5c729d`) has all eleven, the last below `external/update/opentofu/` since the IAM line is merged, but at least four of them changed after this page was written, seen in the history since 2026-12-18: `test_image_versions.py`, `test_repository_versions.py` and `test_sha_pins_follow_tags.py` in `ccb88ba1`, `test_deploy_toolchain_pin.py` in `cdd9a08f`.

### Tests

- Unit: every new rule on small fixtures, one hit and one clean case each; the Jinja masking, the pins file and the conventions switch each on their own.
- Integration: the parity test per moved row on a read-only core main checkout; wave 2 on recorded registry and HTTP responses.
- E2E: core main's gate green after each sub-wave with the old tests gone; gui's quality run shows the new rules; operator checkpoint after each sub-wave.
