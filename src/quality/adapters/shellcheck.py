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
        self.used = {}
        self.libraries = {}
        for item in comments:
            found = SOURCED.match(item["message"]) if item["code"] == NOT_FOLLOWED else None
            if found:
                self.libraries.setdefault(item["file"], set()).update(self.places(item["file"], found[1]))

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
        libraries = self.libraries.get(item["file"])
        name = self.unused_name(item) if libraries else None
        return name is not None and any(name in self.names(library) for library in libraries)

    def unused_name(self, item: dict) -> str | None:
        if item["code"] == UNUSED_VARIABLE:
            found = VARIABLE.match(item["message"])
            return found and found[0]
        if item["code"] == UNUSED_FUNCTION:
            line = self.snapshot.lines(item["file"])[item["line"] - 1]
            found = FUNCTION.match(line, item["column"] - 1)
            return found and found[1]
        return None

    def names(self, library: str) -> set:
        if library not in self.used:
            script = self.snapshot.data(library).decode("utf-8", "replace")
            self.used[library] = set(USED_NAME.findall(WHOLE_LINE_COMMENT.sub("", script)))
        return self.used[library]


def parse(stdout: bytes, command: Command, snapshot) -> list:
    rule = command.bound[0].binding.rule
    comments = [item | {"file": known_path(item["file"], snapshot)} for item in json.loads(stdout)["comments"]]
    sourced = Sourced(comments, snapshot)
    return [
        code_hit(
            rule,
            item["file"],
            item["line"],
            f"SC{item['code']} {item['message']}",
            snapshot,
        )
        for item in comments
        if item["code"] != NOT_FOLLOWED and not sourced.uses(item)
    ]
