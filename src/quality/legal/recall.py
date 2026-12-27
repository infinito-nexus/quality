import hashlib
import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path

from quality.db import file_digest
from quality.dbhome import utc_now
from quality.legal.answers import Answers
from quality.process import Completed, run

INPUT = "in"
ERROR_PATH = "Path: "
TIMEOUT = "ERROR: Processing interrupted: timeout after "
SPDX_ID = "1-spdx-id"
FORMAT = 1
PROCESSES = "--processes"
RULE_INDEX = "licensedcode/data/cache/license_index/index_cache"
NOTHING = {"headers": [], "files": [], "license_rule_references": []}
A_DAY = timedelta(days=1)


def scanner(program: str) -> list | None:
    """
    Args:
        program: Path of the scancode executable.

    Returns:
        What tells this scancode from another one: the folder its packages
        lie in, their names with their versions, and the digest of the index
        it built of its rule data. None where not exactly one such index lies
        beside the program.
    """
    home = Path(program).resolve().parent.parent
    try:
        [index] = home.glob(f"lib/python*/site-packages/{RULE_INDEX}")
        packages = index.parents[len(Path(RULE_INDEX).parts) - 1]
        return [str(packages), sorted(path.name for path in packages.glob("*.dist-info")), file_digest(index)]
    except (OSError, ValueError):
        return None


def year() -> int | None:
    """
    Returns:
        The current year, below which scancode takes a number for the year of
        a copyright line, or None within a day of its turn, when the time zone
        decides which one it is.
    """
    years = {(utc_now() + shift).year for shift in (-A_DAY, A_DAY)}
    return years.pop() if len(years) == 1 else None


def key_of(context: list, path: Path) -> str:
    """
    Args:
        context: What the answers of this run hang on beside the file.
        path: A staged file.

    Returns:
        The name of its answer in the store.
    """
    parts = [*context, path.name, file_digest(path)]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def told(document: dict) -> bool:
    """
    Args:
        document: scancode's JSON report.

    Returns:
        Whether each error it reports is that of a file it names.
    """
    owned = {f"{ERROR_PATH}{INPUT}/{entry['path']}" for entry in document["files"] if entry["scan_errors"]}
    return not any(set(header["errors"]) - owned for header in document["headers"])


def whole(document: dict, given: set) -> bool:
    """
    Args:
        document: scancode's JSON report.
        given: Paths of the files scancode was given.

    Returns:
        Whether it reports every one of them and no error but the timeout of
        a file; quality refuses any other report.
    """
    reported_paths = {entry["path"] for entry in document["files"]}
    return given <= reported_paths and all(TIMEOUT in error for entry in document["files"] for error in entry["scan_errors"])


def in_time(spent: dict, limit: int) -> bool:
    """
    Args:
        spent: Scanner of scancode to the seconds it took on one file.
        limit: Seconds after which its answer may be incomplete.

    Returns:
        Whether every one of them ended before.
    """
    return all(seconds < limit for seconds in spent.values())


def matches_of(entry: dict) -> list:
    return [match for item in entry["license_detections"] for match in item["matches"]]


@dataclass(frozen=True)
class Recall:
    """
    Args:
        answers: The store of this user.
        exit_codes: The codes after which scancode's report counts.
        soft_limit: Seconds after which the answer of one of its scanners may
            be incomplete.
        processes: Function of a worker cap and a number of files that gives
            the --processes of a run.
    """

    answers: Answers
    exit_codes: list
    soft_limit: int
    processes: Callable

    def run(self, argv: list, cwd: str, env: dict, timeout: float) -> Completed:
        """
        Args:
            argv, cwd, env, timeout: As process.run() takes them, the files to
                scan staged as <index>/<name> below INPUT in cwd.

        Returns:
            What process.run() returns for them. scancode starts only for the
            files whose answer the store does not hold, and not at all without
            one; the stored answers complete its report. The store is cut back
            to its bound afterwards.
        """
        try:
            return self.answered(argv, cwd, env, timeout)
        finally:
            self.answers.trim()

    def answered(self, argv: list, cwd: str, env: dict, timeout: float) -> Completed:
        """
        Args:
            argv, cwd, env, timeout: As run() takes them.

        Returns:
            What run() returns for them.
        """
        workers = argv.index(PROCESSES) + 1
        context = [FORMAT, scanner(argv[0]), year(), [*argv[1 : workers - 1], *argv[workers + 1 :]]]
        if None in context:
            return run(argv, cwd, env, timeout)
        folder = Path(cwd) / INPUT
        keys = {path.relative_to(folder).as_posix(): key_of(context, path) for path in sorted(folder.glob("*/*"))}
        known = {path: answer for path, key in keys.items() if (answer := self.answers.read(key)) is not None}
        for path in known:
            shutil.rmtree((folder / path).parent)
        if len(known) == len(keys):
            return Completed(0, reported(NOTHING, known), b"")
        rest = self.processes(int(argv[workers]), len(keys) - len(known))
        done = run([*argv[: workers - 1], *rest, *argv[workers + 1 :]], cwd, env, timeout)
        return self.completed(done, keys, known)

    def completed(self, done: Completed, keys: dict, known: dict) -> Completed:
        """
        Args:
            done: A run over the files the store had no answer for.
            keys: Path of each staged file to the name of its answer.
            known: Path of each other file to its stored answer.

        Returns:
            The run with the stored answers in its report, whose new answers
            are stored. One without a report the adapter reads stays as it is
            and keeps nothing, for the adapter to refuse.
        """
        try:
            document = json.loads(done.stdout)
            if done.code not in self.exit_codes or not told(document) or not whole(document, keys.keys() - known.keys()):
                return done
            self.keep(document, keys)
            return replace(done, stdout=reported(document, known))
        except (LookupError, TypeError, ValueError):
            return done

    def keep(self, document: dict, keys: dict) -> None:
        rules = {rule["identifier"]: rule for rule in document["license_rule_references"]}
        found = {}
        for entry in document["files"]:
            if entry["type"] == "file" and not entry["scan_errors"]:
                used = {match["rule_identifier"] for match in matches_of(entry) if match["matcher"] != SPDX_ID}
                answer = {"file": entry, "rules": [rules[name] for name in sorted(used)]}
                if self.finished(entry):
                    found[keys[entry["path"]]] = answer
        for key, answer in found.items():
            self.answers.write(key, answer)

    def finished(self, entry: dict) -> bool:
        """
        Args:
            entry: One file of scancode's JSON report.

        Returns:
            Whether every scanner read it to its end, without an error and
            before its soft limit, and matched nothing in another file.
        """
        spent = entry["scan_timings"]
        if entry["scan_errors"] or not spent or not in_time(spent, self.soft_limit):
            return False
        return all(match.get("from_file") == f"{INPUT}/{entry['path']}" for match in matches_of(entry))


def reported(document: dict, known: dict) -> bytes:
    """
    Args:
        document: scancode's JSON report.
        known: Path of each file it was not given to its stored answer.

    Returns:
        The report as if it had been given them too.
    """
    rules = [*document["license_rule_references"], *(rule for answer in known.values() for rule in answer["rules"])]
    return json.dumps(
        {
            **document,
            "files": [*document["files"], *({**answer["file"], "path": path} for path, answer in known.items())],
            "license_rule_references": list({rule["identifier"]: rule for rule in rules}.values()),
        }
    ).encode()
