from pathlib import Path

from tests.unit.documents.support import judged, side_of

LAYOUTS = {path.stem: path.read_text(encoding="utf-8") for path in sorted((Path(__file__).parent / "layouts").glob("*.txt"))}
README = LAYOUTS["centred"]
PAGE = "README.md"
LICENCE = "MIT License\n\nCopyright (c) 1843 Ada Lovelace\n"
TESTS = ".github/workflows/tests.yml"
WORKFLOW = "name: Tests\non:\n  push:\n    branches: [main]\njobs:\n  unit:\n    runs-on: ubuntu-24.04\n    steps:\n      - run: pytest\n"
PUBLISHED = "name: Publish\non:\n  push:\n    tags: ['v*']\njobs:\n  publish:\n    runs-on: ubuntu-24.04\n    steps:\n      - uses: pypa/gh-action-pypi-publish@release/v1\n"
FILES = {
    PAGE: README,
    "LICENSE": LICENCE,
    "CHANGELOG.md": "# Changelog\n\n## [1.0.0] - 1843-09-01\n\nThe first one.\n",
    TESTS: WORKFLOW,
    ".github/workflows/publish.yml": PUBLISHED,
    "docs/look/engine.png": "picture",
}


def line_of(text: str, start: str) -> int:
    return next(row for row, line in enumerate(text.splitlines(), start=1) if line.startswith(start))


def changed(*pairs: tuple) -> str:
    """
    Args:
        pairs: (old, new) texts, each old one part of the README.

    Returns:
        The complete README with them replaced.
    """
    text = README
    for old, new in pairs:
        assert old in text
        text = text.replace(old, new)
    return text


def page_hits(root, rule: str, readme: str, files: dict | None = None) -> list:
    """
    Args:
        root: Folder the files are written to.
        rule: Name of a rule of the README behind `convention.readme-`.
        readme: The README.
        files: Files that replace those of the complete repository, None for
            one that is not there.

    Returns:
        (line, value) per finding, all of them in the README.
    """
    held = {**FILES, PAGE: readme, **(files or {})}
    found = judged(f"convention.readme-{rule}", side_of(root, {path: text for path, text in held.items() if text is not None}))
    assert {path for path, _, _ in found} <= {PAGE}
    return [(line, value) for _, line, value in found]
