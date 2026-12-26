import pytest
import yaml
from yaml.constructor import BaseConstructor

from quality import QualityError
from quality.architecture import contract
from quality.declared import reader, refuse_unfit
from quality.declared.reader import (
    DIRECTIVES,
    FILE_BYTES,
    FILE_VALUES,
    KEY_CHARACTERS,
    MAP_ENTRIES,
    WAIVER_VALUES,
    loaded,
)
from quality.export.command import scanning_of
from quality.ignorefile import IGNORE_FILE, entry_lines, parse
from quality.scanning import SCANNING_FILE
from quality.yamltree import DEEPEST, TooLarge
from tests.unit.settings.support import DATA, READERS, Held

PATH = "settings.yml"
BOTH = pytest.mark.parametrize("repeats", [False, True], ids=["unique keys", "last wins"])


def keys(count: int, name: str) -> bytes:
    return b"".join(b"  %s%d: 1\n" % (name.encode(), number) for number in range(count))


def refused(content: bytes, repeats: bool) -> str:
    with pytest.raises(QualityError) as error:
        loaded(content, PATH, repeats)
    return str(error.value)


@BOTH
def test_a_file_of_the_largest_size_is_read_and_one_byte_more_is_refused(repeats):
    content = b"a: 1\n#"
    content += b"x" * (FILE_BYTES - len(content))
    assert loaded(content, PATH, repeats) == {"a": 1}
    assert refused(content + b"x", repeats) == f"{PATH} holds more than {FILE_BYTES} bytes, the most a settings file may hold"


@BOTH
def test_a_map_of_the_most_entries_is_read_and_one_more_is_refused(repeats):
    assert len(loaded(b"a:\n" + keys(MAP_ENTRIES, "k"), PATH, repeats)["a"]) == MAP_ENTRIES
    assert refused(b"a:\n" + keys(MAP_ENTRIES + 1, "k"), repeats).startswith(f"{PATH} line 2: a mapping holds {MAP_ENTRIES + 1} entries")


@BOTH
def test_an_entry_a_merge_key_brings_in_counts(repeats):
    content = b"a: &a\n" + keys(MAP_ENTRIES // 2, "k") + b"b:\n  <<: *a\n" + keys(MAP_ENTRIES // 2, "l")
    assert len(loaded(content, PATH, repeats)["b"]) == MAP_ENTRIES
    assert f"a mapping holds {MAP_ENTRIES + 1} entries" in refused(content + b"  m: 1\n", repeats)


@BOTH
def test_a_merged_entry_the_map_sets_itself_counts_once(repeats):
    named, again = 400, MAP_ENTRIES - 400 + 1
    content = b"a: &a\n" + keys(named, "k") + b"b:\n  <<: *a\n" + keys(again, "k")
    assert len(loaded(content, PATH, repeats)["b"]) == named


@BOTH
def test_the_most_values_are_read_and_one_more_is_refused(repeats):
    listed = b"[" + b"a," * (FILE_VALUES - 1) + b"]"
    assert len(loaded(listed, PATH, repeats)) == FILE_VALUES - 1
    assert refused(b"[a," + listed[1:], repeats) == f"{PATH} line 1: the file holds more than {FILE_VALUES} keys and values, each alias counted as all it names"


@BOTH
def test_an_alias_counts_as_all_it_names(repeats):
    named = 99
    aliases = FILE_VALUES // (named + 1) - 1
    content = b"- &a [" + b"x," * named + b"]\n" + b"- *a\n" * aliases
    assert refused(content, repeats).endswith("each alias counted as all it names")
    assert len(loaded(content.removesuffix(b"- *a\n"), PATH, repeats)) == aliases


@BOTH
def test_the_most_characters_are_read_and_one_more_is_refused(repeats):
    named, aliases = 1000, FILE_BYTES // 1000 - 1
    content = b"- &a " + b"x" * named + b"\n" + b"- *a\n" * aliases + b"- "
    left = FILE_BYTES - named * (aliases + 1)
    assert len(loaded(content + b"y" * left, PATH, repeats)) == aliases + 2
    assert refused(content + b"y" * (left + 1), repeats).endswith(f"the file holds more than {FILE_BYTES} characters, each alias counted as all it names")


@BOTH
def test_a_tag_counts_at_its_full_length(repeats):
    content = b"%TAG !a! tag:" + b"x" * 1000 + b"\n---\n" + b"- !a!x b\n" * (FILE_BYTES // 1000)
    assert refused(content, repeats).endswith(f"the file holds more than {FILE_BYTES} characters, each alias counted as all it names")


@pytest.mark.parametrize("line_break", ["\n", "\r\n", "\r", "\x85", "\u2028"], ids=["LF", "CRLF", "CR", "NEL", "LS"])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-16-be"])
def test_the_most_directives_are_read_and_one_more_is_refused(encoding, line_break):
    mark = "\ufeff" if encoding == "utf-16-be" else ""
    written = [f"%TAG !a{number}! tag:" for number in range(DIRECTIVES + 1)]
    most, more = ((mark + line_break.join([*lines, "---", "a: 1", ""])).encode(encoding) for lines in (written[1:], written))
    assert loaded(most, PATH, repeats=False) == {"a": 1}
    assert refused(more, False) == f"{PATH} holds more than {DIRECTIVES} YAML directives, lines that start with %, the most a settings file may hold"


@BOTH
def test_a_line_of_a_text_that_starts_like_a_directive_is_none(repeats):
    text = b"a: 'b" + b"\n%c" * (DIRECTIVES + 1) + b"'\n"
    assert loaded(text, PATH, repeats) == {"a": "b" + " %c" * (DIRECTIVES + 1)}


@pytest.mark.parametrize("closed", [0, 2 * DEEPEST], ids=["opened", "closed before"])
@pytest.mark.parametrize("bracket", [b"[", b"{"], ids=["sequence", "mapping"])
def test_the_scan_for_directives_stops_at_the_deepest_level(bracket, closed, monkeypatch):
    drawn, scan = [], yaml.scan
    monkeypatch.setattr(reader.yaml, "scan", lambda *given, **named: (drawn.append(token) or token for token in scan(*given, **named)))
    text = b"a: 'b" + b"\n%c" * (DIRECTIVES + 1) + b"'\nb: "
    with pytest.raises(TooLarge):
        loaded(text + b"]" * closed + bracket * 100 * DEEPEST, PATH, repeats=False)
    assert len(drawn) < closed + 2 * DEEPEST


@BOTH
@pytest.mark.parametrize(("name", "start", "end"), [("key", b"? k", b"\n: 1\n"), ("number", b"a: 0b", b"\n"), ("number", b"a: 1.", b"\n")])
def test_the_longest_key_and_number_are_read_and_a_longer_one_is_refused(name, start, end, repeats):
    written = start + b"1" * (KEY_CHARACTERS - len(start.split()[-1]))
    assert loaded(written + end, PATH, repeats)
    assert f": a {name} of {KEY_CHARACTERS + 1} characters" in refused(written + b"1" + end, repeats)


@BOTH
def test_a_map_over_the_limit_is_refused_before_anything_is_built(repeats, monkeypatch):
    built = []
    monkeypatch.setattr(BaseConstructor, "construct_object", lambda _self, node, **_options: built.append(node))
    assert f"a mapping holds {MAP_ENTRIES + 1} entries" in refused(b"a:\n" + keys(MAP_ENTRIES + 1, "k"), repeats)
    assert built == []


@BOTH
def test_the_slow_reader_stops_at_the_limit(repeats, monkeypatch):
    read = []
    get_event = yaml.SafeLoader.get_event
    monkeypatch.setattr(yaml.SafeLoader, "get_event", lambda self: (read.append(self), get_event(self))[1])
    assert f"more than {FILE_VALUES} keys and values" in refused(b"a:\n  command: |\n    \techo\nb: [" + b"a," * 10 * FILE_VALUES + b"]", repeats)
    assert len(read) < FILE_VALUES + 10


@pytest.mark.parametrize("path", READERS)
def test_every_settings_file_is_held_to_the_limits(path, monkeypatch):
    monkeypatch.setattr(reader, "FILE_BYTES", 3)
    with pytest.raises(QualityError, match=f"^{path} holds more than 3 bytes"):
        READERS[path](b"{ }\n")


def test_the_lines_of_a_waiver_file_over_a_limit_are_not_read():
    entry = b"- {rule: clean.clones, reason: x}\n"
    assert entry_lines(entry * 2) == [("clean.clones", 1), ("clean.clones", 2)]
    assert entry_lines(entry + b"#" * FILE_BYTES) == []


def test_the_most_values_of_a_waiver_file_are_read():
    assert len(loaded(b"[" + b"a," * (WAIVER_VALUES - 1) + b"]", IGNORE_FILE, repeats=True)) == WAIVER_VALUES - 1


def test_the_export_refuses_a_file_over_the_size_and_reads_the_largest(tmp_path):
    path = tmp_path / SCANNING_FILE
    path.parent.mkdir()
    path.write_bytes(b"docstring_style: google\n#".ljust(FILE_BYTES, b"x"))
    assert scanning_of(tmp_path).docstring_style == "google"
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(QualityError, match=f"^{SCANNING_FILE} holds more than {FILE_BYTES} bytes"):
        scanning_of(tmp_path)


@pytest.mark.parametrize("path", READERS)
def test_a_file_over_a_limit_is_refused_before_any_tool_runs(path):
    with pytest.raises(QualityError, match=f"^{path} line 2: a mapping holds {MAP_ENTRIES + 1} entries"):
        refuse_unfit(Held(path, b"a:\n" + keys(MAP_ENTRIES + 1, "k")))


def test_the_files_below_the_folder_are_held_to_the_size_together():
    snapshot = Held(contract.PATH, b"#" * (FILE_BYTES // 2))
    snapshot.files = dict.fromkeys([contract.PATH, IGNORE_FILE, SCANNING_FILE])
    refuse_unfit(snapshot)
    snapshot.content += b"#"
    with pytest.raises(QualityError, match=f"^the .yml files below .quality/ hold more than {FILE_BYTES} bytes together"):
        refuse_unfit(snapshot)


def test_a_file_no_snapshot_holds_is_refused_before_any_tool_runs():
    snapshot = Held(contract.PATH, b"")
    snapshot.files, snapshot.unchecked = {}, [contract.PATH]
    with pytest.raises(QualityError, match=f"^{contract.PATH} must be a regular file under the size limit$"):
        refuse_unfit(snapshot)


@pytest.mark.parametrize("path", READERS)
def test_a_file_wrong_in_another_way_is_left_to_its_reader(path):
    refuse_unfit(Held(path, b"a: ["))
    refuse_unfit(Held(path, b"a: 1\na: 1\n"))


@pytest.mark.parametrize("path", ["config.yml", ".quality/notes.txt"])
def test_a_file_that_is_no_settings_file_is_not_judged(path):
    refuse_unfit(Held(path, b"a:\n" + keys(MAP_ENTRIES + 1, "k")))


def test_a_waiver_file_may_hold_all_the_waivers_and_paths_the_catalogue_allows():
    entries, globs = DATA.limit("waiver_entries_max"), DATA.limit("waiver_globs_max")
    entry = b"- {rule: clean.clones, reason: why, paths: [" + b"a," * (globs // entries) + b"]}\n"
    assert len(parse(entry * entries, DATA)) == entries
    with pytest.raises(QualityError, match=f"more than {WAIVER_VALUES} keys and values"):
        parse(b"- [" + b"a," * WAIVER_VALUES + b"]\n", DATA)
