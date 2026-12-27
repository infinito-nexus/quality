import re

from quality.bots.automerge.shell.texts import ACTOR

HEAD = "\0head\0"
EVENT = r"github\.event\.(?:pull_request|issue|comment|review|repository|sender|workflow_run|check_suite|check_run|merge_group|release|head_commit)(?:\.\w+|\[\d+\])*"
OWN_VALUE = rf"(?:github\.(?:sha|repository|server_url|api_url|run_id|event\.number)|{EVENT}\.(?:(?:\w+_)?sha|number|(?:html_)?url|login|id))"
HARMLESS_VALUE = re.compile(rf"{HEAD}|\$\{{\{{\0?{OWN_VALUE}\0?\}}\}}|\$\{{GITHUB_\w+\}}")
SHA = re.compile(r"[0-9a-f]{40}")
KEY = r"(?:\.[\w-]+|\[\d+\]|\['[\w-]+'\])"
GIVEN = rf"(?:github\.event{KEY}+|github\.sha|(?:inputs|matrix){KEY}+|needs{KEY}\.outputs{KEY})"
FIRST_OF = rf"{GIVEN}(?:\0?\|\|\0?(?:{GIVEN}|''))+"
FIXED_VALUE = re.compile(rf"\$\{{\{{\0?({FIRST_OF}|{GIVEN}|steps{KEY}\.outputs{KEY})\0?\}}\}}((?::\d+)*)")
NAME_IN_BRACKETS = re.compile(r"\[\s*'([\w-]+)'\s*\]")
OR = "||"
PULL_HEAD = "github.event.pull_request.head.sha"
EVENT_FIELDS = {".pull_request.head.sha": HEAD, ".sender.login": ACTOR}
EVENT_READ = re.compile(r"jq\s+(?:-[\w-]+\s+)*(\.pull_request\.head\.sha|\.sender\.login)\s+(?:<\s*)?\$\{?GITHUB_EVENT_PATH\}?")


def event_field(command: str) -> str:
    """
    Returns:
        What a command prints that reads the head commit or the sender from
        the file of the event, empty for another command.
    """
    read = EVENT_READ.fullmatch(command)
    return "" if read is None else EVENT_FIELDS[read.group(1)]


def fixed(text: str) -> str:
    """
    Args:
        text: What a merge is pinned to, or the commit a check asks for.

    Returns:
        A name of the commit that stays the same while the job runs, empty
        for a text that another command can answer differently each time. What
        started the job stays the same, and so does the first of several such
        values that is not empty.
    """
    if text == HEAD or SHA.fullmatch(text):
        return text
    found = FIXED_VALUE.fullmatch(text)
    if found is None:
        return ""
    values = NAME_IN_BRACKETS.sub(r".\1", found.group(1).lower()).replace("\0", "").split(OR)
    return HEAD if values == [PULL_HEAD] else f" {OR} ".join(values) + found.group(2)


def spelled(commit: str) -> str:
    """
    Args:
        commit: What fixed() returned.

    Returns:
        How a workflow writes that commit, the head of the pull request for
        an empty one.
    """
    if SHA.fullmatch(commit):
        return commit
    return "${{ " + (PULL_HEAD if commit in ("", HEAD) else commit.partition(":")[0]) + " }}"
