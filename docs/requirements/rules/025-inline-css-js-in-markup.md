# 025 - Inline CSS and JavaScript in markup

## User Story

As a maintainer of any repository that quality checks, I want a finding wherever a markup file (HTML, XHTML, SVG, Markdown, Vue, Svelte or a template of one of them) carries more than a mini block of CSS or JavaScript, or any inline event handler, so that styling and logic live in their own `.css` and `.js` files where their linters, caches, content security policy and reviewers see them.

## Decisions (operator-confirmed 2026-12-04; do not re-litigate)

1. **Per block, three rules** (pick "A: per block"): `clean.inline-script` also measures executable `<script>` bodies in markup; the new `clean.inline-style` measures `<style>` bodies; the new `clean.inline-handler` flags `on*=` attributes. Rejected: one byte budget per file, since one big block and many small ones would score alike; any body forbidden, since a loader or a few declarations would need waivers everywhere.
2. **Limits: 11 logical lines or 600 characters per block** (pick "11 lines / 600 chars"): a block fails when it exceeds either; logical lines skip blank and comment-only lines; the character limit catches minified one-liners. Rejected: 20 lines / 1200 characters (too much logic fits), 5 lines / 300 characters (bootstraps fail), an extra total per file.
3. **Configuration and loading stay inline** (operator: "configuration allowed, the rest moved out, only mini scripts for configuration and loading"): data islands (`type="application/json"`, `application/ld+json`, `importmap`, `speculationrules`), `<script src=...>` and `<link rel="stylesheet">` are never measured; executable script and style bodies are.
4. **Attributes** (pick "Handlers 0, style short"): every `on*=` attribute is a `clean.inline-handler` finding; a `style=` attribute with more than 3 declarations is a `clean.inline-style` finding.
5. **Formats** (picks: other HTML templates, SVG, Markdown raw HTML, Vue/Svelte): `.html`, `.htm`, `.xhtml`; any template suffix (`.j2`, `.jinja`, `.jinja2`, `.twig`, `.erb`, `.hbs`, `.handlebars`, `.mustache`, `.njk`, `.ejs`, `.liquid`) whose inner suffix is one of them or `.svg`; `.php`, `.phtml`; `.svg`; `.md`, `.mdx` (raw HTML blocks); `.vue`, `.svelte` with the same limits. Template expressions inside a block (`{{ nonce }}`, `{% if %}`) count as text. Rejected: a higher limit for single-file components, since configuration and loading are all that stays inline there too.
6. **Waivers**: `nocheck: <rule> -- <reason>` on or above the opening tag or attribute line, as for every rule (requirement 007).
7. **Skills applies it**: once released, Skills runs the rules on the skills repository and moves the CSS and JavaScript of `orchestrator/templates/index.html.j2` into static files.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["📋 Requirement 025"] --> P2{"✅ Operator approves?"}
        P2 -- "✏️ corrections" --> P1
    end
    P2 -- "🤖 yes" --> A1
    subgraph A["🔍 A · Blocks"]
        A1["🧩 Block finder per format"] --> A2["📏 Logical lines and characters"]
        A2 --> A3{"🧪 Hit and clean fixture per format?"}
        A3 -- "🔴 no: fix" --> A1
    end
    A3 -- "🟢 yes" --> B1
    subgraph B["🏷️ B · Attributes"]
        B1["🧩 on*= and style= finder"] --> B2{"🧪 Fixtures green?"}
        B2 -- "🔴 no: fix" --> B1
    end
    B2 -- "🟢 yes" --> C1
    subgraph C["🌍 C · Real repositories"]
        C1["🔎 quality check --all on skills, core, gui, quality"] --> C2{"💬 Operator feedback on the findings?"}
        C2 -- "✏️ changes" --> A1
    end
    C2 -- "👍 fits" --> D1["🏁 Review, commit with operator OK, release, hand-over to Skills"]
```

## Acceptance Criteria

### Blocks

- [x] A `.html` file with a `<style>` of 12 logical lines yields one `clean.inline-style` finding; 11 lines yield none.
- [x] A `<script>` of one line with 601 characters yields one `clean.inline-script` finding; 600 characters yield none.
- [x] Blank and comment-only lines (`/* */`, `//`, `<!-- -->`) do not count as logical lines.
- [x] `<script type="application/json">`, `application/ld+json`, `importmap`, `speculationrules` and `<script src=...>` yield no finding at any size.
- [ ] skills' `orchestrator/templates/index.html.j2` as measured on 2026-12-04 (raw lines: style 543, scripts 189, 103, 11 and 2) yields three findings (the 543-line style, the 189-line and the 103-line script) and none for the 11-line and the 2-line script.

### Attributes

- [x] `<button onclick="x()">` yields one `clean.inline-handler` finding.
- [x] `style="a:1;b:2;c:3"` yields none; `style="a:1;b:2;c:3;d:4"` yields one `clean.inline-style` finding.

### Formats

- [x] The same hit fixture as `.xhtml`, `.html.j2`, `.html.twig`, `.php`, `.svg`, `.md`, `.vue` and `.svelte` yields the same findings; a `.j2` file without a markup inner suffix yields none.

### Waivers

- [x] `nocheck: clean.inline-style -- <reason>` above the `<style>` tag silences exactly that finding.

### Tests

- Unit: block finder, logical-line and character counting, attribute parsing, one hit and one clean fixture per format, the waiver.
- Integration: `quality check --all` on fixture repositories per format; a run on a skills checkout reproduces the `index.html.j2` findings.
- E2E: n/a: no service or user interface changes.
