import re
from typing import NamedTuple

import yaml

from quality import QualityError, __version__
from quality.gate import code_hit
from quality.generic.workflows import (
    FOLDER,
    LOCAL_PREFIX,
    entries,
    jobs_of,
    quick_document,
    text_of,
)
from quality.ruledata import locate, require

CALLER_RIGHTS = "coding.workflow-caller-rights"
LEVELS = {"none": 0, "read": 1, "write": 2}
WORDS = {level: word for word, level in LEVELS.items()}
SHORTHANDS = {"read-all": 1, "write-all": 2}
LOCAL_PREFIXES = (LOCAL_PREFIX, f"$/{FOLDER}")
SUFFIXES = (".yml", ".yaml")
NESTED = 9
JOB_ID = re.compile(r"(?!__)[A-Za-z_][A-Za-z0-9_-]{0,98}")
VERSION = r"v?(\d{1,6})\.(\d{1,6})(?:\.(\d{1,6}))?"
TAG = re.compile(VERSION)
COMMENT = re.compile(rf"#[ \t]{{0,9}}(?:(?:tag|quality)[ =@])?{VERSION}(?!\w|\.\w)", re.IGNORECASE)
COMMIT = re.compile(r"[0-9a-f]{40}")
SHIPPED_FOLDER = "workflows"


class Asked(NamedTuple):
    """
    Args:
        level: One of the LEVELS.
        workflow: The workflow that asks for a right.
        job: Its job that does, None for the workflow's own `permissions`.
    """

    level: int
    workflow: str
    job: str | None


class Call(NamedTuple):
    """
    Args:
        job: Id of a calling job.
        row: Line of its `uses:`.
        given: Right to level it gives, None where no `permissions` says so.
        target: Path of the called workflow, or the shared one by its name.
    """

    job: str
    row: int
    given: dict | None
    target: str


class Workflow(NamedTuple):
    """
    Args:
        asks: Right to the highest Asked of the workflow and its jobs.
        calls: Its Calls.
    """

    asks: dict
    calls: list

    def passed(self, known: dict) -> list:
        """
        Args:
            known: Every Workflow by its name.

        Returns:
            Those of them its jobs without `permissions` call, each once.
        """
        return list(dict.fromkeys(call.target for call in self.calls if call.given is None and call.target in known))


def first_jobs(root) -> dict:
    """
    Args:
        root: Root node of a workflow.

    Returns:
        Job id to the entries of each job, without an id GitHub refuses and
        without an alias of a job before it, which holds the same.
    """
    met, jobs = set(), {}
    for job_id, job in jobs_of(root).items():
        if JOB_ID.fullmatch(job_id) and id(job) not in met:
            met.add(id(job))
            jobs[job_id] = job
    return jobs


def higher(found) -> dict:
    """
    Args:
        found: Mappings of a right to its Asked.

    Returns:
        Right to the highest Asked of them, the first of equal ones.
    """
    asked = {}
    for rights in found:
        for right, ask in rights.items():
            if right not in asked or ask.level > asked[right].level:
                asked[right] = ask
    return asked


def version_of(match) -> tuple:
    return () if match is None else tuple(int(part) for part in match.groups() if part is not None)


def is_older(pinned: tuple) -> bool:
    return pinned < version_of(TAG.match(__version__))[: len(pinned)]


class Reader:
    """
    Args:
        rights: Right to the levels it can have besides none.
        unsure: Those of them no source says a shorthand asks for.
        shared: The workflow other repositories call, as
            `owner/name/.github/workflows/file.yml`.
    """

    def __init__(self, rights: dict, unsure: list, shared: str):
        self.levels = {right: [LEVELS[word] for word in words] for right, words in rights.items()}
        self.every = {level: {right: min(level, max(levels)) for right, levels in self.levels.items()} for level in SHORTHANDS.values()}
        self.unsure = set(unsure)
        self.shared = shared
        self.known = {}
        self.targets = {}

    def stated(self, node) -> dict | None:
        """
        Args:
            node: Value of a `permissions` key, or None.

        Returns:
            Right to level, None where the node states nothing GitHub
            reads. A node many jobs share is read once.
        """
        if node not in self.known:
            self.known[node] = self.read(node)
        return self.known[node]

    def read(self, node) -> dict | None:
        if text_of(node) in SHORTHANDS:
            return self.every[SHORTHANDS[node.value]]
        if not isinstance(node, yaml.MappingNode):
            return None
        named = {right: text_of(level) for right, level in entries(node).items() if right in self.levels}
        return {right: min(LEVELS[word], max(self.levels[right])) for right, word in named.items() if word in LEVELS}

    def asked(self, node, workflow: str, job: str | None) -> dict:
        """
        Args:
            node: Value of a `permissions` key, or None.
            workflow: See Asked.
            job: See Asked.

        Returns:
            Right to the Asked the node stands for; `none` asks for nothing.
        """
        passed_over = self.unsure if text_of(node) in SHORTHANDS else ()
        return {right: Asked(level, workflow, job) for right, level in (self.stated(node) or {}).items() if level and right not in passed_over}

    def writable(self, right: str, level: int) -> str:
        return WORDS[min(able for able in self.levels[right] if able >= level)]

    def target(self, node, comments: dict) -> str | None:
        """
        Args:
            node: Value of the `uses:` of a job, or None.
            comments: Line of the workflow to its comment.

        Returns:
            The path of the workflow it calls in the same repository, the
            shared workflow, or None for any other call and for one pinned
            to an older version of the shared workflow than the installed. A
            node many jobs share is read once.
        """
        if node not in self.targets:
            self.targets[node] = self.called(text_of(node), "" if node is None else comments.get(node.start_mark.line + 1, ""))
        return self.targets[node]

    def called(self, used: str, comment: str) -> str | None:
        for prefix in LOCAL_PREFIXES:
            if used.startswith(prefix):
                return FOLDER + used[len(prefix) :]
        name, _, ref = used.partition("@")
        if name.lower() != self.shared.lower():
            return None
        pinned = version_of(COMMENT.match(comment) if COMMIT.fullmatch(ref) else TAG.fullmatch(ref))
        return None if is_older(pinned) else self.shared

    def workflow(self, name: str, text: str, comments: dict) -> Workflow:
        """
        Args:
            name: Its path, or how a report names the shared one.
            text: Its content.
            comments: See target().

        Returns:
            The Workflow.
        """
        root = quick_document(text)
        base, jobs = entries(root).get("permissions"), first_jobs(root)
        nodes = {job_id: base if self.stated(job.get("permissions")) is None else job["permissions"] for job_id, job in jobs.items()}
        calls = [
            Call(job_id, job["uses"].start_mark.line + 1, self.stated(nodes[job_id]), target)
            for job_id, job in jobs.items()
            if (target := self.target(job.get("uses"), comments)) is not None
        ]
        return Workflow(higher(self.asked(node, name, job_id) for job_id, node in (*nodes.items(), (None, base))), calls)


def shipped(shared: str) -> str:
    """
    Args:
        shared: See Reader.

    Returns:
        The content of the shared workflow of the installed version.

    Raises:
        QualityError: Neither the package nor its checkout holds it.
    """
    root, name = locate(None).parent, shared.rpartition("/")[2]
    for path in (root / SHIPPED_FOLDER / name, root / FOLDER / name):
        if path.is_file():
            return path.read_text(encoding="utf-8")
    raise QualityError(f"shared workflow: the package holds no {name}")


def is_workflow(path: str) -> bool:
    folder, _, name = path.rpartition("/")
    return f"{folder}/" == FOLDER and name.endswith(SUFFIXES)


def workflows_of(snapshot, reader: Reader) -> dict:
    """
    Args:
        snapshot: Snapshot of the whole tree or index.
        reader: The Reader of the rule.

    Returns:
        Path to Workflow for each file directly under .github/workflows,
        and the shared one by its name where one of them calls it.
    """
    paths = [path for path in snapshot.paths() if is_workflow(path) and path not in snapshot.links]
    snapshot.export(paths)
    texts = {path: snapshot.text(path) for path in paths}
    found = {path: reader.workflow(path, data.decode("utf-8", "replace"), snapshot.comments(path)) for path, data in texts.items() if data is not None}
    if reader.shared in {call.target for workflow in found.values() for call in workflow.calls}:
        asks = reader.workflow(f"{reader.shared}@v{__version__}", shipped(reader.shared), {}).asks
        found[reader.shared] = Workflow(asks, [])
    return found


def handed_on(start: dict, passes: dict, join) -> dict:
    """
    Args:
        start: Workflow to a value of its own.
        passes: Workflow to those its jobs without `permissions` call.
        join: Function from a list of values to one.

    Returns:
        Workflow to the joined value of itself and of all it passes its
        rights on to, as deep as GitHub lets workflows call one another.
    """
    found = start
    for _ in range(NESTED - 1):
        wider = {name: join([start[name], *(found[target] for target in passes[name])]) for name in start}
        if wider == found:
            break
        found = wider
    return found


def missing_rights(given: dict, asks: dict) -> dict:
    return {right: ask for right, ask in asks.items() if ask.level > (given[right] if right in given else 0)}


def shorthand(whole: dict, reader: Reader) -> str | None:
    """
    Args:
        whole: Right to level.
        reader: The Reader of the rule.

    Returns:
        The one word that says the same, or None.
    """
    for word, level in SHORTHANDS.items():
        every = reader.every[level]
        if {**every, **whole} == every and every.keys() - whole.keys() <= reader.unsure:
            return word
    return None


def block(given: dict, asks: dict, reader: Reader) -> list:
    """
    Args:
        given: Right to level the calling job gives.
        asks: Right to the Asked of the workflows below it.
        reader: The Reader of the rule.

    Returns:
        The lines of the `permissions` of the job with both, ordered by
        name and indented for a job two columns in. A level GitHub lets
        nobody write, as `id-token: read`, becomes the next higher one where
        it is asked for and is left out elsewhere.
    """
    whole = {**given, **{right: ask.level for right, ask in missing_rights(given, asks).items()}}
    word = shorthand(whole, reader)
    if word is not None:
        return [f"    permissions: {word}"]
    shown = {right: level for right, level in sorted(whole.items()) if level and (right in asks or level in reader.levels[right])}
    return ["    permissions:", *(f"      {right}: {reader.writable(right, level)}" for right, level in shown.items())]


def explained(call: Call, asks: dict, reader: Reader) -> str:
    """
    Args:
        call: A Call.
        asks: Right to the Asked of the workflows below it.
        reader: The Reader of the rule.

    Returns:
        A line that names both jobs and the missing rights, and block().
    """
    places = {}
    for right, ask in sorted(missing_rights(call.given, asks).items()):
        able = reader.writable(right, ask.level)
        reason = "" if able == WORDS[ask.level] else f" (only {able} covers it)"
        places.setdefault((ask.workflow, ask.job), []).append(f"{right}: {WORDS[ask.level]}{reason}")
    asking = "; ".join(
        f"{f'job {job}' if job else 'the workflow level'} of {workflow} asks for {', '.join(rights)}" for (workflow, job), rights in places.items()
    )
    head = f"job {call.job} gives too few rights: {asking}; let job {call.job} say"
    return "\n".join([head, *block(call.given, asks, reader)])


def rights_note(hit) -> list:
    return f"{hit.rule.id}: {hit.path}:{hit.line} {hit.message}".split("\n")


def judged_calls(workflows: dict, changed: set, touched: dict) -> list:
    """
    Args:
        workflows: Path to Workflow.
        changed: The files the rule judges.
        touched: Workflow to whether it or one it passes its rights on to is
            one of them.

    Returns:
        (path, Call) of each call that says which rights it gives, of a
        workflow the files hold, where the change holds one of both sides.
    """
    return [
        (path, call)
        for path, workflow in sorted(workflows.items())
        for call in workflow.calls
        if call.given is not None and call.target in workflows and (path in changed or touched[call.target])
    ]


def caller_rights(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose settings are the arguments of Reader.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per calling job that gives fewer rights than the
        workflows below it ask for, on the line of its `uses:`, where the
        change holds its workflow or one it passes its rights on to.
    """
    settings, where = item.binding.settings, f"enforcer of {item.binding.rule.id}"
    reader = Reader(*(require(settings, name, where) for name in ("rights", "unsure", "shared")))
    workflows = workflows_of(snapshot, reader)
    passes = {name: workflow.passed(workflows) for name, workflow in workflows.items()}
    changed = set(item.files)
    asks = handed_on({name: workflow.asks for name, workflow in workflows.items()}, passes, higher)
    touched = handed_on({name: name in changed for name in workflows}, passes, any)
    return [
        code_hit(item.binding.rule, path, call.row, explained(call, asks[call.target], reader), snapshot)
        for path, call in judged_calls(workflows, changed, touched)
        if missing_rights(call.given, asks[call.target])
    ]


BUILTINS = {"workflow-caller-rights": caller_rights}
