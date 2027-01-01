import functools
import re
from dataclasses import dataclass, replace

from quality.gate import code_hit
from quality.ruledata import require

WORKFLOW = re.compile(r"\.github/workflows/[^/]+\.ya?ml")
VERSION = re.compile(r"(?<![\w.-])(?:v(\d{1,9}(?:\.\d{1,9})*)|(\d{1,9}(?:\.\d{1,9})+))(?=(?:\.(?:tar|tgz|zip)\b)|(?![\w.-]))")
PINNED = re.compile(r"[0-9a-f]{7,64}|sha256:.*")
COMMENT = re.compile(r"(?:^|\s)#")
NOTED = re.compile(r"[ \t]*(?:[\w./-]{0,100}[@=:])?(?=v?\d)")
VARIABLE = re.compile(r"\$\{\{[ \t]*env\.(\w+)[ \t]*\}\}|\$\{?(\w+)")
ASSIGNED = re.compile(r"[ \t-]*(?:export[ \t]+)?(\w+)[ \t]*[:=]")
WANTED = re.compile(r"(?:--branch|-b|\bdownload)[ \t=]+[\"']?([^\s\"']+)")
FETCHES = re.compile(r"\b(?:clone|download)\b")
REF = r"(?P<ref>\$\{\{[^{}]{0,255}\}\}|[^\s\"'#?&,;)]+)"
BEFORE_REF = (
    r"/\.github/workflows/[^\s@/\"']{1,255}@",
    r"[@:][\"']?",
    r"/(?:archive|tarball|zipball|releases/download)/",
    r"/?\?(?:[^\s\"'#]{0,255}?&)??(?:ref|rev|tag)=",
    r"(?<=github:%s)/",
)
SOURCE = r"(?:github:|git\+[^\s\"']{1,99}?[/:]|ghcr\.io/|\brepository[\"']?:[ \t]{0,99}(?:&\w{1,99}[ \t]{1,99})?[\"']?)"
END = r"(?:\.git)?/?(?=[\s\"'`#,;)\]}]|$)"
PARTS = 3
KEYED = str.maketrans("0123456789/", "abcdefghij|")


@dataclass(frozen=True)
class Found:
    """
    Args:
        path: The judged file.
        row: Line of the finding, None for the whole file.
        value: What the report prints beside the message, None for nothing.
        key: What tells this finding from another one of its rule at the same
            place, so that a repaired one never hides a new one.
    """

    path: str
    row: int | None
    value: str | int | None = None
    key: str = ""


def padded(numbers: tuple) -> tuple:
    return numbers + (0,) * (PARTS - len(numbers))


def release_of(version: str) -> tuple:
    """
    Args:
        version: The numbers of a version, such as `2.0`.

    Returns:
        A key that sorts versions by age, a number left out counting as 0.
    """
    return padded(tuple(int(part) for part in version.split(".")))


def version_in(text: str) -> str | None:
    found = VERSION.search(text)
    return (found[1] or found[2]) if found else None


def parted(line: str) -> tuple:
    """
    Args:
        line: A line of a workflow.

    Returns:
        The line without its comment, and the release that comment starts
        with, None without one.
    """
    comment = COMMENT.search(line)
    if comment is None:
        return line, None
    note = line[comment.end() :]
    start = NOTED.match(note)
    found = VERSION.match(note[start.end() :]) if start else None
    return line[: comment.start()], (found[1] or found[2]) if found else None


def named_version(ref: str, note: str | None) -> str | None:
    """
    Args:
        ref: A tag, a commit or a branch.
        note: The release in the comment of that line, None without one.

    Returns:
        The release it names, a commit by the comment behind it. None for a
        branch and for a commit without a comment.
    """
    return note if PINNED.fullmatch(ref) else version_in(ref)


def assigned(lines: list) -> dict:
    """
    Args:
        lines: parted() lines of a workflow.

    Returns:
        Each name the workflow gives a release to, with the oldest one.
    """
    values = {}
    for code, note in lines:
        name = ASSIGNED.match(code)
        version = named_version(code[name.end() :].strip(" \t\r\"'"), note) if name else None
        if version is not None:
            values[name[1]] = min(version, values[name[1]], key=release_of) if name[1] in values else version
    return values


def called_version(ref: str, values: dict, note: str | None) -> str | None:
    """
    Args:
        ref: What a call names behind the project: as for named_version(), or
            a variable.
        values: The assigned() names of the workflow.
        note: As for named_version().

    Returns:
        The release the call names, None where it stays unknown.
    """
    names = [name for groups in VARIABLE.findall(ref) for name in groups if name]
    return next((values[name] for name in names if name in values), None) if names else named_version(ref, note)


@functools.cache
def forms_of(project: str) -> tuple:
    """
    Args:
        project: Owner and name of the checker's repository.

    Returns:
        The pattern of a call with a tag, a commit or a branch, the one of a
        call without any, and the one of the name in an address.
    """
    name = re.escape(project)
    refs = "|".join(form.replace("%s", name) for form in BEFORE_REF)
    return (
        re.compile(rf"(?i)(?<![\w.-]){name}(?:\.git)?(?:{refs}){REF}"),
        re.compile(rf"(?i){SOURCE}{name}{END}"),
        re.compile(rf"(?i)(?<![\w.-]){name}{END}"),
    )


def calls_of(text: str, project: str) -> list:
    """
    Args:
        text: A workflow.
        project: Owner and name of the checker's repository.

    Returns:
        The called_version() of every call of the checker: its workflow, its
        flake, its image, its package, a download or a clone of it. A comment
        and a text that only names the project or links to it call nothing.
    """
    if project.lower() not in text.lower():
        return []
    referred, sourced, mentioned = forms_of(project)
    lines = [parted(line) for line in text.split("\n")]
    values = assigned(lines)
    found = []
    for code, note in lines:
        if project.lower() in code.lower():
            found += [called_version(call["ref"], values, note) for call in referred.finditer(code)]
            found += [None for _ in sourced.finditer(code)]
            if FETCHES.search(code) and mentioned.search(code):
                wanted = WANTED.search(code)
                found.append(called_version(wanted[1], values, note) if wanted else None)
    return found


def holds(snapshot, settings: dict, where: str) -> bool:
    """
    Args:
        snapshot: Snapshot of one side.
        settings: `project`, whose calls count, and `since`, the first release
            that brings the rule.
        where: The rule, for the error.

    Returns:
        Whether the rule judges that side: no workflow of it calls the
        checker, or each call names a release from `since` on.
    """
    project, since = (require(settings, key, where) for key in ("project", "since"))
    key = (holds.__name__, project, since)
    if key not in snapshot.document_cache:
        texts = [snapshot.data(path).decode("utf-8", "replace") for path in snapshot.paths() if WORKFLOW.fullmatch(path)]
        versions = [version for text in texts for version in calls_of(text, project)]
        snapshot.document_cache[key] = all(version is not None and release_of(version) >= release_of(since) for version in versions)
    return snapshot.document_cache[key]


def from_release(judge):
    """
    Args:
        judge: Function from a snapshot and a reader of the rule's settings to
            the Found of the repository.

    Returns:
        The builtin that applies it from the release on the rule's `update`
        setting names, see holds().
    """

    def check(item, snapshot) -> list:
        rule = item.binding.rule
        setting = functools.partial(require, item.binding.settings, where=f"enforcer of {rule.id}")
        if not holds(snapshot, setting("update"), f"update of {rule.id}"):
            return []
        return [hit_of(rule, snapshot, found) for found in judge(snapshot, setting)]

    return check


def hit_of(rule, snapshot, found: Found):
    """
    Args:
        rule: The rule.
        snapshot: Snapshot of one side.
        found: What it found there.

    Returns:
        The Hit. Its key holds letters for digits, which the comparison of
        two sides would take for the same number, and stands beside the
        source line, which all findings of a line share.
    """
    key = found.key.translate(KEYED)
    hit = code_hit(rule, found.path, found.row, key, snapshot)
    return replace(hit, value=found.value, source=(hit.source, key))
