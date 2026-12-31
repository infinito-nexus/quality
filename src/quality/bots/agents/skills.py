import posixpath
import re
from pathlib import Path

import yaml

from quality import QualityError
from quality.declared import document, known_keys
from quality.declared.reader import Unfit, built, read
from quality.ruledata import BOTS_FILE, read_yaml, require
from quality.yamltree import YAML_LOADER, TooLarge

PATH = ".quality/skills.yml"
PREFIX = "prefix"
SOURCE = "skills"
PAGE = "SKILL.md"
INSTALLED = (".claude/skills", ".agents/skills", ".codex/skills")
NAME, DESCRIPTION = "name", "description"
SKILL_FORM, LINES, CHARACTERS = "skill_form", "lines", "characters"
NAME_FORM = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
PREFIX_FORM = re.compile(r"(?:[a-z0-9]+-)+")
FENCE = b"---"
NO_FRONT = "has no YAML frontmatter between a first line --- and a second one"
BYTE_ORDER = b"\xef\xbb\xbf"
MARKED = "begins with a byte order mark, so a program may not find its frontmatter"
NO_YAML = "the frontmatter is no valid YAML or repeats a key"


def skill_limits(rules_dir: Path) -> dict:
    """
    Args:
        rules_dir: Directory holding rules/bots.yml.

    Returns:
        The most LINES a PAGE holds, and the most CHARACTERS of each key of
        its frontmatter that has a limit.
    """
    return require(read_yaml(rules_dir / BOTS_FILE), SKILL_FORM, BOTS_FILE)


def folders(tracked: frozenset) -> dict:
    """
    Args:
        tracked: Every path of one side.

    Returns:
        Name of each folder right below SOURCE to whether it holds a PAGE;
        empty while none does, since the repository then holds no skills.
    """
    split = [path.split("/", 2) for path in tracked if path.startswith(f"{SOURCE}/")]
    found = {parts[1]: False for parts in split if len(parts) > 2}
    found.update({parts[1]: True for parts in split if parts[2:] == [PAGE]})
    return found if any(found.values()) else {}


def front_of(data: bytes) -> bytes | None:
    """
    Args:
        data: Content of a PAGE.

    Returns:
        Its frontmatter behind a blank line, so that its lines keep their
        numbers, None where no FENCE opens or closes it.
    """
    first, *rest = data.split(b"\n")
    end = next((index for index, line in enumerate(rest) if line.rstrip() == FENCE), None)
    return None if first.rstrip() != FENCE or end is None else b"\n".join((b"", *rest[:end], b""))


def fields_of(front: bytes, path: str) -> tuple:
    """
    Args:
        front: The front_of() a PAGE.
        path: Path of the PAGE, for the error.

    Returns:
        Its mapping, and the line of each of its keys.

    Raises:
        QualityError: It holds a tag or no mapping, or see reader.read().
        yaml.YAMLError: It is no valid YAML or repeats a key.
    """

    def take(loader, root) -> tuple:
        for token in yaml.scan(front, Loader=YAML_LOADER):
            if isinstance(token, yaml.TagToken):
                raise Unfit(token, "a tag stands in the frontmatter")
        found = built(loader, root)
        if not isinstance(found, dict):
            raise QualityError(f"{path} holds no mapping in its frontmatter")
        return found, {key.value: key.start_mark.line + 1 for key, _value in root.value if isinstance(key, yaml.ScalarNode)}

    return read(front, path, False, take)


def text_fault(key: str, value, most: int) -> str | None:
    """
    Args:
        key: A key of the frontmatter.
        value: What it holds for it.
        most: How many characters it may hold.

    Returns:
        What is wrong with its form, None when nothing is.
    """
    if not isinstance(value, str):
        return f"{key} is no text" if value is not None else f"{key} is empty"
    if not value.strip():
        return f"{key} is empty"
    if len(value) > most:
        return f"{key} holds {len(value)} characters, the most is {most}"
    if key == NAME and not NAME_FORM.fullmatch(value):
        return f"{key} may hold only a to z, 0 to 9 and single hyphens between them"
    return None


def field_faults(fields: dict, lines: dict, folder: str, characters: dict) -> list:
    """
    Args:
        fields: The frontmatter of a PAGE.
        lines: The line of each of its keys.
        folder: Name of its folder.
        characters: The CHARACTERS of skill_limits().

    Returns:
        (line, what is wrong) per key that breaks the form.
    """
    found = [(1, f"{key} is missing") for key in (NAME, DESCRIPTION) if key not in fields]
    held = [(key, text_fault(key, fields[key], most)) for key, most in characters.items() if key in fields]
    found += [(lines[key], fault) for key, fault in held if fault is not None]
    if (NAME, None) in held and fields[NAME] != folder:
        found.append((lines[NAME], f"{NAME} is not the one of its folder"))
    return found


def page_faults(data: bytes, path: str, folder: str, characters: dict) -> list:
    """
    Args:
        data: Content of a PAGE.
        path: Its path.
        folder: Name of its folder.
        characters: As for field_faults().

    Returns:
        (line or None, what is wrong) of its frontmatter.
    """
    front = front_of(data)
    if front is None:
        return [(None, MARKED if data.startswith(BYTE_ORDER) else NO_FRONT)]
    try:
        return field_faults(*fields_of(front, path), folder, characters)
    except QualityError as error:
        return [(None, str(error).removeprefix(path).strip())]
    except TooLarge as error:
        return [(None, f"the frontmatter {error}")]
    except yaml.YAMLError:
        return [(None, NO_YAML)]


def form_faults(snapshot, limits: dict) -> list:
    """
    Args:
        snapshot: Snapshot of one side.
        limits: The skill_limits().

    Returns:
        (path, line or None, what is wrong) per fault in the form of its
        skills.
    """
    found = []
    for folder, paged in sorted(folders(snapshot.tracked).items()):
        path = f"{SOURCE}/{folder}/{PAGE}"
        if not paged:
            found.append((f"{SOURCE}/{folder}", None, f"holds no {PAGE}"))
        elif path in snapshot.files:
            lines = snapshot.line_count(path)
            if lines > limits[LINES]:
                found.append((path, None, f"holds {lines} lines, the most is {limits[LINES]}; move the rest into a file beside it"))
            found += [(path, line, fault) for line, fault in page_faults(snapshot.data(path), path, folder, limits[CHARACTERS])]
    return found


def leads_home(snapshot, path: str) -> bool:
    """
    Args:
        snapshot: Snapshot of one side.
        path: One of its paths.

    Returns:
        Whether it is a link to SOURCE or into it.
    """
    if path not in snapshot.links:
        return False
    target = snapshot.data(path).decode("utf-8", "replace")
    return posixpath.normpath(posixpath.join(posixpath.dirname(path), target)).split("/")[0] == SOURCE


def holds_skills(snapshot, path: str) -> bool:
    """
    Args:
        snapshot: Snapshot of one side.
        path: One of its links.

    Returns:
        Whether it stands for a folder above a place of INSTALLED and leads
        to one with tracked skills that are not those of SOURCE.
    """
    if f"{path}/{SOURCE}" not in INSTALLED:
        return False
    target = snapshot.data(path).decode("utf-8", "replace")
    skills = posixpath.normpath(posixpath.join(target, SOURCE))
    return skills != SOURCE and any(tracked.startswith(f"{skills}/") for tracked in snapshot.tracked)


def installed_faults(snapshot) -> list:
    """
    Args:
        snapshot: Snapshot of one side.

    Returns:
        (path, None, what is wrong) per path at or below a place of INSTALLED
        that is no link to the skills of the repository, and per folder above
        one that is a link to other skills.
    """
    placed = sorted(path for path in snapshot.tracked if path in INSTALLED or path.startswith(tuple(f"{place}/" for place in INSTALLED)))
    placed += sorted(path for path in snapshot.links if holds_skills(snapshot, path))
    return [(path, None, f"lies where skills are installed; keep it below {SOURCE}/ or link there") for path in placed if not leads_home(snapshot, path)]


def shared_start(names: list) -> str:
    """
    Args:
        names: Names of the skill folders.

    Returns:
        The longest start all of them share that is a prefix, or what to put
        in its place.
    """
    shared = posixpath.commonprefix(names)
    found = PREFIX_FORM.match(shared)
    return found[0] if found else "<the start all skill folders of this repository share>-"


def declared_prefix(snapshot) -> str | None:
    """
    Args:
        snapshot: Snapshot of one side.

    Returns:
        The prefix its PATH names, None without one.

    Raises:
        QualityError: The file is malformed or its prefix is no name with a
            hyphen at the end.
    """
    content = document(snapshot, PATH)
    if not content:
        return None
    known_keys(content, (PREFIX,), PATH)
    prefix = content[PREFIX]
    if not isinstance(prefix, str) or not PREFIX_FORM.fullmatch(prefix):
        raise QualityError(f"{PATH}: {PREFIX} must be lower-case words and numbers, each with a hyphen behind it, such as `my-project-`")
    return prefix


def prefix_faults(names: list, prefix: str | None) -> list:
    """
    Args:
        names: Names of the skill folders.
        prefix: The declared_prefix().

    Returns:
        (path, None, what is wrong) per folder with another start, or once
        for skills without a prefix.
    """
    if names and prefix is None:
        return [(PATH, None, f"names no prefix of the skills; add the line `{PREFIX}: {shared_start(names)}`")]
    return [(f"{SOURCE}/{name}", None, f"does not start with the prefix of {PATH}") for name in names if not name.startswith(prefix)]


def place_faults(snapshot, head_side: bool) -> list:
    """
    Args:
        snapshot: Snapshot of one side.
        head_side: True for the checked side, whose malformed PATH stops the
            check; that of the other side names no prefix.

    Returns:
        (path, None, what is wrong) per fault in the place or the prefix of
        its skills.

    Raises:
        QualityError: See declared_prefix().
    """
    try:
        prefix = declared_prefix(snapshot)
    except QualityError:
        if head_side:
            raise
        prefix = None
    return installed_faults(snapshot) + prefix_faults(sorted(folders(snapshot.tracked)), prefix)
