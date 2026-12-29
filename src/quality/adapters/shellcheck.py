import json
import posixpath
import re

from quality.adapters.base import Command, all_files, known_path
from quality.gate import code_hit

NOT_FOLLOWED = 1091
SOURCED = re.compile(r"Not following: (.+) was not specified as input")
SCRIPT_FOLDER = "SCRIPTDIR/"
UNUSED_VARIABLE = 2034
UNUSED_FUNCTION = 2329
UNASSIGNED = 2154
VARIABLE = re.compile(r"\w+")
FUNCTION = re.compile(r"(?:function[ \t]+)?(\w+)[ \t]*[({]")
COMMENT = re.compile(r"(?m)(?:^|[ \t])#.*$")
SOURCES = re.compile(r"(?m)(?:^|[;&|{]|\b(?:do|else|then)[ \t])[ \t]*(?:(?:source|\.)[ \t]+(?:--[ \t]+)?|#[ \t]*shellcheck[ \t]+source=)")
WORD_PART = re.compile(r"\\.|'[^'\n]*'|[\"`(){}\s;&|]|[<>](?!\()")
PAIRS = {'"': '"', "`": "`", "(": ")", "{": "}"}
WORD_END = re.compile(r"[\s\"'`(){};&|<>]")
ASSIGNED = re.compile(r"(?<![\w$-])([A-Za-z_]\w*)(?:\[[^\[\]\n]*\])?(?:[-+*/%]?=|:=|\+\+|--|\}[<>])")
NAMING = re.compile(r"\b(?:coproc|for|select|printf[ \t]+-v|wait[ \t]+-p|getopts[ \t]+(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s\"']+))[ \t]+([A-Za-z_]\w*)")
QUOTE = re.compile(r"[\"']")
PART = r"\\.|'[^'\n]*'|\"(?:[^\"\\\n]|\\.)*\""
QUOTED_PART = re.compile(PART)
EXPANDED = re.compile(r"(?<!\\)(?:\$\{[^{}\n]*\}?|\$\([^()\n]*|`[^`\n]*|\$\w+)")
COMMANDS = rf"(?m)(?:^|[;&|(){{`]|\b(?:do|elif|else|if|then|until|while)[ \t])[ \t]*(?:(?:!|builtin|command|time)[ \t]+)*(?:\w+=(?:{PART}|[^\s;&|\"'\\])*[ \t]+)*\\?"
RUNNING = re.compile(rf"{COMMANDS}(?:eval|let|trap)[ \t][^\n]*")
SETTING = re.compile(rf"{COMMANDS}(?:declare|export|local|readonly|typeset)[ \t]((?:{PART}|[^\n;&|])*)")
WORD = re.compile(rf"(?:{PART}|\S)+")
STARTING = re.compile(r"[\"']?([A-Za-z_]\w*)(?:\[[^\[\]\n]*\])?\+?=")
CHECKED = re.compile(r"(?<!\\)\$\{([A-Za-z_]\w*)(?:\[[^\[\]\n]*\])?:?[-+?]")
TESTED = re.compile(r"(?:\[|&&|\|\||!)[ \t]+(?:-[nz][ \t]+(?:\"\")?\$\{?|(?:\"\")?\$\{?(?=\w+\}?[ \t]+(?:\]|&&|\|\|)))([A-Za-z_]\w*)")
FILLING = re.compile(r"\b(?:declare|export|local|mapfile|read|readarray|readonly|typeset)[ \t]([^\n;&|<]*)")
QUOTED = re.compile(r"\"[^\"\n]*\"|'[^'\n]*'")
VALUE = re.compile(r"=(?:\$?\((?:[^()\n]|\([^()\n]*\))*\)|\$\{[^{}\n]*\}|`[^`\n]*`|[^\s;&|])*")
READ_VARIABLE = re.compile(r"(?<!\\)\$\{?[#!]?([A-Za-z_]\w*)")
LISTED = re.compile(r"(?<![\w${=])[A-Za-z_]\w*")
ARITHMETIC = re.compile(r"\(\(([^()\n]*)\)\)")
SIGNED = re.compile(r"(?:\+\+|--)[ \t]*([A-Za-z_]\w*)")
COUNTED = re.compile(r"(?<!\w)[A-Za-z_]\w*(?=(?:\[[^\[\]\n]*\])?[ \t]*(?:(?:[-+*/%&^|]|<<|>>)?=(?!=)|\+\+|--))")
DECLARED = re.compile(r"\b(?:declare|local|typeset)[ \t]([^\n;&|]*)")
FUNCTION_END = re.compile(r"(?m)^\}")
SCRIPT_TEXT = re.compile(r"(\btrap[ \t]+(?:--[ \t]+)?|sh[ \t]+-[A-Za-z]*c[ \t]+)['\"]")
CALLED = re.compile(
    r"(?m)(?:^|[;&|()`]|(?<![^\s;&|()`])\{(?=\s))[ \t]*"
    r"(?:(?:!|command|do|elif|else|exec|if|then|time|trap(?:[ \t]+--)?|until|while)[ \t]+)*"
    r"(?:\w+=(?:\"[^\"\n]*\"|'[^'\n]*'|[^ \t\n\"';&|()`]*)[ \t]+)*"
    r"([A-Za-z_]\w*)\b(?![ \t]*\([ \t]*\)|=)"
)
HEREDOC = re.compile(r"<<-?[ \t]*[\"'\\]?([A-Za-z_]\w*)")
CONTINUED = re.compile(r"\\\r?\n")
CASE_LABEL = re.compile(r"(?m)(?:^|;;|\bin[ \t])[ \t]*\(?[\w*?.\"'-]+(?:[ \t]*\|[ \t]*[\w*?.\"'-]+)*[ \t]*\)")
ARRAY = re.compile(r"\w=\([^()]*\)")
SINGLE_QUOTED = 2016
RUN_NOW = re.compile(r"(?:(?:^|[ \t])-[a-z]*c|\b(?:parallel|watch)\b[^;&|]*)[ \t]*$")
RUN_NOW_WIDTH = 80
BACKTICK_COMMAND = 2006
SUBSTITUTION = re.compile(rb"(?m)^[^#'\n]*\$\((?!\()")
EXPANSION = re.compile(r"\$[\w{(@*#?!$-]")
SHELL_CODE = re.compile(
    r"\[[ \t]+(?:![ \t]+)?(?:-[a-z][ \t]+[\"$]|\"[^\"\n]*\"[ \t]+(?:[=<>]|!=|-[a-z]{2}[ \t]))[^\[\]\n]*\]"
    r"|[ \t];;(?:[ \t]|$)"
    r"|(?m:^)[ \t]*(?:if|for|until|while)[ \t][^\n]*;[ \t]*(?:do|then)\b"
    r"|(?m:^)[ \t]*(?:export[ \t]+\w+=\"|(?:echo|eval|exec|exit|printf|\\?\.)[ \t]+[\"-]|:[ \t]*>)"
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
        self.read = {}
        self.libraries = {item["file"]: set() for item in comments if item["code"] in (UNUSED_VARIABLE, UNUSED_FUNCTION)}
        for item in comments:
            found = SOURCED.match(item["message"]) if item["code"] == NOT_FOLLOWED else None
            if found and item["file"] in self.libraries:
                self.libraries[item["file"]] |= self.places(item["file"], found[1])
        self.users = self.named_by(self.libraries, used_names)
        self.beside = {path: self.all_sources(path) for path in {item["file"] for item in comments if item["code"] == UNASSIGNED}}
        self.knowing = self.named_by(self.beside, known_names)

    def named_by(self, libraries: dict, names) -> dict:
        """
        Args:
            libraries: Script to the scripts it sources.
            names: Function giving the names a script without its comments
                holds.

        Returns:
            Each name to the sourced scripts that hold it.
        """
        found = {}
        for library in set().union(*libraries.values()):
            for name in names(COMMENT.sub("", self.text(library))):
                found.setdefault(name, set()).add(library)
        return found

    def places(self, script: str, name: str) -> set:
        """
        Args:
            script: Path of the script that sources.
            name: The source as shellcheck resolved it, a leading variable cut.

        Returns:
            The files of the snapshot it can mean, seen from the folder of the
            script and from the root; a link is none, since its content is its
            target's path.
        """
        beside = posixpath.join(posixpath.dirname(script), name.removeprefix(SCRIPT_FOLDER))
        places = {posixpath.normpath(place) for place in (beside, name)}
        return {place for place in places if place in self.snapshot.files and place not in self.snapshot.links}

    def sources(self, script: str) -> set:
        """
        Args:
            script: Path of a shell script.

        Returns:
            The files of the snapshot its `source` lines can mean, a leading
            variable or substitution cut.
        """
        words = {word for name in sourced_words(self.text(script)) for word in WORD_END.split(name)}
        names = {word.partition("/")[2] if word.startswith(("$", "/")) else word for word in words} - {""}
        return set().union(*[self.places(script, name) for name in names])

    def text(self, script: str) -> str:
        return self.snapshot.data(script).decode("utf-8", "replace")

    def all_sources(self, script: str) -> set:
        """
        Args:
            script: Path of a shell script.

        Returns:
            The files it sources, and those these source.
        """
        seen, ahead = {script}, [script]
        while ahead:
            path = ahead.pop()
            if path not in self.read:
                self.read[path] = self.sources(path)
            ahead += self.read[path] - seen
            seen |= self.read[path]
        return seen - {script}

    def explains(self, item: dict) -> bool:
        """
        Args:
            item: One comment of shellcheck.

        Returns:
            Whether a script the file sources settles it: it knows a name
            called unassigned, or uses one called unused. Shellcheck reads
            that script only where both stand in one command.
        """
        if item["code"] == UNASSIGNED:
            knowing = self.knowing.get(self.named(item))
            return knowing is not None and not knowing.isdisjoint(self.beside[item["file"]])
        return self.uses(item)

    def uses(self, item: dict) -> bool:
        """
        Args:
            item: One comment of shellcheck.

        Returns:
            Whether it calls a name unused that a script the file sources
            uses, which shellcheck did not read.
        """
        users = self.users.get((item["code"], self.named(item)))
        return users is not None and not users.isdisjoint(self.libraries[item["file"]])

    def named(self, item: dict) -> str | None:
        if item["code"] in (UNUSED_VARIABLE, UNASSIGNED):
            found = VARIABLE.match(item["message"])
            return found and found[0]
        if item["code"] == UNUSED_FUNCTION:
            line = self.snapshot.lines(item["file"])[item["line"] - 1]
            found = FUNCTION.match(line, item["column"] - 1)
            return found and found[1]
        return None


def sourced_words(script: str) -> list:
    """
    Args:
        script: A shell script.

    Returns:
        The word behind each `source`, `.` and source directive: the name of
        the file, without the arguments and the comment behind it.
    """
    found, end = [], 0
    while source := SOURCES.search(script, end):
        end = word_end(script, source.end())
        found.append(script[source.end() : end])
    return found


def word_end(script: str, start: int) -> int:
    """
    Args:
        script: A shell script.
        start: Start of a word in it.

    Returns:
        The end of the word, a blank in a quote or a substitution belongs to
        it; the end of its line where one of them stays open.
    """
    around = []
    for part in WORD_PART.finditer(script, start):
        mark = part[0]
        if mark == "\n" or (not around and mark in " \t\r;&|<>)"):
            return part.start()
        if around and mark == PAIRS[around[-1]]:
            around.pop()
        elif begins_inner(script, part, around):
            around.append(mark)
    return len(script)


def begins_inner(script: str, part: re.Match, around: list) -> bool:
    """
    Args:
        script: A shell script.
        part: A mark in a word of it.
        around: The quotes and brackets open before it.

    Returns:
        Whether a quote or a substitution begins there; a bracket without a
        dollar sign is text, a round one only in a quote.
    """
    free = part[0] in "\"`" or (part[0] == "(" and around[-1:] != ['"'])
    return free or (part[0] in "({" and script.startswith("$", part.start() - 1))


def statements(script: str) -> str:
    """
    Args:
        script: A shell script without its comments.

    Returns:
        The script without the words that stand where a command can stand and
        are none: text of a heredoc, labels of a case, items of an array and
        arguments on a continued line. A text that `trap` or `sh -c` runs
        starts behind a `;` in place of its quote.
    """
    lines = script.split("\n")
    present = {line.strip() for line in lines}
    kept, end = [], None
    for line in lines:
        if end is None:
            kept.append(line)
            opened = HEREDOC.search(line)
            end = opened[1] if opened and opened[1] in present else None
        elif line.strip() == end:
            end = None
    return SCRIPT_TEXT.sub(r"\1;", CASE_LABEL.sub(")", ARRAY.sub("=", CONTINUED.sub(" ", "\n".join(kept)))))


def used_names(script: str) -> set:
    """
    Args:
        script: A shell script without its comments.

    Returns:
        UNUSED_VARIABLE with each variable it reads outside a function that
        declares it, and UNUSED_FUNCTION with each name it calls as a command.
    """
    read = set()
    for function in FUNCTION_END.split(script):
        declared = set(VARIABLE.findall(" ".join(DECLARED.findall(function))))
        counted = VARIABLE.findall(" ".join(ARITHMETIC.findall(function)))
        read |= {*READ_VARIABLE.findall(function), *counted} - declared
    called = CALLED.findall(statements(script))
    return {(UNUSED_VARIABLE, name) for name in read} | {(UNUSED_FUNCTION, name) for name in called}


def known_names(script: str) -> set:
    """
    Args:
        script: A shell script without its comments.

    Returns:
        Each variable it may set or asks for a value of, as `${name:?}` and
        `[ -n "$name" ]` do; shellcheck calls neither unassigned. One it only
        reads stays unknown, since the script may not be checked itself.
    """
    joined = CONTINUED.sub(" ", script)
    plain, blank = unquoted(joined), VALUE.sub("=", QUOTED.sub('""', joined))
    found = {name for names in (ASSIGNED, NAMING, CHECKED, TESTED) for name in names.findall(plain)}
    found.update(ASSIGNED.findall("\n".join(RUNNING.findall(joined))))
    found.update(start[1] for words in SETTING.findall(joined) for word in WORD.findall(words) if (start := STARTING.match(word)))
    found.update(NAMING.findall(blank), LISTED.findall("\n".join(FILLING.findall(blank))))
    arithmetic = "\n".join(ARITHMETIC.findall(joined))
    return found.union(SIGNED.findall(arithmetic), COUNTED.findall(arithmetic))


def unquoted(script: str) -> str:
    """
    Args:
        script: A shell script.

    Returns:
        The script with the text of each quote left out but for what the
        shell expands in it. A line stays as it stands where a quote may be
        open at its start or its end.
    """
    kept, within = [], False
    for line in script.split("\n"):
        across = QUOTE.search(QUOTED_PART.sub("", line)) is not None
        kept.append(line if within or across else QUOTED_PART.sub(expanded, line))
        within ^= across
    return "\n".join(kept)


def expanded(part: re.Match) -> str:
    return '""' + " ".join(EXPANDED.findall(part[0]) if part[0].startswith('"') else [])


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


def runs_now(item: dict, snapshot) -> bool:
    """
    Args:
        item: One comment of shellcheck on a single-quoted string.
        snapshot: Snapshot the script lies in.

    Returns:
        Whether a command runs the string at once, as `su -c` and `watch` do.
    """
    end = item["column"] - 1
    before = snapshot.lines(item["file"])[item["line"] - 1][max(end - RUN_NOW_WIDTH, 0) : end]
    return RUN_NOW.search(before) is not None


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
    return {path for path in quoting - backticks if SUBSTITUTION.search(snapshot.data(path))}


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
    if item["code"] != SINGLE_QUOTED or runs_now(item, snapshot):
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
        if item["code"] != NOT_FOLLOWED and not sourced.explains(item) and not written_out(item, dollars, snapshot)
    ]
