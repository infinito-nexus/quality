import posixpath
import re
import time
import tomllib
from fnmatch import fnmatchcase
from functools import partial
from pathlib import Path
from string import ascii_lowercase, digits
from tempfile import gettempprefix

from quality import QualityError
from quality.adapters.ruff import folders_above

RUFF = "ruff"
PYPROJECT = "pyproject.toml"
NAMES = (".ruff.toml", "ruff.toml", PYPROJECT)
TREE = "tree"
EXTEND = "extend"
FOLDER_KEYS = ("src", "namespace-packages")
PATTERN_KEYS = ("include", "extend-include", "exclude", "extend-exclude", "per-file-ignores", "extend-per-file-ignores")
EXPANDED = re.compile(r"[~$]")
CHOICES = re.compile(r"\{([^{}]*)\}")
MOST_SPELLINGS = 16
MOST_CHARACTERS = 16 * 1024
MOST_BYTES = 128 * 1024
UPWARDS = re.compile(r"(?:^|/)\.[^/]*[*?\[]")
TOKEN = re.compile(r"\*+|\[!?\]?[^\]]*\]|.", re.DOTALL)
RANDOM = f"{ascii_lowercase}{digits}_"
PATIENCE = 60
END = "end"
OUTSIDE = re.compile(r"/|(?:.*/)?\.\.(?:/|$)")
ABOVE = "ruff settings above the temporary folder would count as well"


class Refused(QualityError):
    pass


def read_table(path: str, snapshot) -> dict | None:
    """
    Args:
        path: A settings file of the snapshot.
        snapshot: Snapshot holding it.

    Returns:
        The table ruff reads there: the whole file, or `[tool.ruff]` of a
        pyproject.toml and None for one without it.

    Raises:
        Refused: The path is no regular file under the size limits, or its
            content is no TOML.
    """
    if path in snapshot.irregular or path in snapshot.unchecked or len(snapshot.data(path)) > MOST_BYTES:
        raise Refused(f"{path}: a link or over the size limit")
    try:
        document = tomllib.loads(snapshot.data(path).decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise Refused(f"{path}: no TOML 1.0") from None
    if posixpath.basename(path) != PYPROJECT:
        return document
    tools = document.get("tool")
    if not isinstance(tools, dict) or RUFF not in tools:
        return None
    return tools[RUFF] if isinstance(tools[RUFF], dict) else {}


def kept(snapshot, key: tuple, judge):
    """
    Args:
        snapshot: Snapshot whose `settings_cache` holds what was judged.
        key: What `judge` is about, its settings file last.
        judge: Tells it, called once per key.

    Returns:
        What it returned.

    Raises:
        Refused: It raised that, now or before, or the time to judge all
            settings of the snapshot has passed.
    """
    end = snapshot.settings_cache.setdefault(END, time.monotonic() + PATIENCE)
    if key not in snapshot.settings_cache:
        if time.monotonic() > end:
            raise Refused(f"{key[-1]}: the time to read all settings files ran out")
        try:
            snapshot.settings_cache[key] = judge(), None
        except Refused as error:
            snapshot.settings_cache[key] = None, str(error)
    value, reason = snapshot.settings_cache[key]
    if reason is not None:
        raise Refused(reason)
    return value


def table_of(path: str, snapshot) -> dict | None:
    return kept(snapshot, ("table", path), partial(read_table, path, snapshot))


def governs(path: str, snapshot) -> bool:
    try:
        return table_of(path, snapshot) is not None
    except Refused:
        return True


def held(path: str, snapshot) -> bool:
    return path in snapshot.files or path in snapshot.unchecked


def settings_of(path: str, snapshot, known: dict) -> str | None:
    """
    Args:
        path: A Python file.
        snapshot: Snapshot holding it.
        known: Folders looked into before, each with the settings file it
            holds itself or None; gains the folders of this path.

    Returns:
        The settings file ruff finds for the file: the first of NAMES in the
        closest folder that holds one, or None. A pyproject.toml ruff could
        not read counts, since ruff stops there.
    """
    for folder in reversed(folders_above(path)):
        if folder not in known:
            candidates = [posixpath.join(folder, name) for name in NAMES]
            known[folder] = next((name for name in candidates if held(name, snapshot) and governs(name, snapshot)), None)
        if known[folder] is not None:
            return known[folder]
    return None


def inside(target: str, path: str, key: str) -> str:
    """
    Args:
        target: A path a settings file names.
        path: That settings file.
        key: The setting, for the error.

    Returns:
        The target relative to the repository root, without `..`.

    Raises:
        Refused: ruff would expand the target from the environment, or it
            lies outside the repository.
    """
    if EXPANDED.search(target):
        raise Refused(f"{path}: {key} holds ~ or $")
    if UPWARDS.search(target):
        raise Refused(f"{path}: {key} holds a pattern that matches ..")
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
    if joined.startswith("/") or joined.split("/")[0] == posixpath.pardir:
        raise Refused(f"{path}: {key} leaves the repository")
    return joined


def extended(table: dict, path: str, snapshot) -> str | None:
    """
    Args:
        table: The settings of one file.
        path: That file.
        snapshot: Snapshot holding it.

    Returns:
        The settings file it extends, or None.

    Raises:
        Refused: `extend`, `src` or `namespace-packages` leads outside the
            repository, or `extend` names no regular file of it.
    """
    for key in FOLDER_KEYS:
        for item in table[key] if isinstance(table.get(key), list) else ():
            if isinstance(item, str):
                inside(item, path, key)
    if not isinstance(table.get(EXTEND), str):
        return None
    target = inside(table[EXTEND], path, EXTEND)
    if target in snapshot.irregular or target not in snapshot.files:
        raise Refused(f"{path}: {EXTEND} names no regular file of the repository")
    return target


def chain_of(config: str, snapshot) -> dict:
    """
    Args:
        config: A settings file.
        snapshot: Snapshot holding it.

    Returns:
        Every settings file ruff opens for it, itself first, as keys.

    Raises:
        Refused: See table_of and extended, or a file extends itself over
            any number of others.
    """
    chain = {}
    path = config
    while path is not None:
        if path in chain:
            raise Refused(f"{config}: {EXTEND} leads back to a file it started from")
        chain[path] = table_of(path, snapshot) or {}
        path = extended(chain[path], path, snapshot)
    return chain


def patterns_of(table: dict) -> set:
    """
    Args:
        table: The settings of one file.

    Returns:
        The patterns that select its files and its per-file ignores.
    """
    lint = table.get("lint")
    parts = (table, lint) if isinstance(lint, dict) else (table,)
    named = [part[key] for part in parts for key in PATTERN_KEYS if isinstance(part.get(key), (list, dict))]
    return {pattern for patterns in named for pattern in patterns if isinstance(pattern, str)}


def spellings(path: str, pattern: str) -> list:
    """
    Args:
        path: A settings file.
        pattern: A pattern of it.

    Returns:
        The patterns fnmatch reads the same way: one per choice of each
        `{a,b}`, with `!` for a negated class.

    Raises:
        Refused: They are too many to tell, or it escapes a character.
    """
    found = []
    left = [pattern.replace("[^", "[!")]
    while left:
        if "\\" in pattern or max(pattern.count("{"), pattern.count(","), len(found) + len(left)) > MOST_SPELLINGS:
            raise Refused(f"{path}: a pattern holds an escape or too many choices")
        spelling = left.pop()
        group = CHOICES.search(spelling)
        if group is None:
            found.append(spelling)
        else:
            left += [f"{spelling[: group.start()]}{choice}{spelling[group.end() :]}" for choice in group[1].split(",")]
    return found


def advanced(reached: set, token: str, text: str) -> set:
    """
    Args:
        reached: How many characters of the text the tokens before may match.
        token: The next token of a pattern.
        text: The text.

    Returns:
        How many they may match together with this one.
    """
    if token[0] == "*":
        return set(range(min(reached), len(text) + 1)) if reached else reached
    return {at + 1 for at in reached if at < len(text) and fnmatchcase(text[at], token)}


def swallows(spelling: str, place: str) -> bool:
    """
    Args:
        spelling: A pattern without a folder.
        place: The folder ruff finds the repository in, with a `/` at its end.

    Returns:
        Whether a beginning of the pattern matches the whole folder though it
        does not match a lone `/`. `*tmp*.py` would then match every Python
        file for the name of the folder alone, `*.py` for its own.
    """
    here, root = {0}, {0}
    for token in TOKEN.findall(spelling):
        here, root = advanced(here, token, place), advanced(root, token, "/")
        if not here:
            return False
        if len(place) in here and 1 not in root:
            return True
    return False


def spelled(path: str, snapshot) -> list:
    patterns = sorted(patterns_of(table_of(path, snapshot) or {}))
    return [spelling for pattern in patterns for spelling in spellings(path, pattern.removeprefix("!"))]


def swallowing(path: str, snapshot, folder: Path) -> bool:
    """
    Args:
        path: A settings file.
        snapshot: Snapshot holding it.
        folder: The working directory of a run.

    Returns:
        Whether one of its patterns swallows() that run's tree. Ruff matches
        one without a folder against the whole absolute path too.
    """
    return any("/" not in pattern and swallows(pattern, f"{folder / TREE}/") for pattern in spelled(path, snapshot))


def check_patterns(path: str, snapshot) -> None:
    """
    Args:
        path: A settings file.
        snapshot: Snapshot whose files ruff would match its patterns against.

    Raises:
        Refused: One means something else in the temporary folder than in the
            repository, or they are too long to tell. The random part of the
            folder is not known yet and counts as RANDOM.
    """
    patterns = spelled(path, snapshot)
    if sum(map(len, patterns)) > MOST_CHARACTERS:
        raise Refused(f"{path}: the patterns are too long")
    if any(OUTSIDE.match(pattern) for pattern in patterns):
        raise Refused(f"{path}: a pattern leaves the repository")
    if swallowing(path, snapshot, snapshot.root.parent / f"{gettempprefix()}{RANDOM}"):
        raise Refused(f"{path}: a pattern matches the temporary folder")


def check(config: str, snapshot) -> None:
    for path in chain_of(config, snapshot):
        kept(snapshot, ("patterns", path), partial(check_patterns, path, snapshot))


def refusal(config: str, snapshot) -> str | None:
    """
    Args:
        config: A settings file.
        snapshot: Snapshot holding it.

    Returns:
        Why ruff may not run with it, or None. Settings in a folder above
        the snapshot refuse all of them, since ruff climbs that far for the
        target version.
    """
    if any((folder / name).exists() for folder in snapshot.root.parents for name in NAMES):
        return ABOVE
    try:
        kept(snapshot, ("settings", config), partial(check, config, snapshot))
    except Refused as error:
        return str(error)
    return None


def outer_settings(config: str, snapshot) -> list:
    """
    Args:
        config: A settings file.
        snapshot: Snapshot holding it.

    Returns:
        The settings files of the folders above it, the closest first.
    """
    found = []
    while folder := posixpath.dirname(found[-1] if found else config):
        outer = settings_of(folder, snapshot, {})
        if outer is None:
            break
        found.append(outer)
    return found


def met_on_the_way(config: str, snapshot) -> list:
    """
    Args:
        config: A settings file ruff may run with.
        snapshot: Snapshot holding it.

    Returns:
        The settings files ruff meets on its way down to that one, itself
        last, since a folder their `exclude` names is never entered. A
        refused one and those above it are left out.
    """
    met = [config]
    for outer in outer_settings(config, snapshot):
        if refusal(outer, snapshot) is not None:
            break
        met.insert(0, outer)
    return met
