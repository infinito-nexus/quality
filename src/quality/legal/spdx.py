import re

from quality import QualityError, declared
from quality.ruledata import require

TOKEN = re.compile(r"\(|\)|[^\s()]+")
LICENSE_ID = re.compile(r"(?:DocumentRef-[A-Za-z0-9.-]+:)?(?:LicenseRef-)?[A-Za-z0-9][A-Za-z0-9.+-]*")
OPERATORS = {"AND", "OR", "WITH"}
WORDS = re.compile(r"(?i)^the\s+|(?<!\s)\s+licen[cs]e$")
PARENTHESES = {"(", ")"}
CONFIG_LISTS = ("allow", "deny", "vendored")
CONFIG_FLAGS = ("reuse",)


def license_ids(expression: str) -> set:
    """
    Args:
        expression: SPDX licence expression.

    Returns:
        Every licence and exception id it names.
    """
    return {token for token in TOKEN.findall(expression) if token.upper() not in OPERATORS and token not in PARENTHESES}


def expression_of(value) -> str | None:
    """
    Args:
        value: A licence field as a manifest or lockfile holds it.

    Returns:
        One SPDX expression: a list is a choice among its licences, as
        composer records it. None for anything but a non-empty string or a
        non-empty list of strings.
    """
    return joined(value, "OR")


def joined(value, operator: str) -> str | None:
    """
    Args:
        value: A licence field: one expression or a list of them.
        operator: AND when every listed licence applies, OR for a choice.

    Returns:
        One SPDX expression with each listed one in parentheses; None for
        anything but a non-empty string or a non-empty list of strings.
    """
    if isinstance(value, list) and value and all(isinstance(item, str) for item in value):
        return f" {operator} ".join(f"({item})" for item in value)
    return value if isinstance(value, str) and value else None


def well_formed(expression: str, unknown: set) -> bool:
    """
    Args:
        expression: A licence expression as a registry returned it.
        unknown: Casefolded values registries give where they know no SPDX
            licence, such as noassertion.

    Returns:
        True when it parses and every id it names has the SPDX id form and
        is none of those values.
    """
    ids = license_ids(expression)
    spdx = all(LICENSE_ID.fullmatch(item) and item.casefold() not in unknown for item in ids)
    return spdx and allowed(expression, set()) is not None


def agrees(expression: str, own: bool, project: tuple) -> bool | None:
    """
    Args:
        expression: SPDX licence expression a file declares.
        own: Whether the file declares it for itself, not for a part of it.
        project: The casefolded ids of the project licence, those and the
            other ones that may be distributed with it, and whether an
            allowlist names these.

    Returns:
        False when it needs a licence outside the allowlist, or when an own
        one names no id of the project licence, an allowed one or not. None
        when it does not parse or needs another licence no allowlist judges.
        Ids count in any case, and `MIT License` as `MIT`.
    """
    ids, permitted, listed = project
    text = WORDS.sub("", expression).casefold()
    if own and license_ids(text).isdisjoint(ids):
        return False
    verdict = allowed(text, permitted)
    return verdict if listed or verdict else None


def allowed(expression: str, allow: set) -> bool | None:
    """
    Args:
        expression: SPDX licence expression, such as `MIT OR (GPL-3.0-only AND ISC)`.
        allow: Licence ids that may be distributed with the project.

    Returns:
        True when one choice the expression offers needs only allowed
        licences (an exception after WITH counts as its licence), False when
        none does, None when the expression does not parse or nests deeper
        than Python follows.
    """
    tokens = TOKEN.findall(expression)[::-1]
    try:
        verdict = disjunction(tokens, allow)
    except (IndexError, RecursionError, ValueError):
        return None
    return None if tokens else verdict


def disjunction(tokens: list, allow: set) -> bool:
    verdict = conjunction(tokens, allow)
    while tokens and tokens[-1].upper() == "OR":
        tokens.pop()
        right = conjunction(tokens, allow)
        verdict = verdict or right
    return verdict


def conjunction(tokens: list, allow: set) -> bool:
    verdict = operand(tokens, allow)
    while tokens and tokens[-1].upper() == "AND":
        tokens.pop()
        right = operand(tokens, allow)
        verdict = verdict and right
    return verdict


def operand(tokens: list, allow: set) -> bool:
    """
    Args:
        tokens: The tokens still to read, the next one last; those of the
            operand are taken off.
        allow: As for allowed().

    Returns:
        Whether the licence, or the expression in parentheses, is allowed.

    Raises:
        IndexError: The expression ends too early.
        ValueError: No licence stands where one must.
    """
    first = tokens.pop()
    if first == "(":
        verdict = disjunction(tokens, allow)
        if tokens.pop() != ")":
            raise ValueError("unbalanced")
        return verdict
    if first in PARENTHESES or first.upper() in OPERATORS:
        raise ValueError("no licence id")
    if tokens and tokens[-1].upper() == "WITH":
        tokens.pop()
        exception = tokens.pop()
        if exception in PARENTHESES or exception.upper() in OPERATORS:
            raise ValueError("no exception id")
    return first in allow


def nearest_license(snapshot, path: str, names: list) -> str | None:
    """
    Args:
        snapshot: Snapshot holding the files.
        path: File relative to the snapshot root.
        names: File names a licence file goes by, such as LICENSE.

    Returns:
        The licence file in the path's folder or in the nearest folder
        above it, the root included, or None.
    """
    parts = path.split("/")[:-1]
    for depth in range(len(parts), -1, -1):
        folder = "/".join(parts[:depth])
        for name in names:
            candidate = f"{folder}/{name}" if folder else name
            if candidate in snapshot.files:
                return candidate
    return None


def family_of(snapshot, license_path: str, licenses: dict) -> str | None:
    """
    Args:
        snapshot: Snapshot holding the licence file.
        license_path: The licence file.
        licenses: Licence name to its `text` pattern and its SPDX `ids`.

    Returns:
        The first licence whose text pattern the file holds, or None.
    """
    data = snapshot.text(license_path)
    text = "" if data is None else data.decode("utf-8", "replace")
    for family, entry in licenses.items():
        if re.search(require(entry, "text", f"licence {family}"), text):
            return family
    return None


def project_license(snapshot, path: str, project: dict) -> tuple:
    """
    Args:
        snapshot: Snapshot holding the files.
        path: File whose project is asked for.
        project: The `project` settings: licence file `files` and `licenses`.

    Returns:
        (licence file or None, licence name or None) of the nearest licence file.
    """
    found = nearest_license(snapshot, path, require(project, "files", "project settings"))
    if found is None:
        return None, None
    return found, family_of(snapshot, found, require(project, "licenses", "project settings"))


def config(snapshot, name: str) -> dict:
    """
    Args:
        snapshot: Snapshot of one side.
        name: Path of the repository's legal settings, `.quality/legal.yml`.

    Returns:
        Its mapping: `allow` and `deny` (licence ids that widen and narrow the
        project's default allowlist), `vendored` (folders that need a licence
        file) and `reuse` (true opts into REUSE); empty without the file.

    Raises:
        QualityError: The file is a link or over the size limit, is no valid
            YAML, or sets another key or type.
    """
    document = declared.document(snapshot, name)
    if document is None:
        return {}
    if not all(valid_setting(key, value) for key, value in document.items()):
        raise QualityError(f"{name} may only set {', '.join(CONFIG_LISTS)} (lists of strings) and reuse (true or false)")
    return document


def valid_setting(key, value) -> bool:
    if key in CONFIG_FLAGS:
        return type(value) is bool
    return key in CONFIG_LISTS and isinstance(value, list) and all(type(item) is str for item in value)
