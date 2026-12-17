import re
from itertools import islice

from quality.declared.ports import PATH, port_sources
from quality.gate import code_hit
from quality.port.places import port_places
from quality.linearglob import glob_spec
from quality.ruledata import gitignore_spec, require
from quality.version.checks import build_files

SHOWN = 3
ROLE = re.compile(r"(?:[^\n]*/)?roles/[^/\n]+/")


def listed(paths, count: int) -> str:
    """
    Args:
        paths: Files or line numbers in order, any iterable.
        count: How many `paths` yields.

    Returns:
        The first SHOWN of them, comma-separated, with how many more follow.
    """
    shown = list(islice(paths, SHOWN))
    rest = count - len(shown)
    return ", ".join(shown) + (f" and {rest} more" if rest > 0 else "")


def port_message(port: int, path: str, row: int, rows: dict, defined: list) -> str:
    """
    Args:
        port: The repeated port number.
        path: File of the finding.
        row: Line of the finding.
        rows: Each file naming the port, sorted, to its sorted lines there.
        defined: The port sources among them, sorted.

    Returns:
        The finding's message: the port sources to reference, or else the
        other lines of the same file and the other files naming the port, at
        most SHOWN of each named.
    """
    if defined:
        return f"port {port} is defined in {listed(defined, len(defined))}; reference it from there"
    lines = len(rows[path]) - 1
    files = len(rows) - 1
    shown = (str(other) for other in rows[path] if other != row)
    where = [f"on line{'s' * (lines > 1)} {listed(shown, lines)}"] if lines else []
    where += [f"in {listed((other for other in rows if other != path), files)}"] if files else []
    return f"port {port} also {' and '.join(where)}; define it once in an env file, ARG or ENV and reference it"


def duplicate_ports(item, snapshot) -> list:
    """
    Args:
        item: Bound rule; settings carry the `files` patterns of the config
            and build files, the `sources` patterns of the env files and
            the `declared_globs` bounds of the globs .quality/ports.yml
            lists.
        snapshot: Snapshot of the whole tree or index; the `sources` of its
            .quality/ports.yml add the repository's own port sources.

    Returns:
        One finding per line of a file of the run that names a port in a port
        context which two or more lines of one unit's config or build files
        or port sources name, in one file or in several, for the lowest such
        port of the line with the count of the others; a line of a port
        source, an env file or a declared one, is the port's one definition
        and never a finding.
    """
    rule = item.binding.rule
    declared = port_sources(snapshot, require(item.binding.settings, "declared_globs", f"enforcer of {rule.id}"))
    own = glob_spec(declared)
    sources = (gitignore_spec(require(item.binding.settings, "sources", f"enforcer of {rule.id}")), own)
    paths = snapshot.paths()
    files = port_files(item, paths, own)
    changed = set(item.files)
    alone = len({unit(path) for path in paths} - {""}) == 1
    rows = {}
    for port, places in sorted(port_places(snapshot, files, own).items()):
        for group in units(places, alone):
            for path, row, message in port_rows(port, group, sources, changed):
                rows.setdefault((path, row), [message, 0])[1] += 1
    return [code_hit(rule, path, row, row_message(*found), snapshot) for (path, row), found in sorted(rows.items())]


def port_files(item, paths: list, own) -> list:
    """
    Args:
        item: Bound rule whose `files` patterns name the config and build
            files.
        paths: Every file of the snapshot.
        own: Spec of the sources .quality/ports.yml declares.

    Returns:
        The config and build files, without .quality/ports.yml, which only
        selects the rule, then the declared sources outside them and the
        rule's excludes.
    """
    rule = item.binding.rule
    files = [path for path in build_files(item, paths, {}) if path != PATH]
    read = set(files)
    return files + [path for path in paths if path not in read and own.match_file(path) and not rule.excludes(path)]


def is_source(path: str, sources) -> bool:
    """
    Args:
        path: A file of the repository.
        sources: Specs of the port sources, each matched on its own so a
            declared exclusion never drops an env file.

    Returns:
        Whether any of them matches the file.
    """
    return any(spec.match_file(path) for spec in sources)


def unit(path: str) -> str:
    """
    Args:
        path: A file of the repository.

    Returns:
        The Ansible role directory holding it, `roles/<name>/` with the path
        before it, or "" for a file outside any role.
    """
    match = ROLE.match(path)
    return "" if match is None else match.group(0)


def units(places: dict, alone: bool) -> list:
    """
    Args:
        places: Each file naming a port, to its lines there.
        alone: Whether the repository holds exactly one role, which then
            shares its unit with the files outside any role.

    Returns:
        The places split by unit: a role's files are compared only with each
        other, so independent apps of one repository that pick the same
        port never match.
    """
    grouped = {}
    for path, lines in places.items():
        grouped.setdefault("" if alone else unit(path), {})[path] = lines
    return list(grouped.values())


def port_rows(port: int, places: dict, sources, changed: set) -> list:
    """
    Args:
        port: A port number.
        places: Each file naming the port, to its lines there.
        sources: Specs of the port sources, the env files and the declared
            ones, for is_source().
        changed: Files of the run.

    Returns:
        (path, row, message) per line of a changed file outside the port
        sources naming the port, when two or more lines name it, in one file
        or in several.
    """
    rows = {path: sorted(set(places[path])) for path in sorted(places)}
    if sum(len(lines) for lines in rows.values()) < 2:
        return []
    defined = [path for path in rows if is_source(path, sources)]
    return [
        (path, row, port_message(port, path, row, rows, defined))
        for path in rows
        if path in changed and path not in defined
        for row in rows[path]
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
