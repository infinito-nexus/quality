import pytest

from quality.generic.documents.readme import BUILTINS as README_RULES
from quality.generic.documents.releases import BUILTINS as CHANGELOG_RULES
from quality.generic.documents.update import calls_of
from tests.unit.documents.releases.support import ARCHIVE, ENTRY, START, changelog
from tests.unit.documents.support import hits_of, judged, side_of
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

SIZE = 400
KNOWN = {START: "from: 2.0.0\n", f"{ARCHIVE}/details/2.0.0.md": "# All points\n"}
PIECES = {
    "brackets": "[",
    "pictures": "![",
    "closed": "[a](",
    "labels": "[a][b]",
    "anchors": "<a href='x'>",
    "images": "<img src='x' alt='",
    "comments": "<!--",
    "ticks": "`a`` ",
    "stars": "**a* ",
    "words": "Mr. a.b.c ",
    "headings": "## 👋 a\n\n",
    "groups": "Gifts:\n\n",
    "points": "- a\n  b\n",
    "nested": " - a\n",
    "arrows": "- a 1 → 2 to ",
    "definitions": "[a]: b\n",
    "tables": "| a | b |\n| - | - |\n",
    "html-tables": "<table>\n",
    "releases": "## [2.0.0]\n",
    "letters": "a" * 40,
    "dots": "." * 40,
    "licences": "gpl2",
    "sections": "## 📄 a\n[a](b)\n",
    "starts": "## 🚀 a\n\n```bash\nmake\n```\n\n",
    "known": "✨ Added:\n\n- a\n\n",
    "people": "👥 Contributors:\n\n- [a][b]\n\n",
    "addresses": "https://github.com/ada/engine/blob/main/a/docs/changelog/details/a.md ",
}


RULES = {"README.md": README_RULES, "CHANGELOG.md": CHANGELOG_RULES}
TITLE = "# Engine\n\n## [2.0.0] - 1843-09-01\n\n"


def slowdown(root, rules: dict, path: str, text_of) -> float:
    """
    Args:
        root: Folder the files are written to.
        rules: The rules that judge the file.
        path: The README or the changelog.
        text_of: Function from a size to a text of it.

    Returns:
        The first slowdowns() round below the limit, or the last one.
    """

    def run(side) -> None:
        side.document_cache.clear()
        for name in rules:
            judged(f"convention.{name}", side)

    return slowdowns(run, SIZE, lambda size: side_of(root / str(size), {path: text_of(size), **KNOWN}))[-1]


@pytest.mark.parametrize("piece", PIECES.values(), ids=PIECES)
@pytest.mark.parametrize(
    ("path", "form", "rules"),
    [
        ("README.md", "# Engine\n\n{0}\n\n```mermaid\nflowchart LR\n{0}\n```\n\n## 🚀 Start\n\n```bash\n{0}\n```\n\n## 📄 Licence\n\n{0}\n", README_RULES),
        ("CHANGELOG.md", changelog(ENTRY.replace("{", "").replace("- Nextcloud", "{0}\n- Nextcloud"), "1.9.0") + "\n- {0}\n", CHANGELOG_RULES),
    ],
    ids=["readme", "changelog"],
)
def test_the_rules_read_a_document_in_linear_time(tmp_path, piece, path, form, rules):
    assert slowdown(tmp_path, rules, path, lambda size: form.format(piece * size)) < SLOWDOWN_LIMIT


def test_the_findings_of_one_line_hold_its_text_once(tmp_path):
    side = side_of(tmp_path, {"README.md": f"# Engine\n\n{'<h2>a</h2>' * SIZE}\n"})
    found = hits_of("convention.readme-heading-emoji", side)
    texts = {id(part): len(part) for hit in found for part in hit.source}
    assert len(found) == SIZE
    assert sum(texts.values()) < 2 * SIZE * len("<h2>a</h2>")


def listed(size: int) -> str:
    items = "".join(f"- [a][l{number}] https://github.com/ada/engine/a{number}\n" for number in range(size))
    return f"{TITLE}It adds up.\n\n✨ Added:\n\n{items}\n" + "".join(f"[l{number}]: b{number}\n" for number in range(size))


@pytest.mark.parametrize(("name", "rules"), RULES.items(), ids=RULES)
def test_many_different_addresses_are_read_in_linear_time(tmp_path, name, rules):
    assert slowdown(tmp_path, rules, name, listed) < SLOWDOWN_LIMIT


@pytest.mark.parametrize("piece", ["[a][l] ", "![a][l] ", "[![a][l]][l] "], ids=["links", "pictures", "badges"])
@pytest.mark.parametrize(("name", "rules"), RULES.items(), ids=RULES)
@pytest.mark.parametrize("start", ["https://github.com/ada/engine/", "https://img.shields.io/", "docs/"], ids=["own", "badge", "path"])
def test_a_long_address_behind_many_links_is_read_once(tmp_path, piece, name, rules, start):
    assert slowdown(tmp_path, rules, name, lambda size: f"{piece * size}\n\n{TITLE}{piece * size}\n\n[l]: {start}{'a' * size * 9}\n") < SLOWDOWN_LIMIT


@pytest.mark.parametrize(
    "piece",
    ["infinito-nexus/quality/.github/workflows/", "infinito-nexus/quality@$A ", "infinito-nexus/quality@${{ ", "A: 1.0\n", "infinito-nexus/quality # ", "github:infinito-nexus/quality?", "git+a", "clone download ", "repository: &", "infinito-nexus/quality/a # v1.0 "],
)
def test_the_calls_of_a_workflow_are_found_in_linear_time(piece):
    found = slowdowns(lambda text: calls_of(text, "infinito-nexus/quality"), SIZE, lambda size: f"{piece * size}\ninfinito-nexus/quality@$A\n")
    assert found[-1] < SLOWDOWN_LIMIT, found
