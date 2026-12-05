from itertools import islice

from quality.gate import code_hit
from quality.port.places import port_places
from quality.ruledata import gitignore_spec, require
from quality.version.checks import build_files

SHOWN = 3


def listed(paths, count: int) -> str:
    """
    Args:
        paths: Files in order, any iterable.
        count: How many files `paths` yields.

    Returns:
        The first SHOWN files, comma-separated, with how many more follow.
    """
    shown = list(islice(paths, SHOWN))
    rest = count - len(shown)
    return ", ".join(shown) + (f" and {rest} more" if rest > 0 else "")


def port_message(port: int, path: str, files: list, defined: list) -> str:
    """
    Args:
        port: The repeated port number.
        path: File of the finding.
        files: Each file naming the port, sorted.
        defined: The env files among them, sorted.

    Returns:
        The finding's message: the env files to reference, or the other files
        when no env file defines the port, at most SHOWN of them named.
    """
    if defined:
        return f"port {port} is defined in {listed(defined, len(defined))}; reference it from there"
    others = (other for other in files if other != path)
    return f"port {port} also in {listed(others, len(files) - 1)}; define it once in an env file"


def duplicate_ports(item, snapshot) -> list:
    """
    Args:
        item: Bound rule; settings carry the `files` patterns of the config
            and build files and the `sources` patterns of the env files.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per line of a file of the run that names a port in a port
        context which two or more config or build files name, for the lowest
        such port of the line with the count of the others; a line of an env
        file is the port's one definition and never a finding.
    """
    rule = item.binding.rule
    sources = gitignore_spec(require(item.binding.settings, "sources", f"enforcer of {rule.id}"))
    changed = set(item.files)
    rows = {}
    for port, places in sorted(port_places(snapshot, build_files(item, snapshot.paths(), {})).items()):
        for path, row, message in port_rows(port, places, sources, changed):
            rows.setdefault((path, row), [message, 0])[1] += 1
    return [code_hit(rule, path, row, row_message(*found), snapshot) for (path, row), found in sorted(rows.items())]


def port_rows(port: int, places: dict, sources, changed: set) -> list:
    """
    Args:
        port: A port number.
        places: Each file naming the port, to its lines there.
        sources: Spec of the env files that may define a port.
        changed: Files of the run.

    Returns:
        (path, row, message) per line of a changed file outside the env files
        naming the port, when two or more files name it.
    """
    files = sorted(places)
    if len(files) < 2:
        return []
    defined = [path for path in files if sources.match_file(path)]
    return [
        (path, row, port_message(port, path, files, defined))
        for path in files
        if path in changed and not sources.match_file(path)
        for row in sorted(set(places[path]))
    ]


def row_message(message: str, ports: int) -> str:
    """
    Args:
        message: Message of the line's lowest repeated port.
        ports: How many repeated ports the line names.

    Returns:
        The message, with how many more repeated ports the line names.
    """
    more = ports - 1
    return message + (f"; {more} more repeated ports on this line" if more else "")


BUILTINS = {"duplicate-port": duplicate_ports}
