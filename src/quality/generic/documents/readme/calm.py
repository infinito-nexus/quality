import posixpath
import re
from fnmatch import fnmatchcase
from urllib.parse import unquote

import yaml

from quality.generic.documents.markup.blocks import HEADING
from quality.generic.documents.readme.page import NAME, Page, with_page
from quality.generic.documents.update import WORKFLOW, Found
from quality.generic.naming import shown_names, triggers
from quality.generic.workflows import composed, entries, jobs_of, text_of
from quality.ruledata import require

PUSH = "push"
BRANCHES = "branches"
WITHOUT_BRANCHES = ("tags", "tags-ignore")
IGNORED = "branches-ignore"
OUT = "!"
STATE = "workflow"


@with_page
def oversized(page: Page, setting, _snapshot) -> list:
    sizes = {"lines": page.text.count("\n") + (not page.text.endswith("\n")), "characters": len(page.text)}
    return [Found(NAME, None, f"{size} {unit}", unit) for unit, size in sizes.items() if size > setting(unit)]


@with_page
def long_texts(page: Page, setting, _snapshot) -> list:
    sizes = [(block.row, len(page.shown(block))) for block in page.blocks if block.kind != HEADING]
    return [Found(NAME, row, size) for row, size in sizes if size > setting("characters")]


@with_page
def unlisted(page: Page, _setting, _snapshot) -> list:
    return [] if page.listed() else [Found(NAME, None)]


def on_top(page: Page, images: list) -> list:
    return [image for image in images if page.row(image.start) < page.top]


@with_page
def crowded_tops(page: Page, setting, _snapshot) -> list:
    shown = on_top(page, page.badges(setting("badge")))
    most = setting("badges")
    return [Found(NAME, page.row(shown[most].start), len(shown))] if len(shown) > most else []


def told(image) -> set:
    """
    Args:
        image: An Image.

    Returns:
        Its address, its alt text and where it leads.
    """
    return {image.source, image.alt, image.link or ""}


def telling(images: list, pattern: str) -> set:
    """
    Args:
        images: Images of a README.
        pattern: What a text is searched for.

    Returns:
        Each text told() of them that matches, an address with its escaped
        characters read.
    """
    return {text for text in set().union(*map(told, images)) if re.search(pattern, unquote(text))}


@with_page
def donations_on_top(page: Page, setting, _snapshot) -> list:
    linked = [image for image in page.marks.images if image.link is not None and "://" in image.source]
    buttons = on_top(page, [*page.badges(setting("badge")), *linked])
    asking = telling(buttons, setting("donation"))
    return [Found(NAME, row) for row in sorted({page.row(image.start) for image in buttons if told(image) & asking})]


def listed_in(filters: dict, key: str) -> list:
    node = filters[key]
    return [text_of(name) for name in (node.value if isinstance(node, yaml.SequenceNode) else [node])]


def admitted(patterns: list, branch: str) -> bool:
    """
    Args:
        patterns: A `branches` filter of a workflow, one that starts with `!`
            taking branches out again.
        branch: A branch.

    Returns:
        Whether the last pattern that fits the branch lets it in.
    """
    fitting = [pattern for pattern in patterns if fnmatchcase(branch, pattern.removeprefix(OUT))]
    return bool(fitting) and not fitting[-1].startswith(OUT)


def pushes_to(root, branches: list) -> bool:
    """
    Args:
        root: Root node of a workflow.
        branches: Names a default branch goes by.

    Returns:
        Whether a push to such a branch starts it.
    """
    events = triggers(root)[0]
    if PUSH not in events:
        return False
    filters = entries(events[PUSH]) if isinstance(events[PUSH], yaml.MappingNode) else {}
    if BRANCHES in filters:
        listed = listed_in(filters, BRANCHES)
        return any(admitted(listed, branch) for branch in branches) and not any(OUT + branch in listed for branch in branches)
    if IGNORED in filters:
        return not any(admitted(listed_in(filters, IGNORED), branch) for branch in branches)
    return not any(key in filters for key in WITHOUT_BRANCHES)


def test_workflows(snapshot, names: str, branches: list) -> list:
    """
    Args:
        snapshot: Snapshot of one side.
        names: Pattern of a name that says a workflow runs tests.
        branches: Names a default branch goes by.

    Returns:
        The file names of the workflows that test the default branch: a push
        to it starts them, and the file, the workflow, a job or a step is
        named after tests.
    """
    roots = ((posixpath.basename(path), composed(snapshot.data(path))) for path in filter(WORKFLOW.fullmatch, snapshot.paths()))
    return [file for file, root in roots if root is not None and pushes_to(root, branches) and re.search(names, names_in(file, root))]


def names_in(file: str, root) -> str:
    return "\n".join([file, *jobs_of(root), *(node.value for node in shown_names(root))])


def held(snapshot, signs: list, where: str) -> bool:
    """
    Args:
        snapshot: Snapshot of one side.
        signs: What shows that the repository has the thing, each with
            `path`, the pattern of a file, and maybe `text`, which it holds.
        where: The setting, for the error.

    Returns:
        Whether the repository has it.
    """
    for sign in signs:
        paths = [path for path in snapshot.paths() if re.fullmatch(require(sign, "path", where), path)]
        if "text" not in sign and paths:
            return True
        if "text" in sign and any(re.search(sign["text"], snapshot.data(path).decode("utf-8", "replace")) for path in paths):
            return True
    return False


def stateless(shown: list, workflows: list) -> bool:
    texts = telling(shown, STATE)
    return bool(workflows) and not any(file in text for text in texts for file in workflows)


@with_page
def missing_badges(page: Page, setting, snapshot) -> list:
    shown = page.badges(setting("badge"))
    found = []
    for name, needed in setting("needed").items():
        if "tests" in needed:
            missing = stateless(shown, test_workflows(snapshot, needed["tests"], setting("default_branches")))
        else:
            missing = held(snapshot, require(needed, "held", name), name) and not telling(shown, needed["shown"])
        found += [Found(NAME, None, name, name)] if missing else []
    return found
