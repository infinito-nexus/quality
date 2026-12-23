from dataclasses import dataclass

from quality import QualityError
from quality.declared import document, known_keys, mapping_of

PATH = ".quality/agents.yml"
OPEN_SECRETS = "open_secrets"
SPARED = "spared"
FREE_REFS = "free_refs"
OPEN_LOCKS = "open_locks"
MERGE = "merge"
REMOVAL = "branch-deletion"
CAN_OPEN = (MERGE, REMOVAL)
LISTS = {OPEN_SECRETS: ("name", str.upper), SPARED: ("account", str.lower), FREE_REFS: ("ref", str), OPEN_LOCKS: ("lock", str)}
REASON = "reason"
REF_PREFIXES = ("refs/heads/", "refs/tags/")


@dataclass(frozen=True)
class Agents:
    """
    Args:
        open_secrets: Upper-case name of each secret that everyone who may
            push may read, to the reason the repository gives.
        spared: Lower-case login of each account that may pass the locks,
            that of an app ending in [bot], to that reason.
        free_refs: Pattern of full refs that everyone who may push may
            overwrite, move and delete, to that reason.
        open_locks: Each lock of CAN_OPEN the repository leaves open on
            purpose, to that reason.
    """

    open_secrets: dict
    spared: dict
    free_refs: dict
    open_locks: dict


def declared(content: dict) -> Agents:
    """
    Args:
        content: Content of .quality/agents.yml.

    Returns:
        What it declares.

    Raises:
        QualityError: It holds another key, an entry lacks its name or the
            reason or repeats a name, a ref is not a full one, or a lock is
            none of CAN_OPEN.
    """
    known_keys(content, tuple(LISTS), PATH)
    agents = Agents(**{name: entries(content.get(name), name, *form) for name, form in LISTS.items()})
    for ref in agents.free_refs:
        if not ref.startswith(REF_PREFIXES):
            raise QualityError(f"{PATH}: {FREE_REFS} names {ref}; start it with {' or '.join(REF_PREFIXES)}")
    for lock in agents.open_locks:
        if lock not in CAN_OPEN:
            raise QualityError(f"{PATH}: {OPEN_LOCKS} names {lock}; only {' and '.join(CAN_OPEN)} can stay open")
    return agents


def entries(listed, name: str, key: str, form) -> dict:
    """
    Args:
        listed: The value of one list of the file, None without it.
        name: The name of that list.
        key: The key that names an entry of it.
        form: Function from that name to the form in which it is compared.

    Returns:
        Each name in that form to its reason.
    """
    if listed is None:
        return {}
    if not isinstance(listed, list):
        raise QualityError(f"{PATH}: {name} must be a list")
    found = {}
    for index, entry in enumerate(listed, 1):
        value, reason = excepted(entry, (key, REASON), f"{PATH}: {name} entry {index}")
        if form(value) in found:
            raise QualityError(f"{PATH}: {name} names {form(value)} twice")
        found[form(value)] = reason
    return found


def excepted(entry, keys: tuple, where: str) -> list:
    if not isinstance(entry, dict):
        raise QualityError(f"{where} must hold {' and '.join(keys)}")
    known_keys(entry, keys, where)
    for key in keys:
        value = entry.get(key)
        if not isinstance(value, str) or not value.strip():
            raise QualityError(f"{where} is missing key {key!r}")
    return [entry[key].strip() for key in keys]


def switch_of(snapshot) -> Agents | None:
    """
    Args:
        snapshot: Snapshot of the checked side.

    Returns:
        What its .quality/agents.yml declares, or None without the file: no
        agent works in the repository.

    Raises:
        QualityError: The file is malformed.
    """
    content = document(snapshot, PATH)
    return None if content is None else declared(content)


def read_switch(data: bytes) -> Agents:
    return declared(mapping_of(data, PATH))
