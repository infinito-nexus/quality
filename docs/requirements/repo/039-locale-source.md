# 039 - Locale Source

Status: proposal. No decision below is confirmed by the operator yet.

## User Story

As the operator of several repositories that serve texts to people, I want Quality to keep its texts in the one file every other repository uses, so that a new text needs one line and core's shared tools translate it (issue #72, core requirement 128).

## Background

Commit `91cd182` already moved the catalogs from `service/web/quality_web/locale` to `locale/<lang>/LC_MESSAGES/quality.po`, together with `locale/quality.yml`. What was missing: that file held JSON under a `.yml` name, so it did not have the form issue #72 asks for; the test of the keys searched the templates for text; and no page said how a text is added.

None of the 182 catalogs holds a translation, before the move and after it, and none holds a comment for translators or a place of use. The page is therefore served in English only, besides the legal pages, which are written in English and German.

## Decisions (proposed by the agent of issue #72, 2026-12-24; open for the operator)

1. **One line per text**: `locale/quality.yml` holds one `key: "text"` line per text, the text double-quoted and JSON-escaped. It is plain YAML for core and needs no YAML parser in the web image. Rejected: JSON under a `.yml` name, since a comment such as core's `# nocheck: untranslatable` breaks it, and PyYAML in the image, since a line reader is enough. A comment stands on a line of its own.
2. **A wrong line stops the start**: a line that is no such pair and a key that stands twice raise an error with the file and the line. Rejected: skipping it, since the page would fail later, on the one view that asks for the text.
3. **The key names the page a text was written for**: `report.` for the report, `error.` for the error pages; another page may use it too. The catalogs hold no places and core writes none, so no second list of places is kept by hand.
4. **Used texts are read from the syntax trees**: Jinja's parser gives every `t(...)` call, Python's parser every key the code passes on. A key put together at run time is recorded while the page is served. Rejected: a search for text in the files, since it misses a call it does not foresee.
5. **No translation tool here**: core extracts and translates. The `catalogs` stage of `service/web/Dockerfile` only compiles with `msgfmt`.
6. **The catalogs stay byte for byte as they are**: core's extraction keeps every pair but sorts three texts to another place, because `91cd182` added them by hand. The next new text brings that order along. Rejected: sorting them here, since it changes 182 files without changing a text and collides with every branch that adds one.
7. **`make rendered` unpacks the whole older state**: its list of folders left `locale/` out, so the older pages were built with the texts of the checkout. Rejected: adding the folder to the list, since the next one is forgotten the same way.
8. **A text core takes for a name is marked**: core leaves out a text that is only a name, an abbreviation, a version or a URL, and the page offers a language only when its catalog holds every text. Such a line needs `# nocheck: untranslatable` above it. None of today's 51 texts is one.

## Approach

```mermaid
flowchart TD
    subgraph P["🧭 0 · Preparation"]
        P1["💬 Issue 72"] --> P2["📋 Requirement 039"]
    end
    P2 --> A1
    subgraph A["🗂️ A · One file"]
        A1["🔎 Old and new catalogs compared pair by pair"] --> A2["📝 locale/quality.yml, one line per text"]
        A2 --> A3["🌐 Web service reads it line by line"]
        A3 --> A4{"🧪 Service tests green?"}
        A4 -- "🔴 no: fix" --> A2
    end
    A4 -- "🟢 yes" --> B1
    subgraph B["🖼️ B · Proof"]
        B1["⚙️ Core's extraction keeps every pair"] --> B2["🖼️ make rendered: no page looks different"]
        B2 --> B3{"💬 Operator feedback?"}
        B3 -- "✏️ changes" --> A2
    end
    B3 -- "👍 fits" --> E1["🏁 Review, commit with operator OK, hand-over"]
```

## Acceptance Criteria

### Source and catalogs

- [x] `locale/quality.yml` holds one `key: "text"` line per text, and a YAML parser reads the same keys and texts from it as the web service.
- [x] Every pair of `msgctxt` and `msgid` of the catalogs before the move is in the catalogs after it with the same translation, except the one text `91cd182` reworded.
- [x] Core's `make i18n-extract root=<checkout> domain=quality` reads the file and keeps every pair of every catalog.
- [x] A line without a key, without quotes or with a repeated key stops the web service with the file and the line.

### Web service

- [x] The texts the templates and the Python code ask for are those of `locale/quality.yml`, in both directions.
- [x] No file names `service/web/quality_web/locale` as a place to read from, and no translation tool is in the repository.
- [x] The web image builds and holds a compiled catalog of every language.
- [x] `make rendered` with the state before this change as its base finds no page that looks different.

### Documentation

- [x] `docs/service/hosted.md` says in three sentences how a text is added and translated.

### Later, not part of this change

- [ ] Core's `make i18n-translate root=<checkout> domain=quality gateway=<url>` fills the catalogs. Core requirement 128 puts this off until its shared stack is up.

### Tests

- Unit: `make test-service`: the source file, its reader and the used texts.
- Integration: n/a: core's extraction runs in core.
- E2E: `make rendered RENDERED_BASE=<commit before this change>`.
