# 018 - Embedded Code

## User Story

As a maintainer of any repository that quality checks, I want a finding wherever a program of one language is pasted as text into a file of another (a multi-line `bash -lc '...'` in a workflow, a shell body inside a shell script, a Python file inside a heredoc, an Ansible `shell:` block), so that every program lives in its own file where its own linters, tests and reviewers see it.

## Decisions (operator-confirmed 2026-11-29; do not re-litigate)

1. **Two rules** (pick "A: extend + embedded-code"): `clean.inline-script` keeps its size limit and gains enforcers beyond workflows; the new `clean.embedded-code` flags a body handed to an interpreter as text. Rejected: "an interpreter call may only point at a file" (any inline body fails), since one-liners such as `python -c 'import x'` would need waivers everywhere; tree-sitter language detection of every string, since it costs most and guesses languages with false positives.
2. **Threshold: two lines** (pick "From 2 lines"): an embedded body of one line passes; a body of two or more lines is a finding. `clean.inline-script` keeps its limit of 11 logical lines.
3. **Interpreters**: a body counts as embedded code when it is the text argument of `sh`/`bash`/`dash`/`zsh` with `-c` or `-lc`, `python`/`python3` with `-c`, `node` with `-e`, `php` with `-r`, `perl`/`ruby` with `-e`, or a heredoc or here-string fed to one of them (`python3 - <<'EOF'`, `bash <<EOF`). Nesting counts on its own: shell inside shell inside a workflow is one finding per level.
4. **Kinds** (pick, all four): workflows (`run:` blocks and the strings in them); Ansible tasks (`shell:`, `command:`, `script:`, `ansible.builtin.*` and `community.*` forms, `argv` lists carrying `sh -c`); shell scripts, Makefile recipes and Dockerfile `RUN` (heredoc form included); Python `subprocess`/`os.system` and JavaScript `execa`/`child_process` argument lists carrying `sh -c` bodies. An Ansible task file is a YAML file whose list items carry a module key; no new kind is added.
5. **Extension of `clean.inline-script`**: the same builtin also measures Ansible `shell:`/`command:` blocks, compose `command:`/`entrypoint:` scalars and Dockerfile `RUN` bodies; core's `test_inline_script_block_size` is the parity reference (requirement 017).
6. **Waivers**: `# nocheck: clean.embedded-code -- <reason>` on the line above, as for every rule (requirement 007); no rule-specific allowlist.
7. **Core and pkgmgr follow**: core's `test_no_inline_multiline_php_in_sh` moves into `clean.embedded-code` (requirement 017, sub-wave 1c); package-manager's own lint (PKGMGR moved the test-virgin bodies into `scripts/test/virgin/*.sh`) is deleted once quality reports the same.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 018"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔍 A · Detection"]
        A1["🧩 Interpreter-body finder per kind"] --> A2["🪆 Nesting: re-scan each body"]
        A2 --> A3{"🧪 Fixtures: hit and clean per kind?"}
        A3 -- "🔴 no: fix" --> A1
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["📏 B · inline-script beyond workflows"]
        B1["🧩 Ansible, compose, Dockerfile enforcers"] --> B2{"🧪 Parity with core's block-size test?"}
        B2 -- "🔴 no: fix" --> B1
    end
    B2 -- "🟢 yes" --> C1
    subgraph C["🌍 C · Real repositories"]
        C1["🔎 quality check --all on core, pkgmgr, gui, quality"] --> C2{"💬 Operator feedback on the findings?"}
        C2 -- "✏️ changes" --> A1
    end
    C2 -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, hand-over to Stage 2.0, PKGMGR and Store"]
```

## Acceptance Criteria

### Detection

- [x] A workflow `run:` holding `bash -lc '` followed by two lines yields one `clean.embedded-code` finding; the same with one line yields none.
- [x] A `.sh` file with `python3 - <<'EOF'` and two body lines yields one finding naming `python3`.
- [x] A `.sh` file with `bash -c "` and a multi-line body that itself holds `sh -c '` with two lines yields two findings (nesting).
- [x] An Ansible task with `ansible.builtin.shell: |` holding `bash -lc` with a two-line body yields one finding; a task without an interpreter call yields none.
- [x] A Makefile recipe line `python3 -c "` continued over two lines yields one finding.
- [x] A Dockerfile `RUN <<EOF` heredoc whose body starts `python3 - <<PY` with two lines yields one finding.
- [x] A Python `subprocess.run(["sh", "-c", "a\nb"])` and a JavaScript `execa("sh", ["-c", "a\nb"])` each yield one finding.
- [x] `# nocheck: clean.embedded-code -- <reason>` above the call silences exactly that finding.

### inline-script beyond workflows

- [x] An Ansible `shell:` block, a compose `command:` scalar and a Dockerfile `RUN` body of 12 logical lines each yield one `clean.inline-script` finding; 11 lines yield none.
- [x] On a read-only core main checkout, `clean.inline-script` reports the same files as core's `test_inline_script_block_size` for the Ansible and workflow blocks that test covers; markup `<script>` findings belong to requirement 025.

### Real repositories

- [x] `quality check --all --rule clean.embedded-code` runs on core, package-manager, gui and quality; its finding counts per repository are shown at the operator checkpoint.
- [x] Core's `test_no_inline_multiline_php_in_sh` findings are a subset of `clean.embedded-code` on core main.

### Tests

- Unit: one hit and one clean fixture per interpreter, per kind and for nesting; the waiver; the two-line threshold.
- Integration: parity with core's `test_inline_script_block_size` and `test_no_inline_multiline_php_in_sh` on a read-only core main checkout.
- E2E: `quality check --all` on core, package-manager, gui and quality; operator checkpoint on the finding counts.
