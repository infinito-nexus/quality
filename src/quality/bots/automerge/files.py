import posixpath
import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from fnmatch import fnmatchcase

import yaml

from quality.bots.automerge.calls import (
    INTERPRETERS,
    MERGE_TEXT,
    MERGE_WORD,
    UNREAD,
    script_merges,
)
from quality.bots.automerge.shell.outputs import unread_writes
from quality.bots.automerge.shell.scope import Scope
from quality.bots.automerge.shell.syntax.grammar import parsed
from quality.bots.automerge.shell.texts import expressions
from quality.embedded.workflow import mapping_value, scalar, sequence_items
from quality.uniqueyaml import YAML_LOADER, roots_of

SHELL_SUFFIXES = frozenset({".sh", ".bash", ".zsh", ".ksh"})
SCRIPT_SUFFIXES = frozenset({".js", ".mjs", ".cjs", ".ts"})
LANGUAGE_SUFFIXES = SHELL_SUFFIXES | SCRIPT_SUFFIXES | {".py", ".rb", ".pl", ".php"}
CODE_SUFFIXES = LANGUAGE_SUFFIXES | {""}
ACTION_FILES = ("action.yml", "action.yaml")
SHEBANG = "#!"
UNKNOWN_FOLDERS = frozenset({"", ".", "..", "~"})
REQUIRED = re.compile(r"[\"'`](\.{1,2}/[^\"'`\s]+)[\"'`]")
OPTIONAL_ENDINGS = ("", *(f"{folder}{suffix}" for folder in ("", "/index") for suffix in sorted(SCRIPT_SUFFIXES)))
LOCAL = "./"
MODULE = "-m"
PACKAGE = "/__main__.py"
ADDED_ENDINGS = (*OPTIONAL_ENDINGS[1:], PACKAGE)
ADDS_ENDINGS = re.compile(r"\b(?:node|python3?)\b")
WORD = re.compile(r"[\w.~$/{}@-]+")
VARIABLE = re.compile(r"\$\{?\w+\}?")
UNKNOWN = "${expression}"
ESCAPED_BLANK = re.compile(r"\\[nrt]")
ANYTHING = "*"
MERGE = "merge"
PATTERN_LIMIT = 200


def composed(data: bytes):
    """
    Args:
        data: Content of a YAML file.

    Returns:
        Its root node, None for a file that is no readable YAML, which
        GitHub does not run either.
    """
    try:
        roots = roots_of(data, YAML_LOADER)
    except yaml.YAMLError:
        return None
    return roots[0] if len(roots) == 1 else None


def suffix_of(path: str) -> str:
    return posixpath.splitext(path)[1]


def stems_of(path: str, endings: tuple) -> set:
    """
    Returns:
        The last name of the path without each of the endings it has.
    """
    return {posixpath.basename(path.removesuffix(ending)) for ending in endings if path.endswith(ending)}


def tail_of(word: str) -> str:
    """
    Returns:
        What follows the last variable or `..` in the folders of a path.
    """
    parts = word.split("/")
    unknown = [place for place, part in enumerate(parts[:-1]) if part in UNKNOWN_FOLDERS or "$" in part]
    return "/".join(parts[unknown[-1] + 1 if unknown else 0 :])


def named_by(before: str, word: str, due: bool) -> list:
    """
    Args:
        before: The word in front of it, empty for the first one.
        word: One word of a command.
        due: True where a program expects the name of a script.

    Returns:
        The paths it stands for: those of a module behind `-m`, else itself
        and, when due, itself with every ending the program may add.
    """
    module = word.replace(".", "/")
    if before == MODULE:
        return [f"{module}.py", f"{module}{PACKAGE}"]
    return [f"{LOCAL}{word}{ending}" for ending in ("", *ADDED_ENDINGS)] if due else [word]


def required_by(text: str) -> list:
    """
    Args:
        text: JavaScript code.

    Returns:
        The relative paths it names, each with every ending it may leave out.
    """
    return [f"{word}{ending}" for word in REQUIRED.findall(text) for ending in OPTIONAL_ENDINGS]


def actions_in(words: set) -> set:
    """
    Returns:
        The files that hold the local actions among the words.
    """
    return {f"{posixpath.normpath(word)}/{name}" for word in words if word.startswith(LOCAL) for name in ACTION_FILES}


def unfolded(text: str) -> str:
    """
    Args:
        text: A workflow, a local action or shell code.

    Returns:
        The text, then the same with a variable in place of each expression,
        a blank in place of each line break or tab a YAML text spells as an
        escape, and its escaped quotes as plain ones.
    """
    known = "".join(before + (UNKNOWN if expression else "") for before, expression in expressions(text))
    return f"{text}\n{ESCAPED_BLANK.sub(' ', known)}".replace('\\"', '"')


def nameable(names: Iterable) -> set:
    """
    Args:
        names: Paths, some with ANYTHING in place of a variable.

    Returns:
        Those that can name code, which takes the suffix of a language next
        to ANYTHING.
    """
    return {name for name in names if ANYTHING not in name or suffix_of(name) in LANGUAGE_SUFFIXES}


class Files:
    def __init__(self, snapshot):
        """
        Args:
            snapshot: Snapshot of one side; its files are read when a
                workflow step runs them.
        """
        self.snapshot = snapshot
        self.code = [path for path in snapshot.files if suffix_of(path) in CODE_SUFFIXES]
        self.modules = {name for path in self.code for name in stems_of(path, (".py", PACKAGE))}
        self.stems = {name for path in self.code for name in stems_of(path, ADDED_ENDINGS)}
        self.named = {posixpath.basename(path) for path in self.code}
        self.reversed = sorted(f"/{path}"[::-1] for path in self.code)
        self.texts = {}
        self.codes = {}
        self.actions = {}
        self.patterns = {ANYTHING: self.code}
        self.leads = {}
        self.hints = {}

    def ending(self, tail: str) -> list:
        """
        Returns:
            The tracked code files whose path ends with the text.
        """
        start = f"/{tail}"[::-1]
        first, last = (cut(self.reversed, start, key=lambda path: path[: len(start)]) for cut in (bisect_left, bisect_right))
        return sorted(path[-2::-1] for path in self.reversed[first:last])

    def matching(self, word: str) -> list:
        """
        Args:
            word: One word of a command.

        Returns:
            The tracked code files it can name. Its tail_of() counts, so
            `"$ROOT/ci/x.sh"` and `x.sh` in a working directory are found;
            the file at exactly that path wins.
        """
        if "/" not in word and not suffix_of(word):
            return []
        tail = tail_of(word)
        found = self.ending(tail)
        return [tail] if tail in found else found

    def run_by(self, words: list, fed: bool) -> list:
        """
        Args:
            words: The words of a command.
            fed: True when another program runs what the command prints.

        Returns:
            (path, place of the word) per tracked code file it may run: every
            one that a word names, and the module after `-m`. A name without
            folder or suffix counts when fed or as the script of an
            interpreter.
        """
        found = []
        due = fed
        for place, pair in enumerate(zip(("", *words), words, strict=False)):
            paths = [path for name in named_by(*pair, due) for path in self.matching(name)]
            found += [(path, place) for path in paths]
            due = fed or (due and not paths) or posixpath.basename(pair[1]) in INTERPRETERS
        return found

    def text(self, path: str) -> str:
        if path not in self.texts:
            self.texts[path] = self.snapshot.data(path).decode("utf-8", "replace").replace("\0", "")
        return self.texts[path]

    def commands(self, code: str) -> tuple | None:
        """
        Returns:
            The result of grammar.parsed(), worked out once per text.
        """
        if code not in self.codes:
            self.codes[code] = parsed(code)
        return self.codes[code]

    def shell(self, path: str) -> bool:
        first = self.text(path).split("\n", 1)[0]
        return suffix_of(path) in SHELL_SUFFIXES or (first.startswith(SHEBANG) and "sh" in first)

    def tree(self, path: str) -> tuple | None:
        """
        Returns:
            The commands of a shell script, None for any other file and for
            one nobody can read.
        """
        return self.commands(self.text(path)) if self.shell(path) else None

    def parts_of(self, path: str) -> dict:
        """
        Args:
            path: A tracked file whose tree() is None.

        Returns:
            The path to its text, and for JavaScript the same for every file
            it requires, over others too.
        """
        pending = [path]
        found = {}
        while pending:
            path = pending.pop()
            if path not in found:
                found[path] = self.text(path)
                pending += self.required(found[path]) if suffix_of(path) in SCRIPT_SUFFIXES else []
        return found

    def merges(self, path: str, scope: Scope) -> list:
        """
        Args:
            path: A tracked file whose tree() is None.
            scope: What its environment holds.

        Returns:
            (key, Merge) per merge in its parts_of(). Only JavaScript can
            prove a pin.
        """
        found = []
        for part, text in self.parts_of(path).items():
            unread = [UNREAD] if MERGE_TEXT.search(text) else []
            merges = script_merges(text, scope) if suffix_of(part) in SCRIPT_SUFFIXES else unread
            found += [((part, place), merge) for place, merge in enumerate(merges)]
        return found

    def writes(self, path: str) -> dict:
        """
        Args:
            path: As in merges().

        Returns:
            The unread_writes() of its parts_of().
        """
        return unread_writes("\n".join(self.parts_of(path).values()))

    def required(self, text: str) -> list:
        """
        Args:
            text: JavaScript code.

        Returns:
            The tracked files it names by a relative path.
        """
        return [path for word in required_by(text) for path in self.matching(word)]

    def action_file(self, folder: str) -> str | None:
        paths = (posixpath.normpath(posixpath.join(folder, name)) for name in ACTION_FILES)
        return next((path for path in paths if path in self.snapshot.files), None)

    def action(self, folder: str):
        """
        Args:
            folder: The folder of a local action.

        Returns:
            The root node of its action file, None without one.
        """
        if folder not in self.actions:
            path = self.action_file(folder)
            self.actions[folder] = None if path is None else composed(self.snapshot.data(path))
        return self.actions[folder]

    def steps_of(self, step) -> list:
        """
        Args:
            step: The node of a step.

        Returns:
            It, and when it uses a local action the steps of that and of
            every one it uses itself.
        """
        pending, found, known = [step], [], set()
        while pending:
            found.append(pending.pop())
            uses = scalar(mapping_value(found[-1], "uses")) or ""
            folder = posixpath.normpath(uses)
            if uses.startswith(LOCAL) and folder not in known:
                known.add(folder)
                pending += sequence_items(mapping_value(mapping_value(self.action(folder), "runs"), "steps"))
        return found

    def completed(self, words: set, text: str) -> set:
        """
        Args:
            words: The words of the text.
            text: As in names_in().

        Returns:
            The paths of the modules among the words, and of the scripts
            whose ending they leave to an interpreter the text names.
        """
        modules = {path for word in words if word.rpartition(".")[2] in self.modules for path in named_by(MODULE, word, False)}
        scripts = words if ADDS_ENDINGS.search(text) else ()
        return modules.union(path for word in scripts if word.rpartition("/")[2] in self.stems for path in named_by("", word, True))

    def names_in(self, text: str) -> set:
        """
        Args:
            text: A workflow, a local action or shell code.

        Returns:
            The nameable() tail_of() every path that its words can stand for,
            as a file, a module or a local action, with ANYTHING in place of
            a variable.
        """
        spelled = unfolded(text)
        words = set(WORD.findall(spelled))
        paths = {word for word in words if "$" in word or word.rpartition("/")[2] in self.named}
        paths = paths.union(self.completed(words, spelled), actions_in(words), required_by(spelled))
        return nameable(VARIABLE.sub(ANYTHING, tail_of(path)) for path in paths)

    def sought(self, name: str) -> str:
        """
        Args:
            name: One of names_in().

        Returns:
            The name, ANYTHING for one with a variable once PATTERN_LIMIT
            others were looked for.
        """
        if ANYTHING in name and name not in self.patterns:
            if len(self.patterns) > PATTERN_LIMIT:
                return ANYTHING
            self.patterns[name] = [path for path in self.code if fnmatchcase(f"/{path}", f"*/{name}")]
        return name

    def led_to(self, name: str) -> list:
        """
        Args:
            name: What sought() returned.

        Returns:
            The tracked files it can name, every code file for ANYTHING.
        """
        if posixpath.basename(name) in ACTION_FILES:
            return [name] if name in self.snapshot.files else []
        return self.patterns[name] if ANYTHING in name else self.ending(name)

    def followed(self, path: str) -> bool:
        return posixpath.basename(path) in ACTION_FILES or self.shell(path)

    def leads_of(self, path: str) -> set:
        """
        Returns:
            The names_in() a tracked file, for JavaScript only of what it
            requires, and none for another language.
        """
        if path not in self.leads:
            text = self.text(path)
            required = required_by(text) if suffix_of(path) in SCRIPT_SUFFIXES else ()
            self.leads[path] = self.names_in(text) if self.followed(path) else nameable(map(tail_of, required))
        return self.leads[path]

    def reached(self, text: str) -> set:
        """
        Args:
            text: A workflow or the code of a step.

        Returns:
            Every tracked file it can start, over others too, and some that
            it only names.
        """
        found = set()
        known = set()
        pending = [self.names_in(text)]
        while pending:
            names = set(map(self.sought, sorted(pending.pop()))) - known
            known |= names
            fresh = {path for name in names for path in self.led_to(name)} - found
            found |= fresh
            pending += map(self.leads_of, sorted(fresh))
        return found

    def hints_at_merge(self, path: str) -> bool:
        """
        Returns:
            Whether a tracked file has a word for a merge, one in another
            language only when its text makes a merge.
        """
        if path not in self.hints:
            text = self.text(path)
            pattern = MERGE_WORD if self.followed(path) else MERGE_TEXT
            self.hints[path] = MERGE in text.lower() and pattern.search(text) is not None
        return self.hints[path]

    def may_merge(self, workflow: str) -> bool:
        """
        Args:
            workflow: The text of a workflow.

        Returns:
            False when neither it nor a file it can lead to has a word for a
            merge, so nobody has to follow it.
        """
        return MERGE_WORD.search(workflow) is not None or any(map(self.hints_at_merge, self.reached(workflow)))

    def names_merge(self, code: str) -> bool:
        """
        Args:
            code: The code of a step nobody can follow.

        Returns:
            Whether it or a file it can lead to names a merge.
        """
        return any(MERGE_TEXT.search(text) for text in (code, *map(self.text, self.reached(code))))
