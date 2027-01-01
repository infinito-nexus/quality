import re

from quality import QualityError
from quality.declared import document, known_keys
from quality.generic.documents.changelog import NUMBERS, archived, plain, rank, released
from quality.generic.documents.markup.addresses import document_text
from quality.generic.documents.update import Found, holds, padded

NAME = "CHANGELOG.md"
SETTINGS = ".quality/changelog.yml"
FROM = "from"
COMPLETE = re.compile(r"\d{1,18}(?:\.\d{1,18})+[\w.+~-]*")
WRITTEN = re.compile(r"[\"']?from[\"']?[ \t]*:")


def age(version: str) -> tuple:
    """
    Args:
        version: Any version, such as `2.0`.

    Returns:
        A key that sorts releases by age, numbers left out counting as 0 and
        a pre-release before its release.
    """
    numbers, complete = rank(plain(version))
    return padded(numbers), complete


def first_release(snapshot) -> str | None:
    """
    Args:
        snapshot: Snapshot of one side.

    Returns:
        The first release its changelog holds in the new form, None where no
        setting names one.

    Raises:
        QualityError: The setting is no version, a number YAML shortens such
            as 1.10, or the file holds another key.
    """
    declared = document(snapshot, SETTINGS)
    if not declared:
        return None
    known_keys(declared, (FROM,), SETTINGS)
    version = declared[FROM]
    if not isinstance(version, str) or COMPLETE.fullmatch(version) is None:
        raise QualityError(f"{SETTINGS}: {FROM} must name a release with all its numbers, such as 1.2.3")
    return version


def text_of(snapshot) -> str:
    return document_text(NAME, snapshot) or ""


def next_release(version: str) -> str:
    """
    Args:
        version: The newest release.

    Returns:
        The smallest version the next one can have.
    """
    *front, last = NUMBERS.match(plain(version))[0].split(".")
    return ".".join([*front, str(int(last) + 1)])


def unstarted(snapshot, _setting) -> list:
    known = released(text_of(snapshot))
    if first_release(snapshot) is not None or not known:
        return []
    return [Found(NAME, None, f"{FROM}: {next_release(max(known, key=age))}")]


def passed(before, version: str, setting) -> list:
    """
    Args:
        before: Snapshot of a parent.
        version: The first release in the new form after the change.
        setting: Reader of the rule's settings.

    Returns:
        The releases of the parent that were judged there and are older than
        that version, by age.
    """
    try:
        start = first_release(before) if holds(before, setting("update"), SETTINGS) else None
    except QualityError:
        return []
    if start is None:
        return []
    known = released(text_of(before)) | archived(before.paths(), setting("archive"))
    return sorted((found for found in known if age(start) <= age(found) < age(version)), key=age)


def raised(snapshot, setting) -> list:
    version = first_release(snapshot)
    parents = snapshot.before() if version is not None else []
    skipped = [passed(parent, version, setting) for parent in parents]
    if not skipped or not all(skipped):
        return []
    row = next((row for row, line in enumerate(snapshot.lines(SETTINGS), start=1) if WRITTEN.match(line)), None)
    return [Found(SETTINGS, row, skipped[0][0])]
