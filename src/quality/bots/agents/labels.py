import shlex

from quality.bots.github import read_all
from quality.ruledata import require

LABELS = {
    "🤖 Agent": ("1D76DB", "An agent is working on this pull request; its comment names the agent and session"),
    "🚑 hotfix": ("B60205", "Fixes a failure on the default branch"),
    "🎯 90/5": ("0E8A16", "Fix confidence >= 90 %, break risk < 5 %"),
    "🚧 blocked": ("D93F0B", "Waits for another pull request to merge first"),
    "🔴 major": ("B60205", "Update raises a major version, or one of unknown reach"),
    "🟡 minor": ("FBCA04", "Update raises a minor version"),
    "🟢 patch": ("0E8A16", "Update raises a patch version"),
}


def label_results(github, slug: str) -> tuple:
    """
    Args:
        github: The GitHub client.
        slug: OWNER/NAME.

    Returns:
        (problems, uncovered): (path, problem) per label of LABELS the
        repository lacks, whatever others it holds, and (list, reason) when
        GitHub refuses the list. GitHub tells no upper from lower case there.
    """
    listed, reason = read_all(github, f"/repos/{slug}/labels", list)
    if reason:
        return [], [("labels", reason)]
    held = {require(label, "name", "label").casefold() for label in listed}
    return [("labels", missing(name)) for name in LABELS if name.casefold() not in held], []


def missing(name: str) -> str:
    colour, sentence = LABELS[name]
    return f"{name} is missing; run `gh label create {shlex.quote(name)} --color {colour} --description {shlex.quote(sentence)}`"
