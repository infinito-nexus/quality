import re
import subprocess
import sys
from pathlib import Path

SERVICES = "ansible/roles/web-app-cst-quality-check/meta/services.yml"
INPUTS = {
    "quality-check": ("service/web/Dockerfile", "service/web.env"),
    "scan": ("service/nix/Dockerfile",),
    "proxy": ("service/nix/Dockerfile",),
}
RELEASE = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
RELEASE_LINE = '^__version__ = "[^"]*"$'
VERSION = r'^{image}:\n(?:(?:[ #].*)?\n)*?  version: "([0-9]+(?:\.[0-9]+)*)"$'


class VersionError(Exception):
    pass


def git(root: Path, *args: str) -> str:
    """
    Args:
        root: The repository.
        args: The git command and its arguments.

    Returns:
        Its output.

    Raises:
        VersionError: git fails.
    """
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, errors="replace", check=False)
    if result.returncode != 0:
        raise VersionError(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout


def releases(root: Path) -> list:
    """
    Args:
        root: The repository.

    Returns:
        Every vX.Y.Z tag that does not hold HEAD, on any line of history, so
        a tagged commit is compared with every release but itself and those
        built on it.

    Raises:
        VersionError: There is none, as in a checkout without its history or
            its tags.
    """
    names = [name for name in git(root, "tag", "--list", "--no-contains", "HEAD").split() if RELEASE.fullmatch(name)]
    if not names:
        raise VersionError("no earlier release to compare with: the check needs the full history and its tags")
    return names


def sources(root: Path, dockerfile: str, *arguments: str) -> list:
    """
    Args:
        root: The repository.
        dockerfile: Path of a Dockerfile.
        arguments: Paths of the files its build arguments come from.

    Returns:
        The Dockerfile, its .dockerignore, every path that allows and the
        arguments, so all an image can be built from.

    Raises:
        VersionError: The .dockerignore does not first keep every file out,
            so more than it allows could enter the image.
    """
    ignore = f"{dockerfile}.dockerignore"
    lines = [line.strip() for line in (root / ignore).read_text(encoding="utf-8").splitlines()]
    if lines[:1] != ["*"]:
        raise VersionError(f"{ignore} has to start with *, or any file could enter the image unseen")
    return [dockerfile, ignore, *arguments, *(line.removeprefix("!") for line in lines if line.startswith("!"))]


def changed(root: Path, release: str, paths: list) -> bool:
    """
    Args:
        root: The repository.
        release: The tag to compare with.
        paths: The sources of an image.

    Returns:
        Whether the work tree's tracked files under paths differ from the
        release, the RELEASE_LINE every release rewrites left aside.
    """
    return bool(git(root, "diff", "--no-ext-diff", "--no-textconv", f"--ignore-matching-lines={RELEASE_LINE}", release, "--", *paths))


def version(services: str, image: str) -> str | None:
    """
    Args:
        services: Text of the role's SERVICES file, empty for a release
            without one.
        image: The service that names the image.

    Returns:
        The version the service names, None without one.
    """
    match = re.search(VERSION.format(image=re.escape(image)), services, re.MULTILINE)
    return None if match is None else match.group(1)


def reused(root: Path) -> list:
    """
    Args:
        root: The repository.

    Returns:
        One sentence per image whose version is missing or names other
        sources in an earlier release, so a registry could serve the old
        image for the new sources. Every release counts, also one that
        failed after its tag was pushed.
    """
    now = (root / SERVICES).read_text(encoding="utf-8")
    earlier = {name: git(root, "show", f"{name}:{SERVICES}") if git(root, "ls-tree", name, "--", SERVICES) else "" for name in releases(root)}
    problems = []
    for image, inputs in INPUTS.items():
        named = version(now, image)
        paths = sources(root, *inputs)
        others = [name for name, services in earlier.items() if version(services, image) == named and changed(root, name, paths)]
        if named is None:
            problems.append(f"{SERVICES} names no version of {image}")
        elif others:
            problems.append(f"{image} {named} names other sources in {others[-1]}: raise its version in {SERVICES}")
    return problems


def main(argv: list) -> int:
    """
    Args:
        argv: The root of the repository, alone.

    Returns:
        0 when no image version names other sources than in an earlier
        release, 1 when one does or nothing can be compared.
    """
    if len(argv) != 1:
        print("usage: image_versions.py <repository>, run it as python3 .github/release/image_versions.py .", file=sys.stderr)
        return 1
    try:
        problems = reused(Path(argv[0]))
    except (VersionError, OSError) as error:
        problems = [str(error)]
    for problem in problems:
        print(f"image_versions.py: {problem}, see Image versions in the README of the role", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
