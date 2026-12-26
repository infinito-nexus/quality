# 027 - File header and docstring summary

## User Story

As a maintainer of any repository that quality checks, I want a short file header and a one-line docstring summary accepted by `clean.comment` while every other prose comment stays a finding, so that a reader learns what a file and a function are for without the code filling up with inline comments.

## Decisions (operator-confirmed 2026-12-20; do not re-litigate)

1. **Origin** (operator chat with Main 2.0, 2026-12-20): inline comments are mostly not useful, but a header at the start of a file and a docstring before a function are; the guideline must never lead to many inline comments.
2. **Shape** (card dfa1509c, "File header + function docstring, capped"): a file purpose header and one summary line per function or class docstring; inside bodies only an `Exception:` note and tool directives stay allowed, as before. Rejected: free docstrings, which bring back the narration the rule removes.
3. **Enforcement** (card f6879cfe): Quality enforces the policy through its own rules, persistently, for every repository it checks; the agent skills and core's `AGENTS.md` follow Quality's release.
4. **Caps** (card 146d0c9b, "Header 3 lines, summary 1 line, 100 chars"): a header holds at most 3 lines of text, a docstring summary exactly 1 line, and each such line at most 100 characters. Rejected: 88 characters, 5 header lines with a 2-line summary, and a header without docstring summaries.
5. **Header**: the comments before the first code of a file, a shebang aside, or a Python module docstring. Lines that hold only a block comment delimiter (`/*`, `*/`) are not counted. No list items (`-`, `*`, `+`, `1.`) in a header: a header names the purpose, it does not narrate steps.
6. **Summary**: a Python function or class docstring may start with one summary line, on the opening quote line or the next one, followed by the closing quotes, or by a blank line and its parameter-doc sections (`Args:`, `Returns:`, `Raises:` and the other `sections` of `rules/comments.yml`).
7. **Caps are data**: `header_lines` and `summary_width` in `rules/comments.yml`, read by the Python docstring patterns and the ast-grep header rule alike.
8. **Scope**: doc comments of other languages (`/** */`, `///`) keep today's form, tags or sections only. A summary line there needs a placement check against the following declaration and is a later requirement.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 027"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔍 A · Rule"]
        A1["🧩 caps in comments.yml, docstring and header patterns, ast-grep header util"] --> A2{"🧪 Unit and integration fixtures green?"}
        A2 -- "🔴 no: fix" --> A1
    end
    A2 -- "🟢 yes" --> B1
    subgraph B["🚀 B · Release and rollout"]
        B1["🏷️ Quality release"] --> B2["📨 Skills: kvb-code-clean comments.md and comments.py"]
        B2 --> B3["📨 Main 2.0: core AGENTS.md and docs"]
        B3 --> B4{"💬 Operator feedback?"}
        B4 -- "✏️ changes" --> A1
    end
    B4 -- "👍 fits" --> D1["🏁 Review, commit with operator OK, hand-over"]
```

## Acceptance Criteria

### Caps

- [x] `rules/comments.yml` holds `header_lines: 3` and `summary_width: 100`; `comment_patterns.comment_patterns` builds `@docstring`, `@header-docstring`, `@header-text` and `@header-list` from them.

### Python docstrings

- [x] A function or class docstring of one summary line passes, alone or followed by a blank line and its sections (`tests/unit/test_comment_caps.py::test_a_function_docstring_may_hold_one_summary_line`).
- [x] A second summary line, prose after the summary, a list item and a summary wider than 100 characters are findings (`test_a_function_docstring_refuses_more_than_one_summary_line`).
- [x] A module docstring of up to 3 lines of text passes; 4 lines, a step list or a line wider than 100 characters are a finding of `clean.comment/header` (`test_a_module_docstring_may_hold_a_header_of_up_to_three_lines`, `test_a_module_docstring_refuses_a_longer_header_or_a_step_list`).

### File headers in every language

- [x] Up to 3 comment lines before the first code pass in Python, shell, JavaScript and Rust; a fourth line, a list item, a line wider than 100 characters and a comment after code are findings (`tests/integration/rules/test_comment_headers.py::test_a_file_header_is_no_narration_within_its_caps`).
- [x] A block comment header counts its lines of text, not its delimiter lines (`test_a_leading_comment_is_a_header_within_the_line_caps`).

### Unchanged

- [x] Every fixture of `tests/integration/rules/test_comments.py` keeps its findings, apart from the comments decision 5 makes a header: the module docstring of `test_docstring_is_checked` and the top comments of `strict.py`, `scope.py`, `covers.py`, `covers.js` and `CORE_MARKER`. Since `d06d51d` a line of code stands above that comment in these five, so it is a finding as before: `test_comment_rule_edges`, `test_a_declared_directive_is_no_narration`, `test_a_language_limited_group_stays_in_its_language`, `test_docstring_is_checked`.

### Tests

- **Unit**: `tests/unit/test_comment_caps.py` matches the built patterns against accepted and refused texts.
- **Integration**: `tests/integration/rules/test_comment_headers.py` and `test_comments.py` run `quality check --all` on fixture repositories through ast-grep.
- **E2E**: n/a: the rule has no service surface; the rollout step checks real repositories.
