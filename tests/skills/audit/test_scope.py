import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

SCOPE = Path(__file__).resolve().parents[3] / "skills" / "kvb-quality-audit" / "scripts" / "scope.py"


@pytest.fixture
def scope():
    spec = importlib.util.spec_from_file_location("audit_scope", SCOPE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "raw",
    ["it's a ü.py", "a\ue000b.py", "a\nb'\\c\x1b[2J", "x\u0378y", "\udcff.py"],
    ids=["printable", "private-use", "control-quote-backslash", "unassigned", "undecodable-byte"],
)
def test_a_shell_word_is_printable_and_bash_expands_it_to_the_same_bytes(scope, raw):
    word = scope.shell_word(raw)
    expanded = subprocess.run(["bash", "-c", f"printf %s {word}"], capture_output=True, check=True, env={"LC_ALL": "C"}).stdout
    assert word.isprintable()
    assert expanded == os.fsencode(raw)


@pytest.mark.parametrize(
    ("uid_map", "mapped"),
    [("0 0 4294967295\n", True), ("1000 1000 1\n", False), ("0 1000 1\n", True), ("1 100000 65536\n", False)],
)
def test_only_a_namespace_without_root_has_an_unmapped_owner(scope, uid_map, mapped):
    assert scope.maps_root(uid_map) is mapped


@pytest.mark.parametrize(
    ("owner", "mode", "unmapped", "changeable"),
    [
        (65534, 0o41777, 65534, True),
        (65534, 0o40775, 65534, True),
        (65534, 0o40755, 65534, False),
        (65534, 0o40555, 65534, False),
        (65534, 0o40755, None, True),
        (0, 0o41777, None, False),
        (0, 0o40777, None, True),
        ("self", 0o40755, 65534, False),
    ],
)
def test_an_unmapped_owner_counts_only_for_a_directory_nobody_else_can_write(scope, owner, mode, unmapped, changeable):
    uid = os.getuid() if owner == "self" else owner
    status = os.stat_result((mode, 0, 0, 2, uid, 0, 0, 0, 0, 0))
    assert scope.foreign(status, unmapped) is changeable


def test_a_write_refuses_an_out_dir_swapped_for_a_link(scope, tmp_path):
    folder = scope.output_dir(tmp_path / "repo", str(tmp_path / "out"))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(mode=0o700)
    folder.rmdir()
    folder.symlink_to(elsewhere)
    with pytest.raises(scope.Usage, match="changed since it was checked"):
        scope.put(folder, "plan.json", "{}")
    assert list(elsewhere.iterdir()) == []


def test_a_write_lands_private_in_the_checked_out_dir(scope, tmp_path):
    folder = scope.output_dir(tmp_path / "repo", str(tmp_path / "out"))
    scope.put(folder, "plan.json", "{}")
    assert ((folder / "plan.json").read_text(encoding="utf-8"), (folder / "plan.json").stat().st_mode & 0o777) == ("{}", 0o600)


@pytest.mark.parametrize(
    "name",
    [
        "constraints/prod.txt",
        ".github/copilot-instructions.md",
        ".github/instructions/python.instructions.md",
        ".cursor/rules/a.md",
        "docs/agents/a.md",
        "AGENT.md",
        "CLAUDE.local.md",
        "dev-requirements.txt",
        "test-requirements.txt",
        "pip-constraints.in",
        ".github/prompts/release.prompt.md",
        ".github/chatmodes/a.chatmode.md",
        ".clinerules/a.md",
        ".opencode/agent/x.md",
        "CONVENTIONS.md",
        "packages.txt",
        "scripts/packages.txt",
        "src/NOTES.rst",
    ],
)
def test_manifests_and_agent_instructions_are_no_documentation(scope, name):
    assert scope.documentation(name, frozenset()) is False


@pytest.mark.parametrize("name", ["docs/requirements/scan/013-results.md", "README.md", "docs/guide.txt", "CHANGELOG.md", "docs/img/a.png"])
def test_plain_documents_stay_documentation(scope, name):
    assert scope.documentation(name, frozenset()) is True


def test_a_file_a_manifest_pulls_in_is_no_documentation(scope):
    assert scope.documentation("base.txt", frozenset({"base.txt"})) is False


@pytest.mark.parametrize(
    ("text", "pulled"),
    [
        ("-r base.txt\n", {"deps/base.txt"}),
        ("--requirement=../shared.txt\nflask==3\n", {"shared.txt"}),
        ("-c pins.txt\n--constraint lock.txt\n", {"deps/pins.txt", "deps/lock.txt"}),
        ("flask==3\n# -r not.txt\n", set()),
        ("-rbase.txt\n", {"deps/base.txt"}),
        ("-r \\\n    base.txt\n", {"deps/base.txt"}),
    ],
)
def test_manifest_includes_resolve_against_the_manifest_folder(scope, tmp_path, text, pulled):
    repo = tmp_path / "repo"
    (repo / "deps").mkdir(parents=True)
    (repo / "deps" / "requirements.txt").write_text(text, encoding="utf-8")
    scope.git(repo, "init", "-q", "-b", "main")
    committed(scope, repo, "deps")
    assert scope.included(repo, ("HEAD",)) == frozenset(pulled)


def test_nested_includes_and_linked_manifests_are_followed(scope, tmp_path):
    repo = tmp_path / "repo"
    (repo / "ci").mkdir(parents=True)
    (repo / "deps").mkdir()
    (repo / "requirements.txt").write_text("-r ci/common.txt\n", encoding="utf-8")
    (repo / "ci" / "common.txt").write_text("-r base.txt\n", encoding="utf-8")
    (repo / "deps" / "real.txt").write_text("-c pins.txt\n", encoding="utf-8")
    (repo / "constraints.txt").symlink_to("deps/real.txt")
    scope.git(repo, "init", "-q", "-b", "main")
    committed(scope, repo, "nested")
    assert scope.included(repo, ("HEAD",)) == {"ci/common.txt", "ci/base.txt", "deps/real.txt", "deps/pins.txt"}


def test_a_submodule_bump_is_changed_even_when_gitmodules_ignores_it(scope, tmp_path):
    repo = tmp_path / "repo"
    (repo / "dep").mkdir(parents=True)
    (repo / ".gitmodules").write_text('[submodule "dep"]\n\tpath = dep\n\turl = ../dep\n\tignore = all\n', encoding="utf-8")
    scope.git(repo, "init", "-q", "-b", "main")
    scope.git(repo, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},dep")
    committed(scope, repo, "base")
    scope.git(repo, "update-index", "--cacheinfo", f"160000,{'2' * 40},dep")
    committed(scope, repo, "bump")
    assert scope.changed(repo, "HEAD~1", "HEAD") == ["dep"]


def committed(scope, repo: Path, message: str) -> None:
    scope.git(repo, "add", "-A")
    scope.git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false", "commit", "-q", "-m", message)


def test_a_first_release_starts_at_the_empty_tree(scope, tmp_path):
    repo = tmp_path / "repo"
    (repo / "ci").mkdir(parents=True)
    (repo / "app.py").write_text("print(1)\n", encoding="utf-8")
    (repo / "requirements.txt").write_text("-r ci/base.txt\n", encoding="utf-8")
    (repo / "ci" / "base.txt").write_text("requests\n", encoding="utf-8")
    scope.git(repo, "init", "-q", "-b", "main")
    committed(scope, repo, "root")
    empty = scope.git(repo, "hash-object", "-t", "tree", "/dev/null").strip()
    assert scope.resolved_range(repo, f"{empty}..HEAD") == (empty, "HEAD")
    assert scope.changed(repo, empty, "HEAD") == ["app.py", "ci/base.txt", "requirements.txt"]
    assert scope.included(repo, (empty, "HEAD")) == {"ci/base.txt"}
    blob = scope.git(repo, "rev-parse", "HEAD:app.py").strip()
    for option in (f"HEAD..{empty}", f"{blob}..HEAD"):
        with pytest.raises(scope.Usage):
            scope.resolved_range(repo, option)


def test_deleted_paths_and_both_sides_of_a_rename_are_changed(scope, tmp_path):
    repo = tmp_path / "repo"
    (repo / "rules").mkdir(parents=True)
    (repo / "rules" / "security.yml").write_text("- id: a\n", encoding="utf-8")
    (repo / "old.py").write_text("x = 1\n" * 20, encoding="utf-8")
    (repo / "app.py").write_text("print(1)\n", encoding="utf-8")
    scope.git(repo, "init", "-q", "-b", "main")
    committed(scope, repo, "base")
    (repo / "rules" / "security.yml").unlink()
    (repo / "old.py").rename(repo / "new.py")
    (repo / "app.py").write_text("print(2)\n", encoding="utf-8")
    committed(scope, repo, "change")
    assert scope.changed(repo, "HEAD~1", "HEAD") == ["app.py", "new.py", "old.py", "rules/security.yml"]
    assert scope.deleted(repo, "HEAD~1", "HEAD") == ["old.py", "rules/security.yml"]
