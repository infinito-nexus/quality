# 026 - Inline SQL in code

## User Story

As a maintainer of any repository that quality checks, I want a finding wherever code hands a SQL statement to a database call as a string literal, so that every query lives in a `.sql` file or comes from a query builder, where SQL linters, reviewers and the schema see it, and code holds no SQL text of its own.

## Decisions (operator-confirmed 2026-12-09; do not re-litigate)

1. **Origin** (operator, denied card of Security 2.0, msg 2519a6d784c9326b): "SQL queries wenn möglich nicht direkt in Code ausführen ... soll nach .sql files exportiert werden oder framework genutzt werden"; the case is `infinito-nexus/security` `src/web.rs:1504`, `sqlx::query("INSERT INTO orders ...")`.
2. **New rule `clean.inline-sql`**, severity medium, lens SRP, next to `clean.embedded-code`. Rejected: folding it into `clean.embedded-code`, whose line limit lets one-line programs pass, while a one-line `INSERT` is exactly the case.
3. **What counts**: a string literal, raw string or concatenation of literals that starts, after whitespace and comments, with a SQL statement keyword (`SELECT`, `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `WITH`, `CREATE`, `ALTER`, `DROP`, `TRUNCATE`, `REPLACE`, `UPSERT`), case-insensitive, and is the query argument of a database call. Rejected: every string holding a SQL keyword, since log messages and docs would hit.
4. **Database calls per language**, enforced by ast-grep:
   - Rust: `sqlx::query`, `query_as`, `query_scalar`, `query_with`, `query_as_with`, the macros `query!`, `query_as!`, `query_scalar!`, and `.execute`, `.prepare` on a connection with a literal.
   - Python: `.execute`, `.executemany`, `.executescript`, `.mogrify`, `text(...)` of SQLAlchemy, `.raw(...)` of Django.
   - JavaScript and TypeScript: `.query`, `.execute`, `.raw`, `.prepare`, `.exec` with a literal or a template literal.
   - Go: `.Query`, `.QueryRow`, `.QueryContext`, `.QueryRowContext`, `.Exec`, `.ExecContext`, `.Prepare`, `.PrepareContext`.
   - Java and Kotlin: `prepareStatement`, `createStatement().execute*`, `createNativeQuery`, `@Query` with a literal.
   - PHP: `->query`, `->prepare`, `->exec`.
5. **Stays clean**: `sqlx::query_file!`, `query_file_as!`, a query read from a `.sql` file (`include_str!("*.sql")`, `open(...).read()`), a query builder or ORM call without SQL text, and SQL in `.sql` files and migrations.
6. **Waivers**: `nocheck: clean.inline-sql -- <reason>` on or above the call, as for every rule (requirement 007), for a query that cannot move, such as a one-off health probe.
7. **Rollout**: `--staged` and `--base` report only new hits, as for every rule; Security 2.0 moves the security repository's queries out, starting with `src/web.rs`.
8. **A keyword ends as SQL ends it** (proposal of an agent, 2026-12-25): a keyword with a hyphen behind it is another word, so the git commands `update-ref`, `update-index` and `merge-base` handed to a call named `raw` or `text` stay clean; a comment, `--`, right behind the keyword still counts.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 026"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔍 A · Rule"]
        A1["🧩 ast-grep rule per language"] --> A2{"🧪 Hit and clean fixture per language?"}
        A2 -- "🔴 no: fix" --> A1
    end
    A2 -- "🟢 yes" --> B1
    subgraph B["🌍 B · Real repositories"]
        B1["🔎 quality check --all --rule clean.inline-sql on security, core, gui, skills, quality"] --> B2{"💬 Operator feedback on the findings?"}
        B2 -- "✏️ changes" --> A1
    end
    B2 -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, hand-over to Security 2.0"]
```

## Acceptance Criteria

### Rust

- [x] `sqlx::query("INSERT INTO orders (id) VALUES ($1)")` yields one `clean.inline-sql` finding on its line; `sqlx::query_file!("queries/insert_order.sql")` and `sqlx::query(include_str!("insert_order.sql"))` yield none.
- [x] `infinito-nexus/security` at `2e7e013` yields a finding at `src/web.rs:1498`, the line of the database call; the denied card of Security 2.0 named line 1504, where no commit its branches, tags and pull requests reach holds a literal query. That the rule finds such a call is held by `test_a_statement_handed_to_a_database_call_is_found_and_a_file_or_builder_is_not`.

### Other languages

- [x] Per language of decision 4, one hit fixture (a literal statement in a database call) yields one finding, and one clean fixture (the query read from a `.sql` file or built by a query builder) yields none.
- [x] A log message `"select a file"` passed to a logger yields none.
- [x] `git.raw("update-ref", ...)` and `git.text("merge-base", ...)` yield none, a statement whose keyword a comment or an escaped line break ends yields one: `test_a_statement_handed_to_a_database_call_is_found_and_a_file_or_builder_is_not`.

### Waivers

- [x] `nocheck: clean.inline-sql -- <reason>` above the call silences exactly that finding.

### Tests

- Unit: one hit and one clean fixture per language and call, the keyword match, concatenated literals, the waiver.
- Integration: `quality check --all --rule clean.inline-sql` on a fixture repository per language; `--staged` reports only an added call. A statement joined from thousands of parts is judged.
- E2E: n/a: no service or user interface changes.
