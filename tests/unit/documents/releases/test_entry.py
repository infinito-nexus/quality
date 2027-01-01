import pytest

from quality.generic.documents.releases import BUILTINS
from tests.unit.documents.releases.support import (
    ARCHIVE,
    ENTRY,
    PAGE,
    START,
    changelog,
    entry_hits,
)
from tests.unit.documents.support import judged, rule_settings, side_of

SENTENCE = "The mill now reads cards, so you never type a sum twice."
JUMP = "- Nextcloud: 31.0.2 → 32.0.1"
DETAILS = f"{ARCHIVE}/details/2.0.0.md"
FULL = f"https://github.com/ada/engine/blob/v2.0.0/{DETAILS}"
GROUPS = rule_settings("convention.changelog-group-order")["groups"]


def row_of(entry: str, line: str) -> int:
    return entry.splitlines().index(line) + 1


def test_a_complete_entry_passes_every_rule(tmp_path):
    side = side_of(tmp_path, {PAGE: changelog(ENTRY), START: "from: 2.0.0\n"})
    assert [(name, found) for name in BUILTINS for found in judged(f"convention.{name}", side)] == []


def test_an_entry_with_every_group_in_order_passes(tmp_path):
    entry = f"{SENTENCE}\n\n" + "".join(f"{group}:\n\n{JUMP if 'jumps' in group else '- [Ada](https://ada.example.org)'}\n\n" for group in GROUPS)
    side = side_of(tmp_path, {PAGE: changelog(entry), START: "from: 2.0.0\n"})
    assert [name for name in BUILTINS if judged(f"convention.{name}", side)] == []


@pytest.mark.parametrize(
    ("opening", "line"),
    [
        (SENTENCE, None),
        ("The mill reads cards, e.g. those of v1.2.\nIt never stops", 1),
        ("The mill reads cards of v1.2, e.g. the\nold ones", None),
        ("**The mill reads cards.**\n\nMore on that below. And more.", None),
        ("The mill reads cards. It never stops.", 1),
        ("![](docs/mill.png)", 1),
        ("- The mill reads cards", 0),
        ("", 0),
    ],
    ids=["one", "two-lines", "abbreviation", "second-paragraph", "two", "picture", "list", "none"],
)
def test_an_entry_starts_with_one_sentence(tmp_path, opening, line):
    assert entry_hits(tmp_path, "sentence", ENTRY.replace(SENTENCE, opening)) == ([] if line is None else [(line, "2.0.0")])


@pytest.mark.parametrize(
    ("label", "value"),
    [
        ("✨ Added:", None),
        ("Added:", "✨ Added:"),
        ("🎁 Added:", "✨ Added:"),
        ("**✨ Added:**", "✨ Added:"),
        ("### ✨ Added", "✨ Added:"),
        ("### Added", "✨ Added:"),
        ("✨ added:", "✨ Added:"),
    ],
)
def test_a_group_has_a_known_name_its_emoji_and_a_colon(tmp_path, label, value):
    entry = ENTRY.replace("✨ Added:", label)
    assert entry_hits(tmp_path, "group-form", entry) == ([] if value is None else [(row_of(entry, label), value)])


@pytest.mark.parametrize("label", ["🎁 Gifts:", "Gifts:", "### Gifts"])
def test_an_unknown_group_is_reported_without_its_words(tmp_path, label):
    entry = ENTRY.replace("✨ Added:", label)
    assert entry_hits(tmp_path, "group-form", entry) == [(row_of(entry, label), None)]


def test_an_empty_unknown_group_is_reported_without_its_words(tmp_path):
    entry = ENTRY.replace("⚠️ Breaking:", "### Gifts").replace("- Cards of the old size are refused\n\n", "")
    assert entry_hits(tmp_path, "group-empty", entry) == [(row_of(entry, "### Gifts"), None)]


@pytest.mark.parametrize("label", ["✨ Added", "**Added**", "Added"])
def test_a_group_without_its_colon_is_reported(tmp_path, label):
    entry = ENTRY.replace("✨ Added:", label)
    assert entry_hits(tmp_path, "group-form", entry) == [(row_of(entry, label), "✨ Added:")]


def test_the_name_of_a_group_within_a_text_starts_none(tmp_path):
    entry = ENTRY.replace("\n  and the one behind it", "\n\nAdded\nby a wheel\n")
    assert entry_hits(tmp_path, "group-form", entry) == []


def test_an_emoji_counts_with_and_without_the_picture_mark(tmp_path):
    assert entry_hits(tmp_path, "group-form", ENTRY.replace("⚠️", "⚠")) == []


def test_a_sentence_with_a_colon_is_no_group(tmp_path):
    entry = ENTRY.replace("- Store: keeps a sum", "- Store: keeps these:\n  - sums\n  - cards").replace(SENTENCE, "The mill reads:\ncards and tables.")
    assert entry_hits(tmp_path, "group-form", entry) == []


def test_a_doubled_group_is_reported_at_the_second_one(tmp_path):
    entry = ENTRY.replace("📦 Version jumps:", "✨ Added:\n\n- Bell: rings\n\n📦 Version jumps:")
    last = len(entry.splitlines()) - entry.splitlines()[::-1].index("✨ Added:")
    assert entry_hits(tmp_path, "group-doubled", ENTRY) == []
    assert entry_hits(tmp_path, "group-doubled", entry) == [(last, "Added")]


def test_an_empty_group_is_reported(tmp_path):
    entry = ENTRY.replace("- Cards of the old size are refused\n\n", "")
    assert entry_hits(tmp_path, "group-empty", ENTRY) == []
    assert entry_hits(tmp_path, "group-empty", entry) == [(row_of(entry, "⚠️ Breaking:"), "Breaking")]


def test_a_group_out_of_order_is_reported(tmp_path):
    entry = ENTRY.replace("📦 Version jumps:", "🐛 Fixed:\n\n- Bell: rings\n\n🔧 Changed:\n\n- Bell: is louder\n\n📦 Version jumps:")
    assert entry_hits(tmp_path, "group-order", ENTRY) == []
    assert entry_hits(tmp_path, "group-order", entry) == [(row_of(entry, "🔧 Changed:"), "Changed")]


@pytest.mark.parametrize(("points", "expected"), [(25, []), (26, [(0, 26)])])
def test_an_entry_holds_at_most_25_points(tmp_path, points, expected):
    others = 3
    more = "".join(f"- Wheel {number}: turns\n  - and turns back\n" for number in range(points - others))
    jumps = "".join(f"- Role{number}: 1.0 → 1.1\n" for number in range(30))
    people = "".join(f"- [Ada {number}](https://ada.example.org/{number})\n" for number in range(30))
    entry = ENTRY.replace("- Store: keeps a sum\n", f"- Store: keeps a sum\n{more}").replace(f"{JUMP}\n", jumps) + people
    assert entry_hits(tmp_path, "points", entry) == expected


@pytest.mark.parametrize(
    ("jump", "named"),
    [
        (JUMP, True),
        ("- web-app-nextcloud 31.0.2 -> 32.0.1", True),
        ("- **Nextcloud**: `31.0.2` → `32.0.1` (PHP 8.4)", True),
        ("- `web-app-nextcloud` 31.0.2 → 32.0.1", True),
        ("- `web-app-nextcloud`: 31.0.2 → 32.0.1", True),
        ("- [Nextcloud](https://nextcloud.example.org): from 31.0.2 to 32.0.1", True),
        ("- Nextcloud: latest → 32.0.1", True),
        ("- Nextcloud: 32.0.1", False),
        ("- 31.0.2 → 32.0.1", False),
        ("- Nextcloud → 32.0.1", False),
        ("- Nextcloud: 31.0.2 →", False),
        ("- Nextcloud: updated to 32.0.1", False),
        ("- Update Nextcloud to 32.0.1", False),
        ("- Nextcloud moves to 32", False),
        ("- *web-app-nextcloud*: latest to v32.0.1", True),
        ("- Postgres: bookworm → 17.2", True),
        ("- See the list of all version jumps", False),
        ("See https://example.org/jumps", False),
    ],
)
def test_a_version_jump_names_a_role_and_two_versions(tmp_path, jump, named):
    entry = ENTRY.replace(JUMP, jump)
    assert entry_hits(tmp_path, "jump", entry) == ([] if named else [(row_of(entry, jump), None)])


@pytest.mark.parametrize(
    ("link", "linked"),
    [
        (f"All points: {FULL}", True),
        (f"[All points]({FULL}#top)", True),
        (f"[All points][all]\n\n[all]: {FULL}", True),
        (f"All points: {FULL.replace('/engine/', '/loom/')}", False),
        (f"All points: https://github.com/ada/engine/tree/main/{ARCHIVE}, file 2.0.0.md", True),
        (f"All points: https://github.com/ada/engine/tree/main/{ARCHIVE}, file `2.0.0.md`", True),
        (f"[All points]({DETAILS})", False),
        (f"All points: https://github.com/ada/engine/tree/main/{ARCHIVE}", False),
        ("All points are on a page of their own", False),
    ],
)
def test_an_entry_links_its_page_with_all_points(tmp_path, link, linked):
    entry = f"{ENTRY}\n{link}\n"
    pages = {DETAILS: "# All points of 2.0.0\n"}
    assert entry_hits(tmp_path / "with", "details-link", entry, pages) == ([] if linked else [(0, "2.0.0.md")])
    assert entry_hits(tmp_path / "without", "details-link", entry) == []


@pytest.mark.parametrize("link", [f"All points: {FULL}", f"[All points]({DETAILS})", f"[All points][all]\n\n[all]: {FULL}"])
def test_a_link_to_a_page_that_is_missing_is_reported(tmp_path, link):
    entry = f"{ENTRY}\n{link}\n"
    assert entry_hits(tmp_path / "with", "details-lost", entry, {DETAILS: "# All\n"}) == []
    assert entry_hits(tmp_path / "without", "details-lost", entry) == [(row_of(entry, link.partition("\n")[0]), "2.0.0.md")]


def test_a_link_to_one_of_two_pages_of_a_release_is_enough(tmp_path):
    entry = f"{ENTRY}\nAll points: {FULL}\n"
    pages = {DETAILS: "# All\n", DETAILS.replace("2.0.0", "2.0.0-rc1"): "# All of the trial\n"}
    assert entry_hits(tmp_path / "linked", "details-link", entry, pages) == []
    assert entry_hits(tmp_path / "unlinked", "details-link", ENTRY, pages) == [(0, "2.0.0.md")]


def test_a_page_of_another_repository_is_not_looked_for(tmp_path):
    entry = f"{ENTRY}\nSee {FULL.replace('/engine/', '/loom/')}\n"
    assert entry_hits(tmp_path, "details-lost", entry) == []


def test_an_entry_names_who_made_it(tmp_path):
    entry = ENTRY[: ENTRY.index("👥")]
    assert entry_hits(tmp_path, "people", ENTRY) == []
    assert entry_hits(tmp_path, "people", entry) == [(0, "2.0.0")]


@pytest.mark.parametrize(
    ("person", "linked"),
    [
        ("- [Charles Babbage](https://babbage.example.org)", True),
        ("- [@babbage](https://github.com/babbage): cards", True),
        ("- [Charles Babbage][charles]", True),
        ("- Charles Babbage", False),
        ("- [Charles Babbage](http://babbage.example.org)", False),
        ("- [Charles Babbage](docs/babbage.md)", False),
        ("- [](https://babbage.example.org)", False),
    ],
)
def test_a_contributor_has_a_link(tmp_path, person, linked):
    entry = f"{ENTRY}{person}\n\n[charles]: https://babbage.example.org\n"
    assert entry_hits(tmp_path, "person-link", entry) == ([] if linked else [(row_of(entry, person), None)])
