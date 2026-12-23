import json
import posixpath
import re

from quality.adapters.base import Command, all_files, known_path
from quality.gate import code_hit

NOT_FOLLOWED = 1091
SOURCED = re.compile(r"Not following: (.+) was not specified as input")
UNUSED_VARIABLE = 2034
UNUSED_FUNCTION = 2329
VARIABLE = re.compile(r"\w+")
FUNCTION = re.compile(r"(?:function[ \t]+)?(\w+)[ \t]*[({]")
WHOLE_LINE_COMMENT = re.compile(r"(?m)^[ \t]*#.*$")
USED_NAME = re.compile(r"(?<!function )\b[A-Za-z_]\w*\b(?![ \t]*\([ \t]*\)|\+?=(?!=))")
SINGLE_QUOTED = 2016
BACKTICK_COMMAND = 2006
EXPANSION = re.compile(r"\$[\w{(@*#?!$-]")
SHELL_CODE = re.compile(
    r"&&|\|\||;;|;[ \t]*(?:then|do|exit)\b|\[[ \t]+(?:![ \t]+)?(?:-[a-z][ \t]|\"[^\"\n]*\"[ \t]+(?:[=<>]|!=|-[a-z]{2}[ \t]))"
    r"|(?m:^)[ \t]*(?:export[ \t]+\w+=|(?:echo|eval|exec|exit|printf|\\?\.)[ \t]+[\"$-]|:[ \t]*>)"
)


def commands(bound: list, _settings: dict, _empty_file) -> list:
    """
    Args:
        bound: The rule with its files.
        _settings: Unused tool entry.
        _empty_file: Unused.

    Returns:
        One command. Without --external-sources shellcheck follows no `source`
        and says so per source as SC1091, which parse() reads and never
        reports; shellcheck gives that same notice for a source that does not
        exist, so a missing source is not reported either.
    """
    return [Command(["--norc", "--format=json1", "--color=never", "--"], all_files(bound), bound)]


class Sourced:
    def __init__(self, comments: list, snapshot):
        """
        Args:
            comments: Every comment of one shellcheck run.
            snapshot: Snapshot the scripts lie in.
        """
        self.snapshot = snapshot
        self.libraries = {item["file"]: set() for item in comments if item["code"] in (UNUSED_VARIABLE, UNUSED_FUNCTION)}
        self.users = {}
        for item in comments:
            found = SOURCED.match(item["message"]) if item["code"] == NOT_FOLLOWED else None
            if found and item["file"] in self.libraries:
                self.libraries[item["file"]] |= self.places(item["file"], found[1])
        for library in set().union(*self.libraries.values()):
            script = snapshot.data(library).decode("utf-8", "replace")
            for name in USED_NAME.findall(WHOLE_LINE_COMMENT.sub("", script)):
                self.users.setdefault(name, set()).add(library)

    def places(self, script: str, name: str) -> set:
        """
        Args:
            script: Path of the script that sources.
            name: The source as shellcheck resolved it, a leading variable cut.

        Returns:
            The files of the snapshot it can mean, seen from the folder of the
            script and from the root.
        """
        beside = posixpath.join(posixpath.dirname(script), name)
        return {posixpath.normpath(place) for place in (beside, name)} & self.snapshot.files.keys()

    def uses(self, item: dict) -> bool:
        """
        Args:
            item: One comment of shellcheck.

        Returns:
            Whether it calls a name unused that a script the file sources
            uses, which shellcheck did not read.
        """
        users = self.users.get(self.unused_name(item))
        return users is not None and not users.isdisjoint(self.libraries[item["file"]])

    def unused_name(self, item: dict) -> str | None:
        if item["code"] == UNUSED_VARIABLE:
            found = VARIABLE.match(item["message"])
            return found and found[0]
        if item["code"] == UNUSED_FUNCTION:
            line = self.snapshot.lines(item["file"])[item["line"] - 1]
            found = FUNCTION.match(line, item["column"] - 1)
            return found and found[1]
        return None


def quoted_text(item: dict, snapshot) -> str:
    """
    Args:
        item: One comment of shellcheck on a single-quoted string.
        snapshot: Snapshot the script lies in.

    Returns:
        The string without its quotes.
    """
    rows = snapshot.lines(item["file"])[item["line"] - 1 : item["endLine"]]
    rows[-1] = rows[-1][: item["endColumn"] - 1]
    rows[0] = rows[0][item["column"] - 1 :]
    return "\n".join(rows)[1:-1]


def dollar_scripts(comments: list, snapshot) -> set:
    """
    Args:
        comments: Every comment of one shellcheck run.
        snapshot: Snapshot the scripts lie in.

    Returns:
        The scripts with a single-quoted comment that substitute commands as
        `$(...)` and never in backticks.
    """
    backticks = {item["file"] for item in comments if item["code"] == BACKTICK_COMMAND}
    quoting = {item["file"] for item in comments if item["code"] == SINGLE_QUOTED}
    return {path for path in quoting - backticks if b"$(" in snapshot.data(path)}


def written_out(item: dict, dollars: set, snapshot) -> bool:
    """
    Args:
        item: One comment of shellcheck.
        dollars: The dollar_scripts() of the run.
        snapshot: Snapshot the script lies in.

    Returns:
        Whether it takes a single-quoted text for a forgotten expansion that
        is shell code for another file, or that only quotes a name in
        backticks where the script substitutes with `$(...)`.
    """
    if item["code"] != SINGLE_QUOTED:
        return False
    text = quoted_text(item, snapshot)
    return SHELL_CODE.search(text) is not None if EXPANSION.search(text) else item["file"] in dollars


def parse(stdout: bytes, command: Command, snapshot) -> list:
    rule = command.bound[0].binding.rule
    comments = [item | {"file": known_path(item["file"], snapshot)} for item in json.loads(stdout)["comments"]]
    sourced = Sourced(comments, snapshot)
    dollars = dollar_scripts(comments, snapshot)
    return [
        code_hit(
            rule,
            item["file"],
            item["line"],
            f"SC{item['code']} {item['message']}",
            snapshot,
        )
        for item in comments
        if item["code"] != NOT_FOLLOWED and not sourced.uses(item) and not written_out(item, dollars, snapshot)
    ]
