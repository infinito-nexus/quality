#!/usr/bin/env kvb-quality-python
from __future__ import annotations

import contextlib
import errno
import hashlib
import os
import shlex
import shutil
import tempfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from launch import Incomplete

from quality import QualityError
from quality.adapters import refuse_inside
from quality.environment import outside, tool_environment, validated_path
from quality.process import run


class Fault(NamedTuple):
    """
    Attributes:
        text: the file of FAULTS that holds the fault.
        name: the name a linter looks for.
        words: how medusa starts the linter, FILE for the file.
        sign: what its report holds once it finds the fault.
    """

    text: str
    name: str
    words: tuple[str, ...]
    sign: bytes


FAULTS = Path(__file__).resolve().parent.parent / "faults"
FILE = "FILE"
KNOWN = {
    "bandit": Fault("call.txt", "call.py", ("-f", "json", FILE), b'"B307"'),
    "gitleaks": Fault(
        "token.txt", "token.py",
        ("detect", "--source", FILE, "--no-git", "--exit-code", "0", "--report-format", "json", "--report-path", "/dev/stdout"),
        b'"RuleID"',
    ),
    "hadolint": Fault("image.txt", "Dockerfile", ("-f", "json", FILE), b'"DL3007"'),
    "semgrep": Fault(
        "call.txt", "call.py", ("scan", "--config", "p/security-audit", "--json", "--quiet", "--no-git-ignore", "--", FILE), b'"check_id"',
    ),
    "shellcheck": Fault("script.txt", "run.sh", ("-f", "json", FILE), b'"code":2086'),
}
LINTERS = tuple(KNOWN)
TOKEN = f"ghp_{hashlib.sha256(b'quality').hexdigest()[:36]}"
ANSWER_S = 120
CONFIGURING = (
    ".ansible-lint*", ".bandit", ".eslintignore", ".eslintrc*", ".gitleaks", ".gitleaks.*", ".gitleaksignore", ".hadolint.y*ml",
    ".semgrepignore", ".shellcheckrc", ".trivyignore*", ".yamllint*", "eslint.config.*", "shellcheckrc",
    "trivy-secret.y*ml", "trivy.y*ml",
)
NOTHING_SET = {"medusa.yml": "", ".bandit": "{}\n", ".git/HEAD": "ref: refs/heads/main\n"}
GIT_FOLDERS = (".git/objects", ".git/refs")
WITHOUT_FILE = "--norc"
PYTHON = "python"
LINE_BYTES = 4096
HANDED = frozenset({
    "ALL_PROXY", "CURL_CA_BUNDLE", "HTTPS_PROXY", "HTTP_PROXY", "NIX_SSL_CERT_FILE", "NO_PROXY", "REQUESTS_CA_BUNDLE",
    "SSL_CERT_DIR", "SSL_CERT_FILE",
})
KNOBS = "MEDUSA_"
SEARCHED = ("LD_LIBRARY_PATH", "PYTHONPATH")
RUN = "kvb-security-"
FULL = (errno.ENOSPC, errno.EDQUOT)
WRAPPER = """#!/bin/sh
export PATH={path}
report=
for word in "$@"; do
  shift
  [ "$word" != /dev/stdout ] || word=${{report:="$TMPDIR/report-$$"}}
  set -- "$@" "$word"
done
[ "$report" ] || exec {command} "$@"
{command} "$@"
code=$?
[ ! -f "$report" ] || cat "$report"
rm -f "$report"
exit "$code"
"""


def configures(name: str) -> bool:
    """
    Args:
        name: a path of the scan tree.

    Returns:
        whether a linter looks there for its configuration: the file or a
        folder of its path is named like one.
    """
    return any(fnmatchcase(part.casefold(), pattern) for part in PurePosixPath(name).parts for pattern in CONFIGURING)


@contextlib.contextmanager
def room() -> Iterator[Path]:
    """Yields:
        the folder of one scan below TMPDIR, removed afterwards.

    Raises:
        Incomplete: the file system of TMPDIR is full, or no folder for
            temporary files takes one.
    """
    try:
        below = tempfile.gettempdir()
    except FileNotFoundError as error:
        raise Incomplete(f"no room for the scan: {error.strerror}") from None
    try:
        with tempfile.TemporaryDirectory(prefix=RUN, dir=below) as scratch:
            yield Path(scratch)
    except OSError as error:
        if error.errno not in FULL:
            raise
        raise Incomplete(f"no room for the scan below {below}: {error.strerror}") from None


def interpreter(script: str, folders: list[str]) -> list[str] | None:
    """
    Args:
        script: the path of a program.
        folders: the folders its `env` program is looked up in.

    Returns:
        the interpreter command its first line names, none for a program
        without such a line, None when `env` finds no interpreter.
    """
    try:
        with Path(script).resolve().open("rb") as handle:
            head = handle.readline(LINE_BYTES).removesuffix(b"\n").decode()
    except (OSError, UnicodeDecodeError):
        return []
    words = head[2:].split() if head.startswith("#!") else []
    if not words or Path(words[0]).name != "env":
        return words
    named = [word for word in words[1:] if not word.startswith("-") and "=" not in word]
    program = shutil.which(named[0], path=os.pathsep.join(folders)) if named else None
    return [program, *words[words.index(named[0]) + 1:]] if program else None


def lead(program: str, name: str, roots: list[Path]) -> list[str]:
    """
    Args:
        program: the path of a program.
        name: its name for the error.
        roots: the folders of the examined repository, none without one.

    Returns:
        its interpreter() on the folders of PATH outside roots.

    Raises:
        QualityError: the program or its interpreter lies inside roots, or
            that interpreter is not found or does not start.
    """
    command = interpreter(program, outside(validated_path(os.environ), roots))
    if command is None or command and not os.access(command[0], os.X_OK):
        raise QualityError(f"tool {name} names an interpreter that does not start or is not on PATH outside the target repository")
    for word in (program, *command[:1]):
        refuse_inside(word, name, roots)
    return command


def linter(name: str, folders: list[str], roots: list[Path]) -> list[str] | None:
    """
    Args:
        name: a linter of LINTERS.
        folders: the folders to look in, in this order.
        roots: the folders of the examined repository.

    Returns:
        the command that starts its first program in folders that has a
        lead(), else None.
    """
    for folder in folders:
        found = shutil.which(name, path=folder)
        if found:
            with contextlib.suppress(QualityError):
                return [*lead(found, name, roots), found]
    return None


def put(wrapper: Path, command: list[str], folders: list[str]) -> None:
    text = WRAPPER.format(path=shlex.quote(os.pathsep.join(folders)), command=shlex.join(command))
    wrapper.write_bytes(os.fsencode(text))
    wrapper.chmod(0o700)


def linters(folder: Path, roots: list[Path], own: list[str]) -> dict[str, str]:
    """
    Args:
        folder: where the linters are put.
        roots: the folders of the examined repository.
        own: medusa's lead(), whose environment may hold a linter.

    Returns:
        the name of every linter of LINTERS on this host to its program,
        none where the file system of folder starts no program. folder then
        starts each of them by its lead() and with the folders of PATH
        outside the repository, and medusa's interpreter as PYTHON, without
        which medusa leaves out some scanners of its own. It holds nothing
        else.
    """
    folders = outside(validated_path(os.environ), roots)
    found = {}
    for name in LINTERS:
        command = linter(name, [*(str(Path(word).parent) for word in own[:1]), *folders], roots)
        if command:
            put(folder / name, command, folders)
            if os.access(folder / name, os.X_OK):
                found[name] = command[-1]
    if own:
        put(folder / PYTHON, own, folders)
    return found


def finds(name: str, folder: Path, work: Path, env: dict[str, str]) -> bool:
    """
    Args:
        name: a linter of KNOWN.
        folder: as linters() filled it.
        work: the private folder of the scan.
        env: medusa's environment.

    Returns:
        whether the linter, started as medusa starts it, reports its Fault
        within ANSWER_S seconds.
    """
    fault = KNOWN[name]
    place = work / "faults" / name / fault.name
    place.parent.mkdir(parents=True)
    place.write_text((FAULTS / fault.text).read_text(encoding="utf-8").replace("{token}", TOKEN), encoding="utf-8")
    words = [str(place) if word == FILE else word for word in fault.words]
    try:
        return fault.sign in run([str(folder / name), *words], str(work), env, ANSWER_S).stdout
    except QualityError:
        return False


def proven(found: dict[str, str], folder: Path, work: Path, env: dict[str, str]) -> dict[str, str]:
    """
    Args:
        found: what linters() returned.
        folder: as finds() takes it. It holds no other linter afterwards.
        work: as finds() takes it.
        env: as finds() takes it.

    Returns:
        the linters of found that find their Fault. Medusa takes a linter
        that ends with an error, as semgrep does without its rules, for one
        that found nothing.
    """
    with ThreadPoolExecutor(len(KNOWN)) as pool:
        told = dict(zip(found, pool.map(lambda name: finds(name, folder, work, env), found), strict=True))
    for name in found:
        if not told[name]:
            (folder / name).unlink()
    return {name: program for name, program in found.items() if told[name]}


def passed(found: dict[str, str]) -> str:
    """
    Args:
        found: what linters() returned.

    Returns:
        which linters PATH holds that linters() left out, empty without any.
    """
    names = [name for name in LINTERS if name not in found and shutil.which(name, path=validated_path(os.environ))]
    return f"security: {', '.join(names)} on PATH belongs to the repository or does not start, so the scan goes without" if names else ""


def silent(found: dict[str, str], told: dict[str, str]) -> str:
    """
    Args:
        found: what linters() returned.
        told: what proven() returned for it.

    Returns:
        which linters a scan goes without though they are there, empty
        without any.
    """
    names = [name for name in found if name not in told]
    return f"security: {', '.join(names)} did not report a file with a known fault, so the scan goes without" if names else ""


def named(found: dict[str, str]) -> str:
    """Returns:
        the linters linters() found, or what to do when it found none.
    """
    if found:
        return f"security: linters {', '.join(found)}"
    return (
        f"security: no linter found or none starts below {tempfile.gettempdir()}, medusa's own rules scan alone: put any of {', '.join(LINTERS)} "
        "on PATH, outside the repository, and set TMPDIR to a folder whose file system starts programs"
    )


def handed(roots: list[Path]) -> dict[str, str]:
    """
    Args:
        roots: the folders of the examined repository.

    Returns:
        what medusa and its linters get of the caller's variables: HANDED in
        any case, KNOBS and of SEARCHED the entries outside roots. A linter
        takes a configuration from its own variables too, so those stay out.
    """
    taken = {name: value for name, value in os.environ.items() if name.upper() in HANDED or name.startswith(KNOBS)}
    folders = {name: outside(os.environ[name], roots) for name in SEARCHED if name in os.environ}
    return taken | {name: os.pathsep.join(entries) for name, entries in folders.items() if entries}


def surroundings(work: Path, active: Path, roots: list[Path]) -> dict[str, str]:
    """
    Args:
        work: the private folder of one scan.
        active: the folder in work whose bin/ holds the linters.
        roots: the folders of the examined repository.

    Returns:
        the environment that keeps medusa and its linters to work, beside
        what is handed(): home, settings and temporary files lie in it, and
        medusa, which looks for a linter in an active environment, in its own
        and on PATH, finds those of active alone. work also gets a
        configuration that sets nothing, as medusa and its bandit scanner
        take the nearest one upwards, and is a git repository of its own, as
        semgrep reads the ignore files of the one around it.
    """
    for name in GIT_FOLDERS:
        (work / name).mkdir(parents=True)
    for name, text in NOTHING_SET.items():
        (work / name).write_text(text, encoding="utf-8")
    home, scratch = work / "home", work / "tmp"
    home.mkdir()
    scratch.mkdir()
    return {
        **tool_environment(str(active / "bin"), home, None), **handed(roots),
        "TMPDIR": str(scratch), "VIRTUAL_ENV": str(active), "SHELLCHECK_OPTS": WITHOUT_FILE,
    }
