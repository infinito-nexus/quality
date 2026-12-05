from pathlib import PurePosixPath

import yaml

LITERAL_STYLE = "|"
POSIX_SHELLS = frozenset({None, "bash", "sh"})


def workflow_scripts(data: bytes) -> list:
    """
    Args:
        data: Workflow file content.

    Returns:
        (entity, line, script) per `run:` step. Each node is visited once.
    """
    return [(entity, run.start_mark.line + 1, run.value) for entity, run, _step, _scopes in workflow_runs(data)]


def shell_runs(data: bytes) -> list:
    """
    Args:
        data: Workflow file content.

    Returns:
        (line, script, literal) per `run:` step that bash or sh runs, the
        runner's own shell included, literal telling a literal block from a
        folded or plain one.
    """
    found = workflow_runs(data)
    shelled = [run for _, run, step, scopes in found if step_shell(step, scopes) in POSIX_SHELLS]
    return [(run.start_mark.line + 1, run.value, run.style == LITERAL_STYLE) for run in shelled]


def workflow_runs(data: bytes) -> list:
    """
    Args:
        data: Workflow file content.

    Returns:
        (entity, run node, step node, scopes) per `run:` step, scopes being
        the nodes of its job and workflow, see step_shell(). Each node is
        visited once.
    """
    try:
        root = yaml.compose(data, Loader=yaml.SafeLoader)
    except yaml.YAMLError:
        return []
    found = []
    seen = set()
    for job, node in mapping_items(mapping_value(root, "jobs")):
        steps = mapping_value(node, "steps") if first_visit(seen, node) else None
        if steps is not None and first_visit(seen, steps):
            found += job_scripts(job, steps, seen, (node, root))
    return found


def job_scripts(job: str, steps, seen: set, scopes: tuple) -> list:
    found = []
    for index, step in enumerate(sequence_items(steps)):
        run = mapping_value(step, "run") if first_visit(seen, step) else None
        if isinstance(run, yaml.ScalarNode):
            label = scalar(mapping_value(step, "id")) or scalar(mapping_value(step, "name"))
            found.append((f"{job}/{label or index}", run, step, scopes))
    return found


def step_shell(step, scopes: tuple):
    """
    Args:
        step: Node of one workflow step.
        scopes: Nodes of its job and its workflow, whose defaults.run.shell
            applies where the step sets no shell.

    Returns:
        The program name of the first shell set, such as bash for
        `bash -e {0}`; None where none is set, so the runner's own runs it,
        or where an expression picks it, so the step is still read.
    """
    defaults = [mapping_value(mapping_value(mapping_value(scope, "defaults"), "run"), "shell") for scope in scopes]
    named = [value for value in map(scalar, [mapping_value(step, "shell"), *defaults]) if value and value.split()]
    program = PurePosixPath(named[0].split()[0]).name if named else None
    return None if program and program.startswith("${{") else program


def first_visit(seen: set, node) -> bool:
    if id(node) in seen:
        return False
    seen.add(id(node))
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
