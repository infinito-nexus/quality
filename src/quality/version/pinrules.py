import posixpath
import re

import yaml

from quality.declared import pinfile
from quality.declared.pins import (
    COMPOSE,
    CONTAINER,
    DECLARED,
    DOCKERFILE,
    USES,
    Pin,
    discover,
    image_parts,
)
from quality.gate import code_hit
from quality.ruledata import require

FLOATING = frozenset({"latest", "stable", "edge", "main", "master", "nightly", "lts", "current", "rolling"})
DEPENDABOT = (".github/dependabot.yml", ".github/dependabot.yaml")
ECOSYSTEMS = {DOCKERFILE: "docker", COMPOSE: "docker-compose", CONTAINER: "github-actions", USES: "github-actions"}
IMAGE_ORIGINS = (DOCKERFILE, COMPOSE, CONTAINER, DECLARED)
DIGIT = re.compile(r"\d")


def pin_class(pin: Pin) -> str | None:
    """
    Args:
        pin: One pin of an image.

    Returns:
        What keeps its tag from naming one release: untagged, a floating
        tag, or a tag without a digit; None for a pin that names a release
        or sits on a digest alone.
    """
    if pin.version is None:
        return None if pin.digest else "no tag"
    if pin.version.lower() in FLOATING:
        return f"floating tag {pin.version}"
    if not DIGIT.search(pin.version):
        return f"tag {pin.version} names no version"
    return None


def built_images(data: bytes) -> set:
    """
    Args:
        data: Content of a compose file.

    Returns:
        The image names of its services that also set a build, which name
        what the build produces and pin nothing; merge keys are resolved.
    """
    try:
        document = yaml.safe_load(data)
    except yaml.YAMLError:
        return set()
    services = document.get("services") if isinstance(document, dict) else None
    return {
        image_parts(service["image"])[0]
        for service in (services.values() if isinstance(services, dict) else ())
        if isinstance(service, dict) and "build" in service and isinstance(service.get("image"), str)
    }


def image_pin_class(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose files are the files of the run.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per unwaived image pin of a file of the run whose
        pin_class() names a problem.
    """
    built = {}
    hits = []
    for pin in run_pins(item, snapshot):
        problem = pin_class(pin)
        local = pin.origin == COMPOSE and pin.name in built.setdefault(pin.path, built_images(snapshot.data(pin.path)))
        if pin.origin in IMAGE_ORIGINS and problem is not None and not local:
            hits.append(code_hit(item.binding.rule, pin.path, pin.line, problem, snapshot))
    return hits


def every_pin(snapshot) -> list:
    """
    Args:
        snapshot: Snapshot of the whole tree or index.

    Returns:
        discover() over all of its files, run once for all pin rules. It
        reads the files outside the run as well, since one that nests too
        deep to parse stops the check.
    """
    if not snapshot.pin_cache:
        snapshot.pin_cache.append(discover(snapshot, snapshot.paths()))
    return snapshot.pin_cache[0]


def run_pins(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose files are the files of the run and whose
            `local_tags` setting lists the tags of images built on the
            machine, which no registry serves.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        The unwaived pins of the files of the run whose tag is no local tag.
    """
    local = set(require(item.binding.settings, "local_tags", f"enforcer of {item.binding.rule.id}"))
    changed = set(item.files)
    return [
        pin
        for pin in every_pin(snapshot)
        if pin.path in changed and not pin.waived and pin.version not in local
    ]


def directory_regex(pattern: str) -> re.Pattern:
    """
    Args:
        pattern: A `directory` value of dependabot.yml, `*` for one folder
            level and `**` for any depth.

    Returns:
        The expression a directory without leading or trailing slash matches.
    """
    folder = pattern.strip("/")
    parts = re.split(r"(\*\*/|\*\*|\*)", folder)
    expressions = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}
    return re.compile("".join(expressions.get(part) or re.escape(part) for part in parts))


def watched_folders(data: bytes) -> dict:
    """
    Args:
        data: Content of dependabot.yml.

    Returns:
        Each package ecosystem to the expressions of the directories it
        watches; empty where the file is no valid update list.
    """
    try:
        document = yaml.safe_load(data)
    except yaml.YAMLError:
        return {}
    updates = document.get("updates") if isinstance(document, dict) else None
    watched = {}
    for entry in updates if isinstance(updates, list) else []:
        if not isinstance(entry, dict) or not isinstance(entry.get("package-ecosystem"), str):
            continue
        folders = entry.get("directories") if isinstance(entry.get("directories"), list) else [entry.get("directory")]
        watched.setdefault(entry["package-ecosystem"], []).extend(directory_regex(folder) for folder in folders if isinstance(folder, str))
    return watched


def watched(pin: Pin, folders: dict) -> bool:
    """
    Args:
        pin: One pin.
        folders: watched_folders() of the repository.

    Returns:
        Whether a Dependabot update of the pin's ecosystem covers the folder
        of its file; a workflow pin counts as covered by a github-actions
        update of the root. A declared pin is never watched.
    """
    ecosystem = ECOSYSTEMS.get(pin.origin)
    if ecosystem is None:
        return False
    folder = "" if pin.origin in (CONTAINER, USES) else posixpath.dirname(pin.path)
    return any(expression.fullmatch(folder) for expression in folders.get(ecosystem, []))


def unwatched_pin(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose files are the files of the run.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per unwaived pin of a file of the run that no
        Dependabot update covers. Without a dependabot.yml there is none:
        repo.bots.missing-config reports the missing file.
    """
    configs = [path for path in DEPENDABOT if path in snapshot.files]
    if not configs:
        return []
    folders = watched_folders(snapshot.data(configs[0]))
    return [
        code_hit(item.binding.rule, pin.path, pin.line, pin.origin, snapshot)
        for pin in run_pins(item, snapshot)
        if not watched(pin, folders)
    ]


def misplaced_waivers(lines: list, pin_rows: set, marker: re.Pattern) -> list:
    """
    Args:
        lines: The lines of a file.
        pin_rows: The lines its pins sit on.
        marker: The waiver marker.

    Returns:
        The lines holding the marker that neither sit on a pin's line nor
        directly above one, blank lines between them aside.
    """
    found = []
    for index, text in enumerate(lines, start=1):
        if marker.search(text) and index not in pin_rows:
            below = next((number for number, line in enumerate(lines[index:], start=index + 1) if line.strip()), None)
            if below not in pin_rows:
                found.append(index)
    return found


def waiver_placement(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose files are the files of the run.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per waiver marker of .quality/pins.yml, in a file that
        holds pins or that a source names, which waives no pin. None
        without a marker.
    """
    declared = pinfile.read(snapshot)
    if declared is None or declared.waiver is None:
        return []
    pins = every_pin(snapshot)
    hits = []
    for path in sorted(set(item.files)):
        data = snapshot.text(path)
        if data is not None and holds_pins(path, pins, declared):
            rows = {pin.line for pin in pins if pin.path == path}
            lines = data.decode("utf-8", "replace").split("\n")
            hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in misplaced_waivers(lines, rows, declared.waiver)]
    return hits


def holds_pins(path: str, pins: list, declared) -> bool:
    """
    Args:
        path: A file of the run.
        pins: Every pin of the snapshot.
        declared: The parsed .quality/pins.yml.

    Returns:
        Whether the file holds a pin or is one a source of the file names.
    """
    return any(pin.path == path for pin in pins) or any(source.files.match_file(path) for source in declared.sources)


BUILTINS = {
    "image-pin-class": image_pin_class,
    "unwatched-pin": unwatched_pin,
    "waiver-placement": waiver_placement,
}
