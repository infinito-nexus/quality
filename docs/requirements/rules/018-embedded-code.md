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
8. **Program written from text** (operator-confirmed 2026-12-22, card b25502c09a5e0513, pick "Extend clean.embedded-code: program written from text"): in Python, JavaScript and TypeScript a string written to a file (`write_text`, `write` to a `with` handle, `open().write`; `fs.writeFileSync`, `writeFile`, `appendFile`) is a `clean.embedded-code` finding when its text starts with a shebang or `<?php`, or the last part of the target path, for a temporary file its `suffix`, ends in a shell or PHP suffix (`.sh`, `.bash`, `.zsh`, `.php`) and the text has two or more non-blank lines (decision 2), or the program makes the same path executable (`chmod`, `os.chmod`, `chmodSync`, a `mode` option). The text is a literal, in Python also one inside `dedent()`, an f-string or template without what it inserts, or a name bound to one of them. A name means what the scope around it binds, in the way the language resolves it, and only while one assignment is all that ever stores it; two paths are the same when they are spelled alike and read the same variables, and a path spelled with more than 100 parts is compared with none. Same rule id, waivable only as today through the nocheck of decision 6; the fix is a fixture file the test copies in. The finding sits on the line where the write call starts. Rejected: a new test-only rule `test.inline-fixture`, since it is noisy on the YAML and JSON fixtures core tests write; language sniffing of every multi-line string, since it guesses languages with false positives. Data and config text (YAML, JSON, plain messages) written to a non-script path stays clean.
9. **Stub library, shell and PHP suffixes only** (operator-confirmed 2026-12-22, card 62292849, pick "Stub library + precise rule"; card 38ede636, pick "Keep .sh/.bash/.zsh/.php suffix trigger"): the suffix trigger of decision 8 covers only `.sh`, `.bash`, `.zsh` and `.php`; a `.py` or `.js` target is test data a test may write, such as a module under test. Quality's own tests take their command stubs from `tests/unit/fixtures/stubs/`, real script files that `install_stub` of `tests/unit/stubs.py` copies into a test's bin folder next to a `<name>.stub/` folder of behaviour files (log path, output, exit code), so no test writes a program from text. Rejected: the stub library with a suffix trigger for every script suffix, since the `.py` texts that tests hand to a linter would have to move to fixture files too; one helper that writes the shims under a single nocheck, since the shell text of about 35 tests would stay in Python strings no linter reads; a trigger on a shebang, `<?php` or an execute bit alone, since a sourced shell library without a shebang would then pass.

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
- [x] A Python `(bin / "entrypoint-utils.sh").write_text(STUB)` with `STUB` a module string constant yields one finding on the write line; `php.write_text(STUB)` followed by `php.chmod(0o755)` yields one; so do `write_text("#!/bin/sh\n...")`, `write_text("<?php ...")`, `with open("x.sh", "w") as f: f.write(...)` and `open("x.php", "w").write(...)`.
- [x] A JavaScript or TypeScript `fs.writeFileSync(path, STUB)` with a shebang constant, `fs.promises.writeFile("x.sh", text)`, and `writeFileSync` followed by `chmodSync(path, 0o755)` or carrying `{ mode: 0o755 }` each yield one finding on the write line.
- [x] `write_text("a: 1\n")` to `cfg.yml`, a `json.dumps` write, a plain message to `note.txt`, a `0o644` chmod, an empty text, a one-line text to `x.sh`, two lines of Python to `run.py` and the same shapes in JavaScript yield none.
- [x] In both languages a parameter, a loop variable or a nested definition hides a file constant of the same name, and a name assigned twice yields no text. In JavaScript so does a `const` or `let` of an inner block, while a class field, an enum member or a JSX attribute of that name changes nothing; in Python so does an import, an `except` or a `match` name, the names of a class body stay out of its methods and each `handle.write` takes the path of its own `with` block. A class body is read as a whole: a name it assigns only further down hides the file constant in it too.
- [x] An assignment counts for the one variable it changes. A variable or parameter of that name in another function, a `global` or `nonlocal` that is only read, a type such as `value: typeof STUB` and the key of a renamed property (`{ STUB: other }`) leave the file constant as it is; `for (STUB of all)` changes it, and a handle bound anew inside its `with` block has no path.
- [x] An expression is read where it stands: the default value of a parameter sees no variable of the function's body, the first iterable of a comprehension not its loop variable, and the value of a `var` inside a block sees the names of that block.
- [x] A chmod counts for a write only when both paths are spelled alike and read the same variables: `path.chmod(0o755)` in another function with its own `path` yields none, the same call in a function inside the writing one yields one.
- [x] `root / f"{stem}.sh"`, `"%s.sh" % stem`, `` `${dir}/x.sh` ``, `new URL("./x.sh", import.meta.url)` and a `NamedTemporaryFile` with `suffix=".sh"` are script paths. `Path("x.sh").parent / "cfg.yml"`, `paths["x.sh"]` and a call that is no path function, such as `name.removesuffix(".sh")` or `log_for("install.sh")`, are none.
- [x] A JavaScript write inside a comment, a string, a regular expression or a `function writeFile(...)` declaration yields none, one inside the `${}` of a template yields one, a comment between arguments is skipped, a bare numeric `mode` reads as decimal and a `mode` in quotes as octal.
- [x] Compared on 2026-12-22 for names handed to a call, JSX files aside: 38878 in the JavaScript and TypeScript files of core, gui, cosmos, skills, package-manager and quality resolve as the TypeScript compiler resolves them, none of them counts as a constant although the compiler sees it assigned again (`++` and `--` aside), and 66504 in 1938 Python files of core, gui, skills and quality resolve as `symtable` resolves them.
- [x] Both readers take linear time: four times the nesting, names, writes or path parts take less than eight times the CPU time, and a program nested too deep for Python's parser does not stop the check.
- [x] `quality check --all --rule clean.embedded-code` on the quality repository yields no finding: its tests install stubs from `tests/unit/fixtures/stubs/`.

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
