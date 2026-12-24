import pytest

from quality import QualityError
from quality.adapters.builtin import run_builtin
from quality.declared.defaults import text_reads
from tests.unit.deep.support import bound_of, snapshot_of
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

RULE = "clean.default-value"
SETTINGS = ".quality/defaults.yml"
EVERY_NAME = "strict:\n  - paths: ['/app/']\n"
OWN_NAMES = "strict:\n  - paths: ['/app/']\n    names: ['OWN_*']\n"
KINDS = {"Dockerfile": "dockerfile", "a.py": "python", "a.sh": "shell", "compose.yml": "yaml", "a.env.j2": "jinja"}
KEYWORDS = '\N{ZERO WIDTH NO-BREAK SPACE}getenv("A", default="")\ne.get("B", default=None)\ne.get("C", default="1")\ne.get(name="D", default="")\ngetenv(default="", key="E")\ne.get("F", key="")\n'
QUOTES = "a: \"x ${A:-\\\"\\\"}\"\nb: 'x ${B:-''''}'\nc: \"a # ${C:-}\"\nd: 'a' # ${D:-}\n"


def rows(root, settings: str, path: str, text: str) -> list:
    snapshot = snapshot_of(root, {SETTINGS: settings, path: text})
    item = bound_of(RULE, "builtin", {path: KINDS[path.rpartition("/")[2]]})
    return [hit.line for hit in run_builtin(item, snapshot, {})]


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        ("Dockerfile", 'ARG A=\nARG B=""\n arg C=False \nARG D\nARG E=1\n# ARG F=\nRUN x ${G:-}\nARG H I=\nRUN x J= y\n', [1, 2, 3, 7, 8]),
        ("compose.yml", "a: ${A:-}\nb: \"${B-''}\"\nc: ${C:-null} ${D:={}}\nd: ${E} ${F:?set F} ${G:-1}\ne: 1 # ${H:-}\n", [1, 2, 3]),
        ("compose.yml", QUOTES, [1, 2, 3]),
        ("a.env.j2", "A=${A-[]}\nB=${B:-x}\nC=x#${C:-}\n  # was D=${D:-}\n", [1, 3]),
        ("a.sh", 'echo "${A:-}" "${B-}"\n: "${C:=}"\necho "${D=}"\necho ${E:-""} ${F:-false}\n', [2, 3, 4]),
        ("a.py", 'e.get("A", "")\nos.getenv("B", None)\ne.get("C", False)\nd.e.get(\n    "D", dict()\n)\ngetenv("E", [])\n', [1, 2, 3, 4, 7]),
        ("a.py", KEYWORDS, [1, 2, 5]),
        ("a.py", 'e.get("A")\ne.get("B", "1")\ne.get("C", 0)\ne.get(D, "")\ne.pop("E", "")\ne.get("F", list(g))\n"${G:-}"\n', []),
        ("a.py", "def broken(:\n", []),
    ],
    ids=["dockerfile", "compose", "compose-quotes", "template", "shell", "python", "python-keyword", "python-other", "python-broken"],
)
def test_an_empty_default_counts_where_the_repository_is_strict(tmp_path, name, text, expected):
    assert rows(tmp_path / "strict", EVERY_NAME, f"app/{name}", text) == expected
    assert rows(tmp_path / "outside", EVERY_NAME, f"other/{name}", text) == []


def test_a_file_in_utf_16_is_read_too(tmp_path):
    snapshot = snapshot_of(tmp_path, {SETTINGS: EVERY_NAME, "app/compose.yml": ""})
    (tmp_path / "app/compose.yml").write_text("a: 1\r\nb: ${B:-}\r\n", encoding="utf-16", newline="")
    assert [hit.line for hit in run_builtin(bound_of(RULE, "builtin", {"app/compose.yml": "yaml"}), snapshot, {})] == [2]


@pytest.mark.parametrize(
    ("name", "text"),
    [("a.py", 'e.get("OTHER", "")\ne.get("OWN_A", "")\n'), ("compose.yml", "a: ${NOT_OWN_A:-}\nb: ${OWN_A:-}\n"), ("Dockerfile", "ARG OWN=\nARG OWN_A=\n")],
)
def test_a_scope_with_names_holds_no_other_variable(tmp_path, name, text):
    assert rows(tmp_path, OWN_NAMES, f"app/{name}", text) == [2]


def test_a_file_in_two_scopes_takes_the_names_of_both(tmp_path):
    settings = f"{OWN_NAMES}  - paths: ['*.py']\n    names: [OTHER]\n"
    assert rows(tmp_path, settings, "app/a.py", 'e.get("OTHER", "")\ne.get("OWN_A", "")\ne.get("LAST", "")\n') == [1, 2]


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ("lax: []\n", "unknown keys"),
        ("", "strict must list at least one entry with paths"),
        ("strict: [app]\n", "strict must list at least one entry with paths"),
        ("strict:\n  - names: [A]\n", "paths of an entry of strict must list at least one glob"),
        ("strict:\n  - paths: app\n", "paths of an entry of strict must list at least one glob"),
        ("strict:\n  - paths: [app]\n    names: []\n", "names of an entry of strict must list at least one glob"),
        ("strict:\n  - paths: [app]\n    kinds: [shell]\n", "unknown keys"),
        ("strict: [\n", "not valid YAML"),
        (f"strict:\n  - paths: [{'a, ' * 500}b]\n    names: [{'C, ' * 499}D]\n", "strict lists 1001 globs"),
        ("strict:\n  - &one {paths: [app]}\n" + "  - *one\n" * 1000, "more than 2000 keys and values, each alias counted"),
    ],
)
def test_malformed_settings_stop_the_check(tmp_path, settings, message):
    with pytest.raises(QualityError, match=message):
        rows(tmp_path, settings, "app/a.py", "x = 1\n")


def test_an_expansion_that_never_closes_takes_linear_time():
    def read(line: str) -> None:
        assert text_reads(line.encode(), {}, frozenset({"yaml"})) == []

    assert min(slowdowns(read, 20_000, lambda size: "a: ${A:-" + " " * size)) < SLOWDOWN_LIMIT
