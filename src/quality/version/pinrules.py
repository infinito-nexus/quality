import posixpath
import re

import yaml

from quality.declared import pinfile
from quality.declared.dependabot import CONFIGS, updates
from quality.declared.pinfile import DECLARED, UPDATED
from quality.declared.pins import (
    COMPOSE,
    CONTAINER,
    DOCKERFILE,
    USES,
    Pin,
    discover,
    image_parts,
)
from quality.gate import code_hit
from quality.ruledata import require
from quality.uniqueyaml import load_yaml

FLOATING = frozenset({"latest", "stable", "edge", "main", "master", "nightly", "lts", "current", "rolling"})
ECOSYSTEMS = {DOCKERFILE: "docker", COMPOSE: "docker-compose", CONTAINER: "github-actions", USES: "github-actions"}
IMAGE_ORIGINS = (DOCKERFILE, COMPOSE, CONTAINER, DECLARED, UPDATED)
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


def pulled(name: str, tag: str | None, digest: str | None) -> tuple:
    """
    Args:
        name: Name of an image.
        tag: Its tag, or None.
        digest: Its digest, or None.

    Returns:
        The three as Docker reads them: `latest` where the reference names
        neither a tag nor a digest.
    """
    return name, tag if tag or digest else "latest", digest


def built_images(data: bytes) -> set:
    """
    Args:
        data: Content of a compose file.

    Returns:
        pulled() of the images and `tags` of its services that set a build,
        which name what the build produces and pin nothing; merge keys are
        resolved.
    """
    try:
        document = load_yaml(data)
    except yaml.YAMLError:
        return set()
    services = document.get("services") if isinstance(document, dict) else None
    return {
        pulled(*image_parts(name))
        for service in (services.values() if isinstance(services, dict) else ())
        if isinstance(service, dict) and "build" in service
        for name in [service.get("image"), *build_tags(service["build"])]
        if isinstance(name, str)
    }


def build_tags(build) -> list:
    """
    Args:
        build: Value of a service's `build` key.

    Returns:
        The further names it gives the image.
    """
    tags = build.get("tags") if isinstance(build, dict) else None
    return tags if isinstance(tags, list) else []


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
        if pin.origin == COMPOSE and pin.path not in built:
            built[pin.path] = built_images(snapshot.data(pin.path))
        local = pin.origin == COMPOSE and pulled(pin.name, pin.version, pin.digest) in built[pin.path]
        if pin.origin in IMAGE_ORIGINS and problem is not None and not local:
            hits.append(code_hit(item.binding.rule, pin.path, pin.line, problem, snapshot))
    return hits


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
        for pin in discover(snapshot, snapshot.paths())
        if pin.path in changed and not pin.waived and pin.version not in local
    ]


def watched(pin: Pin, found: dict) -> bool:
    """
    Args:
        pin: One pin.
        found: The updates() of the repository's dependabot.yml.

    Returns:
        Whether a Dependabot update of the pin's ecosystem covers the folder
        of its file; a workflow pin counts as covered by a github-actions
        update of the root. A declared pin is watched only where a key of
        its source's `updater` stands beside it.
    """
    ecosystem = ECOSYSTEMS.get(pin.origin)
    if ecosystem is None:
        return pin.origin == UPDATED
    folder = "" if pin.origin in (CONTAINER, USES) else posixpath.dirname(pin.path)
    return ecosystem in found and found[ecosystem].folders.holds(folder)


def unwatched_pin(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose files are the files of the run.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per unwaived pin of a file of the run that no
        Dependabot update covers. An image tag that names no release moves
        by itself and is left to version.image-pin-class. Without a
        dependabot.yml there is none, nor with one updates() does not read:
        repo.bots.missing-config and repo.bots.dependabot-coverage report
        those.
    """
    configs = [path for path in CONFIGS if path in snapshot.files]
    if not configs:
        return []
    found = updates(snapshot.data(configs[0]))
    if found is None:
        return []
    return [
        code_hit(item.binding.rule, pin.path, pin.line, pin.origin, snapshot)
        for pin in run_pins(item, snapshot)
        if (pin.origin == USES or pin_class(pin) is None) and not watched(pin, found)
    ]


def misplaced_waivers(lines: list, pin_rows: set, marker: pinfile.Marker) -> list:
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
    below = None
    for index in range(len(lines), 0, -1):
        text = lines[index - 1]
        if marker.marks(text) and pin_rows.isdisjoint((index, below)):
            found.append(index)
        below = index if text.strip() else below
    return found[::-1]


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
    pins = discover(snapshot, snapshot.paths())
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
