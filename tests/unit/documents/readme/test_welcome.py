import pytest

from quality.generic.documents.readme import BUILTINS
from tests.unit.documents.readme.support import (
    FILES,
    LAYOUTS,
    PAGE,
    README,
    changed,
    line_of,
    page_hits,
)
from tests.unit.documents.support import judged, side_of

PICTURE = 'src="docs/look/engine.png"'
ALT = 'alt="The engine, a brass machine with many wheels"'
SENTENCE = "Your sums are done before you have sharpened the pencil."
STORE = '    B -->|"sum"| C[("📜 Store")]\n'
WHOLE = [(None, None)]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ((PICTURE, PICTURE), []),
        ((PICTURE, 'src="./docs/look/engine.png?raw=true"'), []),
        ((PICTURE, 'src="https://raw.githubusercontent.com/ada/engine/v1.0.0/docs/look/engine.png"'), []),
        ((PICTURE, 'src="https://github.com/ada/engine/blob/feature/wheels/docs/look/engine.png?raw=true"'), []),
        ((PICTURE, 'src="https://raw.githubusercontent.com/ada/other/main/docs/look/engine.png"'), WHOLE),
        ((PICTURE, 'src="https://raw.githubusercontent.com/ada/engine/main/docs/look/lost.png"'), WHOLE),
        ((PICTURE, 'src="https://pictures.example.org/engine.png"'), WHOLE),
        ((PICTURE, 'src="docs/look/lost.png"'), WHOLE),
        ((PICTURE, ""), WHOLE),
        ((ALT, 'alt=" "'), WHOLE),
        ((ALT, ""), WHOLE),
    ],
    ids=["own", "own-with-query", "full-address", "full-address-of-a-branch", "other-repository", "full-address-without-file", "other-host", "without-file", "without-source", "blank-alt", "without-alt"],
)
def test_a_readme_shows_a_picture_of_its_own(tmp_path, change, expected):
    assert page_hits(tmp_path, "picture", changed(change)) == expected


def test_a_badge_is_no_picture(tmp_path):
    readme = changed((PICTURE, 'src="docs/badge.svg"'))
    assert page_hits(tmp_path, "picture", readme, {"docs/badge.svg": "picture"}) == WHOLE


def test_a_picture_in_code_is_not_shown(tmp_path):
    readme = LAYOUTS["short"].replace("![Three brass wheels](docs/look/engine.png)", "```markdown\n![Three brass wheels](docs/look/engine.png)\n```")
    assert page_hits(tmp_path, "picture", readme) == WHOLE


@pytest.mark.parametrize(
    ("told", "count"),
    [
        (SENTENCE, 1),
        ("Your sums, e.g. those of Dr. Babbage, are done at 3.30 p.m. by v2.0", 1),
        ("Ready? Your sums are done.", 2),
        (f"{SENTENCE}</b><br>\nIt never sleeps.<b>", 2),
        (f"{SENTENCE}</b></p>\n\n<p>It never sleeps.</p><p><b>", 2),
        ("It was built in 1843. It is fast.", 2),
        ("🧮", 0),
    ],
    ids=["one", "abbreviations", "question", "line-break", "paragraphs", "year", "emoji"],
)
def test_one_sentence_stands_below_the_name(tmp_path, told, count):
    readme = changed((SENTENCE, told))
    place = line_of(readme, '<p align="center"><b>') if count else line_of(readme, "<h1")
    assert page_hits(tmp_path, "sentence", readme) == ([] if count == 1 else [(place, None)])


def test_a_sentence_above_the_name_or_in_a_section_does_not_count(tmp_path):
    readme = LAYOUTS["short"].replace("Adds up what stands in a table\n\n", "").replace("# Engine\n", "It adds up.\n\n# Engine\n", 1)
    assert page_hits(tmp_path, "sentence", readme) == [(3, None)]


@pytest.mark.parametrize(
    "start",
    [
        "# Engine\n\n**English** | [Deutsch](README.de.md)\n\nIt adds up.\n",
        "<h1>Engine</h1>\n<h3>It adds up.</h3>\n",
        "<h1>Engine</h1><p>It adds up.</p>\n",
        "---\ntitle: The engine. It adds up.\n---\n\n# Engine\n\nIt adds up.\n",
        "\ufeff# Engine\n\nIt adds up.\n",
        "# Engine\n\nIt adds up.\n\n### Contents\n\n- [Cards](docs/cards.md)\n",
        "---\n\n# Engine\n\nIt adds up.\n\n---\n",
        "# Engine\n\n[The mill](docs/mill.md) and the store | with all its wheels | It adds up.\n",
    ],
    ids=["languages", "small-heading", "one-line", "front-matter", "byte-order-mark", "contents", "ruler", "strokes"],
)
def test_the_sentence_is_found_in_every_usual_start(tmp_path, start):
    assert page_hits(tmp_path / "one", "sentence", f"{start}\n## 👋 What is it?\n") == []
    assert page_hits(tmp_path / "two", "sentence", start.replace("It adds up.", "It adds up. It is fast.") + "\n## 👋 What is it?\n") != []


def test_a_link_to_another_file_is_no_readme(tmp_path):
    side = side_of(tmp_path, {**FILES, PAGE: "docs/index.md"})
    side.links = {PAGE}
    assert [name for name in BUILTINS if judged(f"convention.{name}", side)] == []


def test_the_first_of_two_equal_addresses_counts(tmp_path):
    readme = LAYOUTS["short"].replace("](docs/look/engine.png)", "][look]") + "\n[look]: docs/look/engine.png\n[look]: docs/look/lost.png\n"
    assert page_hits(tmp_path, "picture", readme) == []


def test_a_readme_needs_a_mermaid_diagram(tmp_path):
    assert page_hits(tmp_path, "diagram", README) == []
    assert page_hits(tmp_path, "diagram", changed(("```mermaid", "```text"))) == WHOLE


@pytest.mark.parametrize(
    ("added", "expected"),
    [
        (7, []),
        (8, [11]),
    ],
)
def test_a_diagram_has_at_most_ten_boxes(tmp_path, added, expected):
    chain = "".join(f'    C -. "row {number}" .-> D{number}["{number} & more"]:::cold\n' for number in range(added))
    readme = changed((STORE, f"{STORE}{chain}    classDef cold fill:#fff\n    style A fill:#000\n    click A href \"docs/cards.md\"\n"))
    assert page_hits(tmp_path, "diagram-size", readme) == [(line_of(readme, "```mermaid"), count) for count in expected]


def test_the_boxes_behind_the_first_line_of_a_diagram_count(tmp_path):
    chain = "graph TD; " + " ".join(f"A{number}-->B{number};" for number in range(6))
    readme = LAYOUTS["short"].replace("graph TD; Table-->Mill; Mill-->Sums;", chain)
    assert page_hits(tmp_path, "diagram-size", readme) == [(line_of(readme, "```mermaid"), 12)]


def test_a_frame_an_arrow_leads_to_and_a_label_over_two_lines_are_no_further_boxes(tmp_path):
    chain = "".join(f"    A{number} --> A{number + 1}\n" for number in range(8))
    frame = '    subgraph Store["📜 Store"]\n        A8\n    end\n    A0 --> Store\n    A0["wheels turn\n    A20 and B20 --> C20"]\n'
    readme = LAYOUTS["short"].replace("graph TD; Table-->Mill; Mill-->Sums;", f"flowchart TD\n{chain}{frame}    A8 --> A9")
    assert page_hits(tmp_path / "ten", "diagram-size", readme) == []
    assert page_hits(tmp_path / "eleven", "diagram-size", readme.replace("A8 --> A9", "A8 --> A9 --> A10")) == [(line_of(readme, "```mermaid"), 11)]


def test_messages_of_a_sequence_are_no_boxes(tmp_path):
    messages = "".join(f"    A{number}->>B{number}: row\n" for number in range(11))
    readme = LAYOUTS["banner"].replace("    Tabelle->>Mühle: Zeile\n", messages)
    assert page_hits(tmp_path, "diagram-size", readme) == []
