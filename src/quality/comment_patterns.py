from quality.suppress import PATTERN_STEPS, alternatives, spellings


def comment_patterns(raw: dict) -> dict:
    """
    Args:
        raw: Content of comments.yml: the comment marker, each tool's pragma
            spellings, the parameter-doc sections, doc tags, the
            `pattern_steps` cap of allowed pragma regexes and the
            `header_lines` and `summary_width` caps of a file header and a
            docstring summary.

    Returns:
        Placeholder to pattern for every language alike. Every pattern
        compiles for Rust's regex crate and for Python; `@docstring` and
        `@header-docstring` alone need Python's lookahead and
        backreferences. `@header-text` and `@header-list` bound a leading
        comment block. `@pattern-steps` holds the cap, for the rg rules that
        set `declared_pragmas`.
    """
    marker = spellings(raw, "marker")
    sections = "|".join(spellings(raw, "sections"))
    tag = f"@(?:{'|'.join(spellings(raw, 'doc_tags'))})"
    suppressing = alternatives(spellings(raw, "pragmas"))
    entries = "(?:(?P=i)[ \\t]+\\S[^\\n]*\\n|[ \\t]*\\n)*"
    lines = spellings(raw, "header_lines")
    width = spellings(raw, "summary_width")
    return {
        "@pattern-steps": spellings(raw, PATTERN_STEPS),
        "@pragma": f"(?i)(?:(?:^|\\s){marker}\\s*(?:{suppressing})|{alternatives(spellings(raw, 'pragmas_anywhere'))})",
        "@doc-block": (
            f"^(?:/\\*\\*[ \\t]*{tag}[^\\n]*?\\*/|/\\*\\*[ \\t]*(?:{tag}[^\\n]*\\n"
            f"|\\n(?:[ \\t]*\\*[ \\t]*\\n)*[ \\t]*\\*[ \\t]+{tag}[^\\n]*\\n)"
            f"(?:[ \\t]*\\*[^\\n]*\\n)*[ \\t]*\\*/)$"
        ),
        "@block-sections": (
            f"^/\\*+[ \\t]*\\n(?:[ \\t]*\\*[ \\t]*\\n)*(?:[ \\t]*\\*[ \\t]?(?:{sections}):[ \\t]*\\n"
            f"(?:[ \\t]*\\*(?:[ \\t]{{2,}}\\S[^\\n]*|[ \\t]*)\\n)*)+[ \\t]*\\*/$"
        ),
        "@docstring": docstring_pattern(sections, entries, 1, width),
        "@header-docstring": docstring_pattern(sections, entries, lines, width),
        "@header-text": (
            f"^(?:[ \\t]*/\\*+!?[ \\t]*\\n)?[^\\n]{{0,{width}}}(?:\\n[^\\n]{{0,{width}}}){{0,{lines - 1}}}"
            f"(?:\\n[ \\t]*\\*+/[ \\t]*)?$"
        ),
        "@header-list": f"(?m)^[ \\t]*(?:(?:{marker}|\\*)[ \\t]*(?:[-+*]|\\d+[.)])|[-+]|\\d+[.)])[ \\t]",
        "@header-position": f"-n+{lines}",
    }


def docstring_pattern(sections: str, entries: str, lines: int, width: int) -> str:
    """
    Args:
        sections: Alternation of the parameter-doc section names.
        entries: Pattern of the indented lines under one section.
        lines: Most summary lines before the sections.
        width: Most characters of one summary line.

    Returns:
        Python pattern of a docstring that is an Exception, or up to `lines`
        summary lines without list items, followed by the parameter-doc
        sections after a blank line, or only those sections.
    """
    summary = (
        f"(?=\\S)(?!(?:{sections}):[ \\t]*\\n)(?![-*+][ \\t]|\\d+[.)][ \\t])"
        f"(?:(?!(?P=q))[^\\n]){{1,{width}}}"
    )
    block = f"(?:{sections}):[ \\t]*\\n{entries}(?:(?P=i)(?:{sections}):[ \\t]*\\n{entries})*(?P=i)(?P=q)"
    return (
        f"[rRuU]{{0,2}}(?P<q>\"\"\"|''')(?:\\s*Exception:[\\s\\S]*"
        f"|(?:[ \\t]*\\n[ \\t]*)?(?:{summary}\\n[ \\t]*){{0,{lines - 1}}}{summary}(?P=q)\\Z"
        f"|(?=[\\s\\S]*\\n(?P<i>[ \\t]*)(?P=q)\\Z)(?:[ \\t]*\\n(?:[ \\t]*\\n)*(?P=i))?"
        f"(?:{summary}\\n(?:(?P=i){summary}\\n){{0,{lines - 1}}}"
        f"(?:(?P=i)(?P=q)|(?:[ \\t]*\\n)+(?P=i){block})|{block}))"
    )
