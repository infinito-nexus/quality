# 028 - Shell scripts written inside YAML

## User Story

As a maintainer of an Ansible or compose repository that quality checks, I want a finding wherever a YAML file holds a shell script of more than one command, so that every script lives in a shell file that shellcheck, reviewers and tests read, and YAML only names which script runs.

## Decisions (operator order of 2026-12-20, relayed by Main 2.0; do not re-litigate)

1. **Origin**: written-out shell scripts must never live inline in YAML (Ansible tasks, vars, compose templates); they belong in a shell file, in core `roles/<role>/files/shell/<name>.sh`, fed via `lookup('file')` on stdin to `sh -s` or as `sh -c {{ lookup('file', ...) | quote }}`. The cases are `roles/web-app-openbao/tasks/utils/kv.yml` (`openbao_kv_script`) and about 60 multi-statement `sh -c` blocks in `roles/web-app-openbao/tasks`.
2. **New rule `clean.inline-shell-script`**, severity medium, beside the workflow-only `clean.inline-shell-logic`. Rejected: widening `clean.inline-shell-logic`, which flags a single pipe or `&&` and lets a plain sequence pass, the opposite of this rule; and `clean.embedded-code`, whose line limit lets a one-line `a; b; c` pass.
3. **What counts** (operator pick 648282b5 on Main 2.0's card): a shell text that runs two or more commands one after another at its top level (split by `;`, `&`, a line break or a second `&&` or `||`, outside quotes (`$'…'` included), escapes, comments, substitutions, parameter expansions and parentheses; `|&` is a pipe, a closing `}` no command) or holds a control keyword (`if`, `for`, `while`, `until`, `case`, `select`, `function`, `[[`) where a command starts. A single command or pipeline stays allowed, also with one `&&` or `||` fallback such as `bao auth list | grep -q x || bao auth enable x`; a backslash continuation and a heredoc's lines belong to their command. Rejected: counting every `&&` and `||`, which would move one-line idempotence guards into files.
4. **Shell texts read**, in every YAML file but GitHub workflows:
   - the value of Ansible `shell:`, `raw:` and `cmd:`, in their `ansible.builtin.*` and `community.*` forms;
   - the body a shell (`sh`, `bash`, `dash`, `zsh`) runs with a `-c` flag inside any script key (`command:`, `entrypoint:`, `script:`, `run:` and the keys above), an `argv` list or an item of a command list, nested bodies included;
   - the value of a key of the same file that an `sh -c {{ NAME }}` names in what the file runs (script keys and `argv` lists), directly or through a var those reach by `{{ NAME }}`, such as core's `cmd: "{{ openbao_kv_exec }} read"` with `openbao_kv_exec` running `sh -c {{ openbao_kv_script | quote }}`; a value an alias puts under several script keys is read under each.
5. **Finding line**: the line of the YAML value; one finding per line.
6. **Waivers**: `nocheck: clean.inline-shell-script -- <reason>` on the value's line or alone on the line above it.
7. **Rollout** (operator pick 289ac997): `--staged` and `--base` report only new hits, as for every rule; core moves the existing openbao blocks into `files/shell/` in a follow-up PR that lands with the release of this rule.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 028"] --> P2{"✅ Order clear?"}
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔍 A · Rule"]
        A1["🧩 statements() scanner and yaml builtin"] --> A2{"🧪 Unit and integration fixtures green?"}
        A2 -- "🔴 no: fix" --> A1
    end
    A2 -- "🟢 yes" --> B1
    subgraph B["🌍 B · Real repositories"]
        B1["🔎 quality check --all on core web-app-openbao"] --> B2{"💬 Operator feedback on the findings?"}
        B2 -- "✏️ changes" --> A1
    end
    B2 -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, hand-over to core"]
```

## Acceptance Criteria

### Rule

- [x] `ansible.builtin.shell: make build` and `ansible.builtin.shell: a | grep -q x || b` yield no finding; `a && b && c` yields one; a `shell: |` block of `set -eu` and `run` yields one on the `shell:` line.
- [x] `argv: [sh, -c, 'a && b || c']` yields one finding; `argv: [echo, -c, 'a; b']` yields none.
- [x] A compose `command: sh -c 'while true; do sleep 1; done'` yields one finding with the value `while` in the text report, `--json` and `--sarif` (`test_the_keyword_of_a_script_is_the_value_in_every_report`).
- [x] `command: "sh -c {{ kv_script | quote }}"` with a multi-statement `kv_script` var yields one finding on the var's line.
- [x] A GitHub workflow `run: a; b` yields no `clean.inline-shell-script` finding.
- [x] Quotes, comments, `$( )` substitutions and heredoc lines hide their `;`.

### Real repositories

- [x] `quality check --all` on core yields findings for `roles/web-app-openbao/tasks/utils/kv.yml` `openbao_kv_script`.

### Waivers

- [x] `nocheck: clean.inline-shell-script -- <reason>` alone above the value silences exactly that finding.

### Tests

- Unit: `tests/unit/test_statements.py`, the statement count and keyword per shell shape, the reason, and what `shell_texts()` reads.
- Integration: `tests/integration/rules/test_inline_shell.py`, one fixture per file kind, the waiver and the keyword in every report.
- E2E: n/a: no service or user interface changes.
