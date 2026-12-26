import posixpath
import re

from quality.declared.pins import COMPOSE_NAME
from quality.gate import code_hit, row_hits
from quality.generic import dockerfile
from quality.generic.delivery import compose, inputs, references
from quality.generic.delivery.codeql import BUILTINS as CODEQL_BUILTINS
from quality.generic.delivery.coverage import BUILTINS as COVERAGE_BUILTINS
from quality.generic.delivery.mounts import missing_sources, variables
from quality.generic.delivery.rights import BUILTINS as RIGHTS_BUILTINS
from quality.generic.delivery.tree import Tree
from quality.kinds import TEMPLATE_KIND, lower_suffix
from quality.ruledata import require

OVERRIDE_NAME = re.compile(r"(?:.+\.)?override\.ya?ml", re.IGNORECASE)
YAML_SUFFIXES = (".yml", ".yaml")
WORKFLOW, SHELL = "workflow", "shell"


def parsed_text(snapshot, path: str) -> str:
    """
    Args:
        snapshot: Snapshot holding the file.
        path: One of its files.

    Returns:
        Its text, a template's Jinja masked; empty for a binary file.
    """
    data = snapshot.text(path)
    return "" if data is None else snapshot.kind_map.parser_text(path, data.decode("utf-8", "replace"))


def per_text(rows_of):
    """
    Args:
        rows_of: Function from the path and the parsed_text() of a file to
            the lines it holds a finding on.

    Returns:
        The builtin that applies it to every file of the rule.
    """
    return lambda item, snapshot: row_hits(item, snapshot, lambda path: rows_of(path, parsed_text(snapshot, path)))


def dockerfile_rows(rows_of):
    return per_text(lambda _path, text: rows_of(text))


def rendered_name(snapshot, path: str) -> str:
    """
    Args:
        snapshot: Snapshot holding the file.
        path: One of its files.

    Returns:
        Its name without the suffixes of a template.
    """
    return snapshot.kind_map.layers(path)[-1].name


def bare_dollar(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its YAML files and templates.
        snapshot: Snapshot holding the files.

    Returns:
        One finding per line of compose.bare_dollars() in each file whose
        name is that of a compose file or whose services set an image or a
        build.
    """
    hits = []
    for path in item.files:
        text = parsed_text(snapshot, path)
        if COMPOSE_NAME.fullmatch(rendered_name(snapshot, path)) or any(service.defined() for service in compose.services(path, text)):
            hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in compose.bare_dollars(text)]
    return hits


def bind_missing(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose `env_files` setting names the files that set
            the variables of a compose file.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per line of missing_sources() in each compose file.
    """
    env_files = require(item.binding.settings, "env_files", f"enforcer of {item.binding.rule.id}")
    tree = Tree(snapshot)
    tables, known = {}, {}
    hits = []
    for path in item.files:
        sources = compose.bind_sources(path, parsed_text(snapshot, path))
        folder = posixpath.dirname(path)
        if sources and folder not in tables:
            tables[folder] = variables(folder, env_files, tree, known)
        rows = missing_sources(sources, folder, tables[folder], tree) if sources else []
        hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in rows]
    return hits


def defined_services(snapshot) -> dict:
    """
    Args:
        snapshot: Snapshot of the whole tree or index.

    Returns:
        The names of the services its compose files and their templates
        define, those of the override files as False and those of the others
        as True.
    """
    paths = [path for path in snapshot.paths() if rendered_name(snapshot, path).endswith(YAML_SUFFIXES) and path not in snapshot.links]
    snapshot.export(paths)
    defined = {False: set(), True: set()}
    for path in paths:
        names = {service.name for service in compose.services(path, parsed_text(snapshot, path)) if service.defined()}
        defined[OVERRIDE_NAME.fullmatch(rendered_name(snapshot, path)) is None] |= names
    return defined


def override_undefined(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its YAML files.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per service of an override file that no compose file of
        the repository defines; none where the repository holds no compose
        file but overrides, since their base is elsewhere.
    """
    extended = {path: compose.services(path, parsed_text(snapshot, path)) for path in item.files if OVERRIDE_NAME.fullmatch(posixpath.basename(path))}
    if not any(extended.values()):
        return []
    defined = defined_services(snapshot)
    if not defined[True]:
        return []
    known = defined[True] | defined[False]
    return [
        code_hit(item.binding.rule, path, service.line, "", snapshot)
        for path, services in extended.items()
        for service in services
        if service.name not in known
    ]


def workflow_missing_file(item, snapshot) -> list:
    """
    Args:
        item: Bound rule with its workflows, shell scripts and Makefiles.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per line that names a workflow, an action or a script
        the repository does not hold. A template is left out, since it may
        become a file of another repository.
    """
    tree = Tree(snapshot)
    hits = []
    for path in item.files:
        if lower_suffix(path) in snapshot.kind_map.known[TEMPLATE_KIND]:
            continue
        text = parsed_text(snapshot, path)
        rows = references.stale_workflows(text, tree)
        if WORKFLOW in item.kinds[path]:
            workflow = references.Workflow(path, text)
            rows += references.missing_actions(workflow, tree) + references.missing_scripts(workflow, tree)
        if SHELL in item.kinds[path]:
            rows += references.missing_helpers(text, posixpath.dirname(path), tree)
        hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in sorted(set(rows))]
    return hits


def input_undocumented(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose `pages` setting maps `secrets` and `vars` to
            the page that documents them, and whose `provided` setting lists
            the secrets GitHub sets itself.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per line of inputs.undocumented() in each workflow. A
        repository without a page is not judged for its kind.
    """
    where = f"enforcer of {item.binding.rule.id}"
    named = require(item.binding.settings, "pages", where)
    provided = frozenset(require(item.binding.settings, "provided", where))
    pages = {kind: inputs.documented(parsed_text(snapshot, page)) for kind, page in named.items() if page in snapshot.files}
    return [
        code_hit(item.binding.rule, path, row, "", snapshot)
        for path in item.files
        for row in inputs.undocumented(parsed_text(snapshot, path), pages, provided)
    ]


BUILTINS = {
    **CODEQL_BUILTINS,
    **COVERAGE_BUILTINS,
    **RIGHTS_BUILTINS,
    "workflow-input-undocumented": input_undocumented,
    "workflow-missing-file": workflow_missing_file,
    "compose-build-host-network": per_text(compose.host_network_builds),
    "compose-bare-dollar": bare_dollar,
    "compose-bind-missing": bind_missing,
    "compose-override-undefined": override_undefined,
    "apt-no-retries": dockerfile_rows(dockerfile.apt_without_retries),
    "apt-stale-lists": dockerfile_rows(dockerfile.stale_apt_lists),
    "dockerfile-arg-scope": dockerfile_rows(dockerfile.undeclared_from_args),
    "dockerfile-pip-pin": dockerfile_rows(dockerfile.inline_pip_pins),
}
