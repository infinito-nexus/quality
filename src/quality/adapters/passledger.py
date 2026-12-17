import os
import re
import stat
import tomllib
from dataclasses import dataclass, replace

from quality import QualityError
from quality.adapters.base import Command, all_files
from quality.gate import Hit, code_hit
from quality.ruledata import require

CONFIG = "pyproject.toml"
TABLE = ("tool", "passledger")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\udc80-\udcff]")
SEPARATOR = re.compile(r"(?::([1-9][0-9]*))?: ")
PARENT = os.pardir + "/"
READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def applies(bound: list, snapshot) -> bool:
    """
    Args:
        bound: The rule with the root pyproject.toml.
        snapshot: Snapshot holding it.

    Returns:
        True when that file is TOML holding a [tool.passledger] table.
    """
    try:
        document = tomllib.loads(snapshot.data(all_files(bound)[0]).decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False
    return isinstance(document.get(TABLE[0]), dict) and TABLE[1] in document[TABLE[0]]


def commands(bound: list, _settings: dict, _config_file) -> list:
    """
    Args:
        bound: The rule with the root pyproject.toml.
        _settings: Unused tool entry.
        _config_file: Unused; passledger reads its table itself.

    Returns:
        One command; in_repository() gives its arguments.
    """
    return [Command([], all_files(bound), bound)]


def in_repository(root) -> list:
    """
    Args:
        root: The repository root, also the working directory of the run.

    Returns:
        The arguments of `passledger lint` on the work tree there.
    """
    return ["-C", str(root), "lint"]


def refuse(result, settings: dict, command: Command) -> None:
    """
    Args:
        result: The finished run.
        settings: The tool's entry in tools.yml.
        command: The command that ran.

    Raises:
        QualityError: passledger exited with its configuration error, naming
            the rule and the table but never passledger's own text, or exited
            clean with output or with findings but no output.
    """
    code = result.code
    if code == require(settings, "config_exit", "tools.yml passledger"):
        rules = ", ".join(sorted({item.binding.rule.id for item in command.bound}))
        raise QualityError(f"{rules}: passledger refused [tool.passledger] in pyproject.toml; run passledger lint there for its reason")
    clean = code == require(settings, "clean_exit", "tools.yml passledger")
    if clean == bool(result.stdout) and code in require(settings, "exit_codes", "tools.yml passledger"):
        raise QualityError(f"passledger exited {code} with output its contract does not allow")


def shown(path: str) -> str:
    """
    Args:
        path: A snapshot path.

    Returns:
        The path as passledger prints it: every control character and every
        byte that is no UTF-8 written as `\\xNN`.
    """
    return CONTROL.sub(lambda match: f"\\x{ord(match.group()) & 0xFF:02x}", path)


@dataclass(frozen=True)
class Spellings:
    paths: dict
    longest: int


def spellings(snapshot) -> Spellings:
    """
    Args:
        snapshot: Snapshot the findings fall in.

    Returns:
        Each printed spelling of a snapshot path that names one path only,
        mapped to that path, and the length of the longest of them.
    """
    seen = {}
    for path in snapshot.files:
        seen.setdefault(shown(path), []).append(path)
    unique = {spelling: paths[0] for spelling, paths in seen.items() if len(paths) == 1}
    return Spellings(unique, max([0, *map(len, unique)]))


def contract_path(path: str) -> bool:
    plain = bool(path) and not path.startswith("/") and os.path.normpath(path) == path
    return plain and path != os.pardir and not path.startswith(PARENT)


def readings(line: str) -> list:
    """
    Args:
        line: One line passledger printed.

    Returns:
        Every (path end, line number or None, message start) offset triple
        the line can mean: one per `: ` with the path before it, a `:<n>`
        suffix included, and one more per `:<n>: ` with the path before the
        number; longest path first. No path or message is copied, so a line
        with many separators costs memory linear in its length.
    """
    found = []
    for match in SEPARATOR.finditer(line):
        found.append((match.end() - 2, None, match.end()))
        if match.group(1) is not None:
            found.append((match.start(), match.group(1), match.end()))
    return sorted(found, key=lambda reading: -reading[0])


def located(line: str, known: Spellings) -> tuple:
    """
    Args:
        line: One line passledger printed.
        known: Printed spellings of the snapshot paths, from spellings();
            only a path no longer than the longest of them is looked up.

    Returns:
        The snapshot path or the printed path, the line number or None, and
        the message. The longest path naming a snapshot file with a message
        after it wins, so a path holding `: ` or `:<n>` stays whole even
        beside a file named like its start.

    Raises:
        ValueError: The line is outside `<path>: <message>` and
            `<path>:<line>: <message>` with a relative path inside the
            repository, or holds a control character.
    """
    if CONTROL.search(line):
        raise ValueError("unescaped control character")
    for end, row, start in readings(line):
        if end <= known.longest and start < len(line) and line[:end] in known.paths:
            return known.paths[line[:end]], row, line[start:]
    first = SEPARATOR.search(line)
    if first is None or not contract_path(line[: first.start()]) or not line[first.end() :]:
        raise ValueError("line outside the lint contract")
    return None, first.group(1), line[first.end() :]


def finding(rule, line: str, known: Spellings, snapshot, same: dict) -> Hit:
    """
    Args:
        rule: test.declares-inputs.
        line: One line passledger printed.
        known: Printed spellings of the snapshot paths.
        snapshot: Snapshot the findings fall in.
        same: Per snapshot file already compared, whether the work tree
            holds it unchanged; gains the file of this line.

    Returns:
        The finding, outside the differential gate since passledger reads the
        work tree, whatever side the gate compares: at its line of a
        snapshot file the work tree holds unchanged, or on the whole file
        for any other path, such as an untracked test or one edited since
        the snapshot, whose lines and waivers the snapshot does not hold.
    """
    path, row, message = located(line, known)
    if path is None:
        printed = line[: SEPARATOR.search(line).start()]
        return Hit(rule, printed, None, message, "", None, "", None, True, frozenset(), ())
    if row is not None and path not in same:
        same[path] = unchanged(path, snapshot)
    row = None if row is None or not same[path] else int(row)
    return replace(code_hit(rule, path, row, message, snapshot), absolute=True)


def unchanged(path: str, snapshot) -> bool:
    """
    Args:
        path: A snapshot file passledger reported a line of.
        snapshot: Snapshot holding it; the root of its repository is the
            work tree passledger read.

    Returns:
        True when the work tree holds that file as a regular file, no link,
        with the snapshot's bytes, so its lines are the snapshot's.
    """
    expected = snapshot.data(path)
    try:
        descriptor = os.open(os.path.join(snapshot.repo.root, path), READ_FLAGS)
    except OSError:
        return False
    with open(descriptor, "rb") as stream:
        info = os.fstat(descriptor)
        return stat.S_ISREG(info.st_mode) and info.st_size == len(expected) and stream.read(len(expected) + 1) == expected


def parse(stdout: bytes, command: Command, snapshot) -> list:
    """
    Args:
        stdout: passledger's lint output, one finding per line.
        command: The command that produced it.
        snapshot: Snapshot the findings fall in.

    Returns:
        One finding per line; each reported file is compared with the work
        tree once, however many of its lines are reported.

    Raises:
        ValueError: The output is no UTF-8, does not end in a line break, or
            holds a line outside the contract.
    """
    text = stdout.decode("utf-8")
    if text and not text.endswith("\n"):
        raise ValueError("output does not end in a line break")
    rule = command.bound[0].binding.rule
    known = spellings(snapshot)
    same = {}
    return [finding(rule, line, known, snapshot, same) for line in text.split("\n")[:-1]]
