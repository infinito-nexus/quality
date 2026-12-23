import posixpath
import re

from quality.declared.pins import COMPOSE_NAME
from quality.gate import code_hit
from quality.generic.delivery import compose
from quality.generic.delivery.mounts import Tree, missing_sources
from quality.ruledata import require

OVERRIDE_NAME = re.compile(r"(?:.+\.)?override\.ya?ml", re.IGNORECASE)
YAML_SUFFIXES = (".yml", ".yaml")


def parsed_text(snapshot, path: str) -> str:
    """
    Args:
        snapshot: Snapshot holding the file.
        path: One of its files.

    Returns:
        Its text, a template's Jinja masked; empty for a binary file.
    """
    data = snapshot.text(path)
    return "" if data is None else snapshot.kind_map.parser_text(path, data.decode("utf-8", "replace"))


def per_text(rows_of):
    """
    Args:
        rows_of: Function from the parsed_text() of a file to the lines it
            holds a finding on.

    Returns:
        The builtin that applies it to every file of the rule.
    """

    def check(item, snapshot) -> list:
        return [code_hit(item.binding.rule, path, row, "", snapshot) for path in item.files for row in rows_of(parsed_text(snapshot, path))]

    return check


def bare_dollar(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its YAML files and templates.
        snapshot: Snapshot holding the files.

    Returns:
        One finding per line of compose.bare_dollars() in each file whose
        name is that of a compose file or whose services set an image or a
        build.
    """
    hits = []
    for path in item.files:
        text = parsed_text(snapshot, path)
        named = COMPOSE_NAME.fullmatch(snapshot.kind_map.layers(path)[-1].name)
        if named or any(service.defined() for service in compose.services(text)):
            hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in compose.bare_dollars(text)]
    return hits


def bind_missing(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose `env_files` setting names the files that set
            the variables of a compose file.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per line of missing_sources() in each compose file.
    """
    tree = Tree(snapshot, require(item.binding.settings, "env_files", f"enforcer of {item.binding.rule.id}"))
    hits = []
    for path in item.files:
        sources = compose.bind_sources(parsed_text(snapshot, path))
        rows = missing_sources(sources, posixpath.dirname(path), tree) if sources else []
        hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in rows]
    return hits


def override_undefined(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its YAML files.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per service of an override file that no compose file of
        the repository defines; none where the repository holds no compose
        file but overrides, since their base is elsewhere.
    """
    extended = {path: compose.services(parsed_text(snapshot, path)) for path in item.files if OVERRIDE_NAME.fullmatch(posixpath.basename(path))}
    if not any(extended.values()):
        return []
    defined = {}
    paths = [path for path in snapshot.paths() if path.endswith(YAML_SUFFIXES) and path not in snapshot.links]
    snapshot.export(paths)
    for path in paths:
        names = {service.name for service in compose.services(parsed_text(snapshot, path)) if service.defined()}
        defined.setdefault(OVERRIDE_NAME.fullmatch(posixpath.basename(path)) is None, set()).update(names)
    if not defined.get(True):
        return []
    known = set().union(*defined.values())
    return [
        code_hit(item.binding.rule, path, service.line, "", snapshot)
        for path, services in extended.items()
        for service in services
        if service.name not in known
    ]


BUILTINS = {
    "compose-build-host-network": per_text(compose.host_network_builds),
    "compose-bare-dollar": bare_dollar,
    "compose-bind-missing": bind_missing,
    "compose-override-undefined": override_undefined,
}
