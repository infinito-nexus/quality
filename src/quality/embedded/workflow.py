from pathlib import PurePosixPath

import yaml

from quality.uniqueyaml import document

LITERAL_STYLE = "|"
POSIX_SHELLS = frozenset({None, "bash", "sh"})


def workflow_scripts(data: bytes) -> list:
    """
    Args:
        data: Workflow file content.

    Returns:
        (entity, line, script) per `run:` step. Each node is visited once.
    """
    runs = unique((run, entity) for entity, run, _step, _scopes in workflow_runs(data))
    return [(entity, run.start_mark.line + 1, run.value) for run, entity in runs]


def shell_runs(data: bytes) -> list:
    """
    Args:
        data: Workflow file content.

    Returns:
        (line, script, literal) per `run:` step that bash or sh runs in at
        least one job reaching it, the runner's own shell included, literal
        telling a literal block from a folded or plain one.
    """
    found = workflow_runs(data)
    shelled = unique((run, None) for _, run, step, scopes in found if step_shell(step, scopes) in POSIX_SHELLS)
    return [(run.start_mark.line + 1, run.value, run.style == LITERAL_STYLE) for run, _ in shelled]


def unique(pairs) -> list:
    found = {}
    for node, value in pairs:
        found.setdefault(id(node), (node, value))
    return list(found.values())


def workflow_runs(data: bytes) -> list:
    return composed_runs(document(data))


def composed_runs(root) -> list:
    """
    Args:
        root: The document() of a workflow file.

    Returns:
        (entity, run node, step node, scopes) per `run:` step, scopes being
        the defaults.run.shell of its job and workflow, see step_shell(). Each node is
        visited at most twice: under the first job reaching it whose shell
        is bash, sh or the runner's, and under the first whose shell is
        another.
    """
    found = []
    seen = set()
    root_shell = default_shell(root)
    for job, node in mapping_items(mapping_value(root, "jobs")):
        if not first_visit(seen, id(node)):
            continue
        scopes = (default_shell(node), root_shell)
        posix = step_shell(None, scopes) in POSIX_SHELLS
        steps = mapping_value(node, "steps")
        if steps is not None and first_visit(seen, (id(steps), posix)):
            found += job_scripts(job, steps, seen, scopes, posix)
    return found


def job_scripts(job: str, steps, seen: set, scopes: tuple, posix: bool) -> list:
    found = []
    for index, step in enumerate(sequence_items(steps)):
        run = mapping_value(step, "run") if first_visit(seen, (id(step), posix)) else None
        if isinstance(run, yaml.ScalarNode):
            label = scalar(mapping_value(step, "id")) or scalar(mapping_value(step, "name"))
            found.append((f"{job}/{label or index}", run, step, scopes))
    return found


def default_shell(scope) -> str | None:
    """
    Args:
        scope: Node of a job or of the workflow.

    Returns:
        Its defaults.run.shell, None where it sets none.
    """
    return scalar(mapping_value(mapping_value(mapping_value(scope, "defaults"), "run"), "shell"))


def step_shell(step, scopes: tuple):
    """
    Args:
        step: Node of one workflow step.
        scopes: The default_shell() of its job and of its workflow, which
            applies where the step sets no shell.

    Returns:
        The program name of the first shell set, such as bash for
        `bash -e {0}`; None where none is set, so the runner's own runs it,
        or where an expression picks it, so the step is still read.
    """
    named = [value for value in [scalar(mapping_value(step, "shell")), *scopes] if value and value.split()]
    program = named[0].split()[0] if named else None
    if program is None or "${{" in program:
        return None
    return PurePosixPath(program).name


def first_visit(seen: set, key) -> bool:
    if key in seen:
        return False
    seen.add(key)
    return True


def mapping_value(node, key: str):
    for name, value in mapping_items(node):
        if name == key:
            return value
    return None


def mapping_items(node) -> list:
    if not isinstance(node, yaml.MappingNode):
        return []
    return [(name.value, value) for name, value in node.value if isinstance(name, yaml.ScalarNode)]


def sequence_items(node) -> list:
    return node.value if isinstance(node, yaml.SequenceNode) else []


def scalar(node) -> str | None:
    return node.value if isinstance(node, yaml.ScalarNode) else None
