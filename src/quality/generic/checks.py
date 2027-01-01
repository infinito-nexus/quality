import posixpath
import re

from quality.declared.defaults import BUILTINS as DEFAULT_BUILTINS
from quality.gate import code_hit, row_hits
from quality.generic import markdown, python, shell
from quality.generic.delivery.checks import BUILTINS as DELIVERY_BUILTINS
from quality.generic.documents import anchors, changelog, credits, requirements
from quality.generic.documents.readme import BUILTINS as README_BUILTINS
from quality.generic.documents.releases import BUILTINS as RELEASE_BUILTINS
from quality.generic.naming import BUILTINS as NAMING_BUILTINS
from quality.generic.python.encoding import misread
from quality.generic.source import (
    envfile,
    fallback,
    markup,
    pipefail,
    scripts,
    tasks,
    testfile,
    unused,
)
from quality.generic.source.jinja.statements import broken_template
from quality.generic.source.make import calls as make_calls
from quality.generic.source.make import reader as make_reader
from quality.generic.source.make import tree as make_tree
from quality.generic.workflows import BUILTINS as WORKFLOW_BUILTINS
from quality.ruledata import require


def per_file(rows_of):
    """
    Args:
        rows_of: Function from the text of a file to the lines it holds a
            finding on.

    Returns:
        The builtin that applies it to every file of the rule.
    """
    return per_path(lambda text, _path: rows_of(text))


def per_path(rows_of):
    """
    Args:
        rows_of: Function from the text and the path of a file to the lines
            it holds a finding on.

    Returns:
        The builtin that applies it to every file of the rule.
    """

    def check(item, snapshot) -> list:
        hits = []
        for path in item.files:
            text = snapshot.data(path).decode("utf-8", "replace")
            hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in rows_of(text, path)]
        return hits

    return check


def per_data(rows_of):
    """
    Args:
        rows_of: Function from the bytes of a file to the lines it holds a
            finding on.

    Returns:
        The builtin that applies it to every file of the rule.
    """
    return lambda item, snapshot: row_hits(item, snapshot, lambda path: rows_of(snapshot.data(path)))


def name_pattern(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose enforcer sets `pattern`, a regex for the base
            name of a file.
        snapshot: Snapshot holding the files.

    Returns:
        One finding per file whose base name the pattern matches.
    """
    pattern = re.compile(require(item.binding.settings, "pattern", f"enforcer of {item.binding.rule.id}"))
    return [
        code_hit(item.binding.rule, path, None, "", snapshot)
        for path in item.files
        if pattern.search(posixpath.basename(path))
    ]


def tree_lookup(snapshot):
    """
    Args:
        snapshot: Snapshot of the whole tree or index.

    Returns:
        The files of the snapshot, unread and linked entries included, and
        its folders with `.` for the root.
    """
    names = {*snapshot.files, *snapshot.unchecked, *snapshot.irregular}
    folders = {"."} | {"/".join(parts[:depth]) for parts in (name.split("/") for name in names) for depth in range(1, len(parts))}
    return names, folders


def with_tree(judge):
    """
    Args:
        judge: Function from a document, its folder, the tree of
            tree_lookup() and the rule's `index_pages` setting to the lines
            of its findings.

    Returns:
        The builtin that applies it to every file of the rule.
    """

    def check(item, snapshot) -> list:
        tree = tree_lookup(snapshot)
        pages = require(item.binding.settings, "index_pages", f"enforcer of {item.binding.rule.id}")
        hits = []
        for path in item.files:
            text = snapshot.data(path).decode("utf-8", "replace")
            hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in judge(text, posixpath.dirname(path), tree, pages)]
        return hits

    return check


def broken_markdown_links(item, snapshot) -> list:
    """
    Args:
        item: Bound rule whose `index_pages` setting names the files that
            stand in for a folder.
        snapshot: Snapshot of the whole tree or index.

    Returns:
        One finding per link whose file or folder does not stand, and per
        link to an anchor the named Markdown file does not hold.
    """
    pages = require(item.binding.settings, "index_pages", f"enforcer of {item.binding.rule.id}")
    lost = anchors.lost_anchors(item, snapshot, tree_lookup(snapshot), pages)
    return with_tree(markdown.broken_links)(item, snapshot) + [code_hit(item.binding.rule, path, row, "", snapshot) for path, row in lost]


def outside_trees(rows_of):
    """
    Args:
        rows_of: As for per_file().

    Returns:
        The builtin that applies it to every file outside the folders the
        rule's `excluded_trees` setting names, each a folder below the root.
    """

    def check(item, snapshot) -> list:
        trees = tuple(f"{tree}/" for tree in require(item.binding.settings, "excluded_trees", f"enforcer of {item.binding.rule.id}"))
        hits = []
        for path in item.files:
            if not path.startswith(trees):
                text = snapshot.data(path).decode("utf-8", "replace")
                hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in rows_of(text)]
        return hits

    return check


BUILTINS = {
    **WORKFLOW_BUILTINS,
    **NAMING_BUILTINS,
    **DELIVERY_BUILTINS,
    **DEFAULT_BUILTINS,
    **README_BUILTINS,
    **RELEASE_BUILTINS,
    "name-pattern": name_pattern,
    "markdown-broken-link": broken_markdown_links,
    "credit-mismatch": credits.credit_mismatches,
    "package-changelog": changelog.package_changelogs,
    "requirement-state": per_file(requirements.stateless),
    "markdown-unlinked-path": with_tree(markdown.unlinked_paths),
    "download-no-retry": per_file(shell.download_no_retry),
    "css-vendor-pseudo-list": per_path(markup.mixed_vendor_lists),
    "jinja-syntax": per_file(broken_template),
    "jinja-leaked-expression": markup.leaked_expressions,
    "static-template": per_data(markup.without_tags),
    "env-empty-fallback": per_file(fallback.unhandled_empty),
    "sh-pipefail-python": per_file(pipefail.python_rows),
    "sh-pipefail-yaml": per_data(pipefail.task_rows),
    "dnf-no-assume-yes": per_data(tasks.unanswered),
    "env-file-syntax": envfile.env_check(envfile.broken_lines),
    "env-key-order": envfile.env_check(envfile.unsorted_keys),
    "env-comment-lines": envfile.env_paths(envfile.comment_rows),
    "make-phony": make_tree.phony_gaps,
    "make-missing-target": make_calls.missing_goals,
    "make-target-order": per_file(make_reader.unsorted_targets),
    "make-comment-schema": per_file(make_reader.comment_schema),
    "import-both-forms": per_path(python.import_both_forms),
    "all-imported-name": outside_trees(python.all_imported_name),
    "mixed-tuple-return": per_file(python.mixed_tuple_return),
    "python-encoding": per_data(misread),
    "typed-pass": per_file(python.typed_passes),
    "python-shebang": scripts.python_shebang,
    "shell-not-executable": scripts.not_executable,
    "self-path-reference": scripts.self_reference,
    "empty-test-file": per_file(testfile.empty_test_file),
    "unused-global": unused.unread_everywhere(unused.unread_globals, unused.no_folders),
    "unused-alias": unused.unread_everywhere(unused.unread_aliases, unused.typed_packages),
    "unused-hidden-local": per_file(unused.unread_hidden_locals),
}
