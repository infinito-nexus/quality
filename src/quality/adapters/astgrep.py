import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from quality import QualityError
from quality.adapters import nesting, phpmode
from quality.adapters.base import Command, all_files, thread_args
from quality.adapters.textfacts import CANDIDATE, FACT, fact_of, traceable
from quality.adapters.textjudge import over_built, prepared, proven_hits, suspected
from quality.declared import content
from quality.directives import Directives
from quality.gate import code_hit
from quality.ruledata import (
    COMMENTS,
    NOCHECK_NAMES,
    PLACEHOLDERS,
    RULE_DIR,
    filled,
    read_yaml,
    require,
)
from quality.suppress import (
    COMMENTS_FILE,
    DECLARATION_FILE,
    DIRECTIVES,
    PATTERN_STEPS,
    PRAGMAS_ALLOWED,
    declaration,
    declared_regexes,
    language_patterns,
    waived_row,
    with_declaration,
)
from quality.suppress import refuse as refuse_key

CONFIG_NAME = "sgconfig.yml"
SHARED_FILE = "shared.yml"
RULE_SEPARATOR = "/"
INCOMPLETE = "coding.parse-incomplete"
DEEP = f"{INCOMPLETE}/deep"
NOCHECK_ABOVE = "nocheck_above"
IGNORE_SOURCES = ("hidden", "dot", "exclude", "global", "parent", "vcs")
FLAGS = [
    "--json=stream",
    "--include-metadata",
    "--color",
    "never",
    "--custom-languages",
    "ignore",
    *[flag for source in IGNORE_SOURCES for flag in ("--no-ignore", source)],
]
REGEXES = "regexes"
REFUSED = "invalid regex matcher"
REGEX_ERROR = re.compile(r"regex parse error:\n {4}(?P<regex>[^\n]*)\n {4}(?P<before> *)\^[^\n]*\nerror: (?P<reason>[^\n]*)")
HOSTS = {"php": phpmode.unhosted}
POSITIONAL = "@positional"


@dataclass(frozen=True, eq=False)
class Scan(Command):
    """
    Args:
        directives: The language's directives a tool reads only at one place.
            They stay here, since ast-grep repeats a rule's metadata in every
            match.
    """

    directives: Directives = field(kw_only=True)

    def kept(self, path: str, data: bytes, snapshot) -> bytes:
        return b"" if path in snapshot.deep else data


def language_of(item) -> str:
    return require(item.binding.settings, "language", f"enforcer of {item.binding.rule.id}")


def commands(bound: list, settings: dict, empty_file: Path) -> list:
    """
    Args:
        bound: Rules with their files, one binding per language.
        settings: The tool's entry in tools.yml, its rule_dir already absolute
            and the comment patterns under `placeholders`.
        empty_file: File in the run's scratch directory; each language's
            composed rule file is written beside it.

    Returns:
        Two commands per language, run in a work directory that `operands`
        fills. The first names the files nested too deep, which the second
        leaves out.
    """
    rule_dir = Path(require(settings, RULE_DIR, "tools.yml ast-grep"))
    per_language = {}
    for item in bound:
        per_language.setdefault(language_of(item), []).append(item)
    found = []
    for language, items in sorted(per_language.items()):
        wanted = {item.binding.rule.id for item in items} | {INCOMPLETE}
        documents = [doc for doc in composed(rule_dir, language, settings) if prefix(doc["id"]) in wanted]
        flags = [*FLAGS, *thread_args(settings, "--threads"), "--"]
        argv = arguments([doc for doc in documents if fact(doc["id"]) in ("", CANDIDATE)], empty_file.with_name(f"ast-grep-{language}.yml"), flags)
        facts = arguments([doc for doc in documents if fact(doc["id"])], empty_file.with_name(f"ast-grep-{language}-facts.yml"), flags)
        comments = require(settings, COMMENTS, "tools.yml ast-grep")
        positional = language_patterns(comments, require(settings, NOCHECK_NAMES, "tools.yml ast-grep"), language)[POSITIONAL]
        directives = Directives(positional, comments)
        nested = require(require(read_yaml(rule_dir / SHARED_FILE), "languages", SHARED_FILE), language, f"{SHARED_FILE} languages")
        depth = arguments([nesting.document(DEEP, language, nested)], empty_file.with_name(f"ast-grep-{language}-depth.yml"), flags)
        found.append(nesting.Depth(depth, all_files(items), items, levels=nested["levels"]))
        found.append(Scan(argv, all_files(items), items, regexes=settings.get(REGEXES, ()), directives=directives, second=facts))
    return found


def fact(rule_id: str) -> str:
    return rule_id.partition(FACT)[2]


def arguments(documents: list, target: Path, flags: list) -> list:
    """
    Args:
        documents: The rule documents of one run.
        target: The file they are written to.
        flags: Arguments behind the rule file.

    Returns:
        The arguments of the run.
    """
    target.write_text("\n---\n".join(json.dumps(doc) for doc in documents), encoding="utf-8")
    return ["scan", "--config", CONFIG_NAME, "--rule", str(target), *flags]


def refuse(result, _settings: dict, command: Command) -> None:
    """
    Args:
        result: The finished run.
        command: The command that ran.

    Raises:
        QualityError: ast-grep refused a regex the target declares, since
            Rust's regex crate does not compile it; the message names the
            key.
    """
    said = result.stderr.decode("utf-8", "replace")
    if command.regexes and REFUSED in said:
        error = REGEX_ERROR.search(said)
        composed_regex, before, reason = error.group("regex", "before", "reason") if error else ("", "", "it names no place")
        refuse_key(key_at(command.regexes, composed_regex, len(before)), f"holds a regex Rust's regex crate refuses: {reason}")


def key_at(regexes: tuple, composed_regex: str, place: int) -> str:
    """
    Args:
        regexes: Key and text of each declared regex.
        composed_regex: The pattern that holds them.
        place: Index in it.

    Returns:
        The key of the longest declared regex that spans the place, or both
        keys of the file where none does.
    """
    spanning = []
    for key, regex in regexes:
        start = composed_regex.rfind(regex, 0, place + len(regex))
        if 0 <= start <= place < start + len(regex):
            spanning.append((len(regex), key))
    return max(spanning)[1] if spanning else f"{DIRECTIVES} or {PRAGMAS_ALLOWED}"


def declared(settings: dict, snapshot) -> dict:
    """
    Args:
        settings: The tool's entry in tools.yml with comments.yml.
        snapshot: Snapshot under check.

    Returns:
        The settings with the snapshot's .quality/comments.yml merged into
        comments.yml and its regexes beside it, unchanged when the snapshot
        has none.
    """
    data = content(snapshot, DECLARATION_FILE)
    if data is None:
        return settings
    shared = read_yaml(Path(require(settings, RULE_DIR, "tools.yml ast-grep")) / SHARED_FILE)
    languages = set(require(shared, "languages", SHARED_FILE))
    comments = require(settings, COMMENTS, "tools.yml ast-grep")
    found = declaration(data, languages, require(comments, PATTERN_STEPS, COMMENTS_FILE))
    return {**settings, COMMENTS: with_declaration(comments, found), REGEXES: declared_regexes(found)}


def prefix(rule_id: str) -> str:
    return rule_id.split(RULE_SEPARATOR, 1)[0]


def rule_file(rule_dir: Path, language: str) -> Path:
    found = sorted(rule_dir.glob(f"*/{language}.yml"))
    if len(found) != 1:
        raise QualityError(f"rule data: ast-grep needs exactly one {language}.yml under {rule_dir.name}")
    return found[0]


def composed(rule_dir: Path, language: str, settings: dict) -> list:
    """
    Args:
        rule_dir: Directory of the ast-grep rule files.
        language: ast-grep language name.
        settings: The tool's entry in tools.yml with the comment patterns,
            comments.yml and the nocheck names.

    Returns:
        The language file's documents, then every document of the shared.yml
        beside it, where one stands, and of the one for all languages that
        lists the language or lists none, filled with the comment patterns, the
        directives this language's tools read, and the language's comment
        kinds, root kind and legitimately empty kinds.
    """
    shared = read_yaml(rule_dir / SHARED_FILE)
    facts = require(require(shared, "languages", SHARED_FILE), language, f"{SHARED_FILE} languages")
    comments = require(settings, COMMENTS, "tools.yml ast-grep")
    names = require(settings, NOCHECK_NAMES, "tools.yml ast-grep")
    fill = {
        **require(settings, PLACEHOLDERS, "tools.yml ast-grep"),
        **language_patterns(comments, names, language),
        POSITIONAL: True,
        "@comment": [{"kind": kind} for kind in require(facts, "comments", f"{SHARED_FILE} {language}")],
        "@root": require(facts, "root", f"{SHARED_FILE} {language}"),
        "@empty": [{"kind": kind} for kind in require(facts, "empty", f"{SHARED_FILE} {language}")],
    }
    path = rule_file(rule_dir, language)
    beside = path.with_name(SHARED_FILE)
    common = [*(require(read_yaml(beside), "documents", str(beside)) if beside.is_file() else ()), *require(shared, "documents", SHARED_FILE)]
    try:
        own = list(yaml.safe_load_all(path.read_bytes()))
    except yaml.YAMLError:
        raise QualityError(f"rule data: ast-grep {language}.yml is not valid YAML") from None
    return own + [
        {**{key: value for key, value in filled(doc, fill).items() if key != "languages"}, "language": language}
        for doc in common
        if "languages" not in doc or language in doc["languages"]
    ]


def operands(command: Command, snapshot, work: Path) -> list:
    """
    Args:
        command: One chunk of a language's command.
        snapshot: Snapshot holding its files.
        work: Empty working directory of the run, removed afterwards.

    Returns:
        The copies ast-grep scans, named by their index in the chunk. The
        configuration maps every name to the language. A language
        ast-grep parses without its host, PHP without its HTML, gets its
        host blanked first. A file nested too deep is empty, and so is one
        too short for that where only the depth counts.
    """
    language = language_of(command.bound[0])
    (work / CONFIG_NAME).write_text(json.dumps({"languageGlobs": {language: ["*"]}}), encoding="utf-8")
    copies = [str(index) for index in range(len(command.files))]
    for copy, path in zip(copies, command.files):
        data = command.kept(path, prepared(snapshot.data(path)), snapshot)
        (work / copy).write_bytes(HOSTS[language](data) if language in HOSTS else data)
    return copies


def owners(items: list) -> dict:
    """
    Args:
        items: The bindings of one command.

    Returns:
        Per rule its catalogue entry with its files, less a binding that only
        looks at the depth, whose language another tool reads for mistakes.
    """
    found = {}
    for item in items:
        if item.binding.settings.get("depth_only"):
            continue
        found.setdefault(item.binding.rule.id, (item.binding.rule, set()))[1].update(item.files)
    return found


def decodes(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def bound_node(match: dict, name: str) -> dict | None:
    return match.get("metaVariables", {}).get("single", {}).get(name)


def first_line(node: dict) -> int:
    return node["range"]["start"]["line"] + 1


def reported_rows(match: dict) -> list:
    """
    Args:
        match: One ast-grep match.

    Returns:
        The line of a bound `$AT`, else the match's first line. A rule whose
        metadata names a `rows` pattern reports instead the line of every
        match of it in the matched text, none when it does not match. An
        unreadable region reports every line from there to the end of the
        region, or for a missing node to the end of the top-level item `$TOP`
        that holds it.
    """
    at = bound_node(match, "AT")
    first = first_line(at if at is not None else match)
    rows = match.get("metadata", {}).get("rows")
    if rows is not None:
        return pattern_rows(match["text"], rows, first)
    if prefix(match["ruleId"]) != INCOMPLETE:
        return [first]
    top = bound_node(match, "TOP")
    region = top if top is not None else match
    end = region["range"]["end"]
    last = end["line"] if end["column"] or end["line"] == region["range"]["start"]["line"] else end["line"] - 1
    return list(range(first, max(first, last + 1) + 1))


def pattern_rows(text: str, pattern: str, first: int) -> list:
    """
    Args:
        text: The text of one match.
        pattern: Regular expression for the parts of it to report.
        first: Line the text starts on.

    Returns:
        The line of every match of the pattern in the text, in order.
    """
    rows = set()
    line = first
    done = 0
    for found in re.finditer(pattern, text):
        line += text.count("\n", done, found.start())
        done = found.start()
        rows.add(line)
    return sorted(rows)


def broken(snapshot, path: str, above: dict, row: int) -> bool:
    """
    Args:
        snapshot: Snapshot holding the file.
        path: The file.
        above: The opening comment the match follows.
        row: First line of the match.

    Returns:
        True where the opener does not carry the match: code precedes the
        opener on its line, or a blank line lies between the two.
    """
    start = above["range"]["start"]
    if snapshot.indent(path, start["line"]) < start["column"]:
        return True
    return snapshot.next_blank(path, above["range"]["end"]["line"] + 1) < row - 1


def stands(match: dict, directives: Directives, snapshot, path: str, row: int) -> bool:
    """
    Args:
        match: One ast-grep match with its rule's metadata.
        directives: The language's directives a tool reads only at one place.
        snapshot: Snapshot holding the file.
        path: The file.
        row: Line the match reports.

    Returns:
        False where the rule's `unless` pattern matches the whole matched
        text, where the comment is a directive at the only place its tool
        reads it, where a rule that sets `unless_built` matched a test that
        reads a file its build made, or where a bound `$ABOVE` still carries
        the match.
    """
    metadata = match.get("metadata", {})
    if "unless" in metadata and re.fullmatch(metadata["unless"], match["text"]):
        return False
    if metadata.get("unless_built") and over_built(match, snapshot, path):
        return False
    start = match["range"]["start"]
    if metadata.get("positional") and directives.placed(match["text"], (start["line"], start["column"]), snapshot, path):
        return False
    above = bound_node(match, "ABOVE")
    return above is None or broken(snapshot, path, above, row)


def parse(stdout: bytes, command: Command, snapshot) -> list:
    """
    Args:
        stdout: ast-grep's JSON stream.
        command: The chunk that ran, its copies named by index.
        snapshot: Snapshot holding the files.

    Returns:
        The findings, on the lines reported_rows names, or waivable_rows()
        for a rule that takes its nocheck above the match. A file the parser
        could not read in full, or that is no UTF-8, is recorded in the
        snapshot's `unparsed` for every language; it is a finding only where
        coding.parse-incomplete binds the language. A candidate test is no
        finding yet: the facts of a second run over its file decide. The run
        that looks for files nested too deep records them in the snapshot's
        `deep`.
    """
    if isinstance(command, nesting.Depth):
        return nesting.refused(stdout, command, INCOMPLETE, snapshot)
    rules = owners(command.bound)
    hits = []
    facts = {}
    for line in stdout.splitlines():
        match = json.loads(line)
        rule, path = prefix(match["ruleId"]), command.files[int(match["file"])]
        if fact(match["ruleId"]):
            kind = fact(match["ruleId"])
            facts.setdefault((rule, path), {}).setdefault(kind, []).append(fact_of(kind, match, *reported_rows(match)))
        else:
            hits += hits_of(match, command, snapshot, path, rules.get(rule))
    snapshot.unparsed.update(path for path in command.files if not decodes(snapshot.data(path)))
    bound = [(*rules[name], path, found) for (name, path), found in facts.items()]
    return hits + decided([(rule, path, found) for rule, paths, path, found in bound if path in paths], command, snapshot, hits)


def decided(candidates: list, command: Command, snapshot, hits: list) -> list:
    """
    Args:
        candidates: Rule, path and facts of each test that may be none.
        command: The chunk that ran.
        snapshot: Snapshot holding the files.
        hits: The findings of the other rules.

    Returns:
        The findings the facts prove, or only note in the first run.
    """
    judge = proven_hits if command.rescan else suspected
    return [hit for rule, path, found in candidates for hit in judge(rule, path, found, snapshot, hits)]


def hits_of(match: dict, command: Command, snapshot, path: str, owner: tuple | None) -> list:
    """
    Args:
        match: One ast-grep match.
        command: The chunk that ran.
        snapshot: Snapshot holding the files.
        path: The file of the match.
        owner: The catalogue rule of the match with its files, None where
            the command runs none.

    Returns:
        Its findings, as parse() describes them.
    """
    rows = reported_rows(match)
    if prefix(match["ruleId"]) == INCOMPLETE:
        snapshot.unparsed.add(path)
    if owner is None or not rows or path not in owner[1] or not stands(match, command.directives, snapshot, path, rows[0]):
        return []
    return [code_hit(owner[0], path, row, match["ruleId"], snapshot) for row in waivable_rows(match, rows, snapshot, path, owner[0].id)]


def rescan(command: Command, snapshot) -> list:
    """
    Args:
        command: The chunk that ran.
        snapshot: Snapshot, whose `suspects` hold for each file the lines of
            the candidate tests without a finding.

    Returns:
        The files whose facts decide such a test.
    """
    return [path for path in command.files if not isinstance(command, nesting.Depth) and snapshot.suspects.get(path) and traceable(snapshot.data(path))]


def waivable_rows(match: dict, rows: list, snapshot, path: str, rule_id: str) -> list:
    """
    Args:
        match: One ast-grep match.
        rows: Its reported_rows().
        snapshot: Snapshot holding the file.
        path: The file.
        rule_id: The catalogue rule owning the match.

    Returns:
        The rows, or for a rule document whose metadata sets nocheck_above,
        the line above the first one where a nocheck naming the rule stands
        alone there (waived_row()), since no comment can follow the opening
        quote of a multi-line string on the match's own line.
    """
    if not match.get("metadata", {}).get(NOCHECK_ABOVE):
        return rows
    return [waived_row(snapshot, path, rows[0], rule_id, set())]
