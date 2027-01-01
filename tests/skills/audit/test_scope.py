import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

from tests.skills.audit.support import SCRIPTS, loaded

PLAN = {"tree": "a" * 40, "range": "v1.0.0..HEAD", "upstream": "b" * 40, "profile": "quick", "budget": 4, "carry": None}


@pytest.fixture
def scope(monkeypatch):
    module = loaded("audit_scope", SCRIPTS / "scope.py")
    monkeypatch.setitem(sys.modules, "scope", module)
    return module


@pytest.fixture
def docs(scope, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return loaded("audit_docscope", SCRIPTS / "docscope.py")


@pytest.fixture
def objects(scope):
    return loaded("audit_objects", SCRIPTS / "objects.py")


@pytest.fixture
def rundir(scope, monkeypatch):
    monkeypatch.setitem(sys.modules, "seeding", loaded("audit_seeding", SCRIPTS / "seeding.py"))
    return loaded("audit_rundir", SCRIPTS / "rundir.py")


@pytest.fixture
def audit_script(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    with mock.patch.dict(sys.modules):
        yield loaded("audit_script", SCRIPTS / "audit.py")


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


@pytest.fixture
def without_root(scope, monkeypatch, tmp_path):
    real = Path.stat

    def shown(self, **options):
        status = real(self, **options)
        if self in tmp_path.parents:
            return os.stat_result((0o40755, 0, 0, 2, 0, 0, 0, 0, 0, 0))
        if self == tmp_path or tmp_path in self.parents:
            return os.stat_result((status.st_mode, 0, 0, 2, 65534, 0, 0, 0, 0, 0))
        return status

    monkeypatch.setattr(scope, "overflow", lambda: 65534)
    monkeypatch.setattr(Path, "stat", shown)


def test_an_out_under_a_sticky_shared_overflow_directory_is_refused_naming_it(scope, without_root, tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o1777)
    with pytest.raises(scope.Usage, match=f"under {shared},"):
        scope.output_dir(tmp_path / "repo", str(shared / "out"))


def test_an_out_under_overflow_directories_only_their_owner_writes_is_accepted(scope, without_root, tmp_path):
    private = tmp_path / "private"
    private.mkdir()
    private.chmod(0o755)
    assert scope.output_dir(tmp_path / "repo", str(private / "out")) == private / "out"


def test_an_out_git_cannot_judge_is_refused_with_the_reason_git_gives(scope, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    scope.git(repo, "init", "-q", "-b", "main")
    with pytest.raises(scope.Usage, match="lies in the tracked tree"):
        scope.output_dir(repo, str(repo / "out"))
    (repo / ".git" / "index").write_bytes(b"broken")
    with pytest.raises(scope.Usage, match=r"^git check-ignore exited \d+: .*index"):
        scope.output_dir(repo, str(repo / "out"))


def test_a_leaf_swapped_for_a_link_right_after_resolve_never_receives_a_write(scope, monkeypatch, tmp_path):
    out = tmp_path / "out"
    out.mkdir(mode=0o700)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(mode=0o700)
    real = Path.resolve

    def swapping(self, **options):
        resolved = real(self, **options)
        if resolved == out and not out.is_symlink():
            out.rename(tmp_path / "original")
            out.symlink_to(elsewhere)
        return resolved

    monkeypatch.setattr(Path, "resolve", swapping)
    with pytest.raises(scope.Usage):
        folder = scope.output_dir(tmp_path / "repo", str(out))
        scope.put(folder, "plan.json", "{}")
    assert list(elsewhere.iterdir()) == []


def stopped(_handle: int) -> None:
    raise KeyboardInterrupt


def test_a_write_refuses_a_file_with_a_second_hard_link(scope, tmp_path):
    folder = scope.output_dir(tmp_path / "repo", str(tmp_path / "out"))
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text("kept", encoding="utf-8")
    (folder / "plan.json").hardlink_to(elsewhere)
    with pytest.raises(scope.Usage, match="one link"):
        scope.put(folder, "plan.json", "{}")
    assert elsewhere.read_text(encoding="utf-8") == "kept"


def test_an_interrupted_write_leaves_the_earlier_file_whole(scope, tmp_path, monkeypatch):
    folder = scope.output_dir(tmp_path / "repo", str(tmp_path / "out"))
    scope.put(folder, "plan.json", "earlier")
    with monkeypatch.context() as patched:
        patched.setattr(os, "fsync", stopped)
        with pytest.raises(KeyboardInterrupt):
            scope.put(folder, "plan.json", "newer")
    assert (folder / "plan.json").read_text(encoding="utf-8") == "earlier"
    scope.put(folder, "plan.json", "newer")
    assert {path.name: path.read_text(encoding="utf-8") for path in folder.iterdir()} == {"plan.json": "newer"}


def written(folder: Path) -> dict:
    return {path.name: path.read_text(encoding="utf-8") for path in folder.iterdir()}


@pytest.fixture
def overlapping(scope, tmp_path, monkeypatch):
    """
    Returns:
        A function that writes plan.json and lets another run of the same
        --out do its whole write just before this one puts its file in place.
    """
    folder = scope.output_dir(tmp_path / "repo", str(tmp_path / "out"))
    real = os.fsync

    def run(other, text: str) -> dict:
        def between(handle: int) -> None:
            monkeypatch.setattr(os, "fsync", real)
            other(folder)
            real(handle)

        monkeypatch.setattr(os, "fsync", between)
        scope.put(folder, "plan.json", text)
        return written(folder)

    return run


def test_two_runs_writing_one_file_at_once_each_finish(scope, overlapping):
    assert overlapping(lambda folder: scope.put(folder, "plan.json", "second"), "first") == {"plan.json": "first"}


def test_an_interrupted_run_takes_nothing_from_another_run(scope, overlapping, monkeypatch):
    def interrupted(folder: Path) -> None:
        with monkeypatch.context() as patched:
            patched.setattr(os, "fsync", stopped)
            with pytest.raises(KeyboardInterrupt):
                scope.put(folder, "plan.json", "interrupted")

    assert overlapping(interrupted, "whole") == {"plan.json": "whole"}


def test_an_interrupted_attestation_leaves_the_earlier_one_whole(audit_script, tmp_path, monkeypatch):
    folder = audit_script.output_dir(tmp_path / "repo", str(tmp_path / "out"))
    earlier = {"tree": PLAN["tree"], "verdict": "pass"}
    audit_script.written(folder, earlier)
    real = os.fdopen

    def cut_off(*args, **options):
        stream = real(*args, **options)
        write = stream.write

        def half(text: str) -> None:
            write(text[: len(text) // 2])
            stream.flush()
            raise KeyboardInterrupt

        stream.write = half
        return stream

    with monkeypatch.context() as patched:
        patched.setattr(os, "fdopen", cut_off)
        with pytest.raises(KeyboardInterrupt):
            audit_script.written(folder, earlier | {"verdict": "partial"})
    assert {name: json.loads(body) for name, body in written(folder).items()} == {f"attestation-{PLAN['tree']}.json": earlier}


def test_an_out_path_through_a_symbolic_link_is_refused(scope, tmp_path):
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    (tmp_path / "link").symlink_to(real)
    with pytest.raises(scope.Usage, match="symbolic link"):
        scope.output_dir(tmp_path / "repo", str(tmp_path / "link" / "out"))
    assert not (real / "out").exists()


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
def test_manifests_and_agent_instructions_are_no_documentation(docs, name):
    assert docs.documentation(name, frozenset()) is False


@pytest.mark.parametrize("name", ["docs/CONVENTIONS.md", "docs/release.prompt.md", "docs/review.chatmode.md"])
def test_agent_instructions_under_a_docs_folder_are_no_documentation(docs, name):
    assert docs.documentation(name, frozenset()) is False


@pytest.mark.parametrize("name", ["docs/requirements/scan/013-results.md", "README.md", "docs/guide.txt", "CHANGELOG.md", "docs/img/a.png"])
def test_plain_documents_stay_documentation(docs, name):
    assert docs.documentation(name, frozenset()) is True


def test_a_file_a_manifest_pulls_in_is_no_documentation(docs):
    assert docs.documentation("base.txt", frozenset({"base.txt"})) is False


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
def test_manifest_includes_resolve_against_the_manifest_folder(scope, docs, tmp_path, text, pulled):
    repo = tmp_path / "repo"
    (repo / "deps").mkdir(parents=True)
    (repo / "deps" / "requirements.txt").write_text(text, encoding="utf-8")
    scope.git(repo, "init", "-q", "-b", "main")
    committed(scope, repo, "deps")
    assert docs.included(repo, ("HEAD",)) == frozenset(pulled)


@pytest.mark.parametrize(
    ("line", "pulled"),
    [
        ('COPY --chmod=644 ["docs/*.txt", "/app/"]', {"docs/*.txt"}),
        ('ADD --chown=app:app --link ["docs/pins.txt", "/app/"]', {"docs/pins.txt"}),
        ('COPY --from=build --chmod=644 ["docs/*.txt", "/app/"]', set()),
    ],
    ids=["copy", "add", "other-stage"],
)
def test_options_before_a_json_source_list_are_parsed_apart(docs, line, pulled):
    assert docs.copied("Dockerfile", f"FROM python:3\n{line}\n") == pulled


def test_an_artifact_past_the_validator_limit_is_refused_before_it_is_read(scope, rundir, tmp_path):
    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    with (run / "findings.json").open("wb") as stream:
        stream.truncate(rundir.INPUT_BYTES + 1)
    with pytest.raises(scope.Usage, match="bytes"):
        rundir.contents(run, ("findings.json",))


def cut_short(_directory: int, folder: Path, name: str, text: str) -> None:
    (folder / name).write_text(text[: len(text) // 2], encoding="utf-8")


def test_a_second_prepare_keeps_a_matching_binding_untouched(scope, rundir, tmp_path, monkeypatch):
    folder = scope.output_dir(tmp_path / "repo", str(tmp_path / "out"))
    rundir.started(folder, PLAN)
    monkeypatch.setattr(rundir, "put_at", cut_short)
    rundir.started(folder, PLAN)
    assert rundir.bound(rundir.run_dir(folder, PLAN)) == rundir.binding(PLAN)


def test_an_out_dir_swapped_for_a_link_after_its_check_never_receives_the_run(scope, rundir, tmp_path):
    folder = scope.output_dir(tmp_path / "repo", str(tmp_path / "out"))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(mode=0o700)
    folder.rename(tmp_path / "original")
    folder.symlink_to(elsewhere)
    with pytest.raises(scope.Usage, match="changed since it was checked"):
        rundir.started(folder, PLAN)
    assert list(elsewhere.iterdir()) == []


def test_an_out_dir_swapped_for_a_link_after_its_check_never_gets_or_loses_a_store(scope, objects, tmp_path):
    folder, elsewhere = tmp_path / "out", tmp_path / "elsewhere"
    kept = objects.store(elsewhere, "a" * 40)
    kept.mkdir(parents=True)
    folder.symlink_to(elsewhere)
    with pytest.raises(scope.Usage, match="changed since it was checked"):
        objects.dropped(folder, "a" * 40)
    with pytest.raises(scope.Usage, match="changed since it was checked"), objects.anchored(objects.store(folder, "b" * 40)):
        pass
    assert list(elsewhere.iterdir()) == [kept]


def test_a_store_replaced_while_git_fills_it_ends_the_audit(scope, objects, tmp_path):
    kept = objects.store(tmp_path, "a" * 40)
    with objects.anchored(kept):
        assert kept.is_dir()
    with pytest.raises(scope.Usage, match="was replaced"), objects.anchored(kept):
        kept.rename(tmp_path / "moved")
        kept.mkdir()


def test_a_store_swapped_and_put_back_while_git_fills_it_gets_every_object(scope, objects, tmp_path):
    repo, kept, aside = tmp_path / "repo", objects.store(tmp_path, "a" * 40), tmp_path / "aside"
    scope.git(tmp_path, "init", "-q", "-b", "main", str(repo))
    (repo / "a.txt").write_text("one\n", encoding="utf-8")
    committed(scope, repo, "base")
    with objects.anchored(kept) as directory, open(os.devnull, "rb") as nothing:
        kept.rename(aside)
        kept.mkdir()
        with objects.streamed(repo, (*objects.PACKED, "--all"), scope.audit_env(), nothing) as packed:
            indexed = objects.indexing(repo, directory, packed)
        assert (indexed.returncode, list(kept.iterdir())) == (0, []), indexed.stderr
        kept.rmdir()
        aside.rename(kept)
    assert [path.suffix for path in kept.rglob("*.pack")] == [".pack"]


def test_a_name_that_is_no_utf8_ends_the_audit_as_a_usage_error(scope, tmp_path):
    scope.git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / os.fsdecode(b"caf\xe9.txt")).write_text("one\n", encoding="utf-8")
    committed(scope, tmp_path, "base")
    with pytest.raises(scope.Usage, match="no UTF-8"):
        scope.git(tmp_path, "ls-tree", "-z", "--name-only", "HEAD")


def test_nested_includes_and_linked_manifests_are_followed(scope, docs, tmp_path):
    repo = tmp_path / "repo"
    (repo / "ci").mkdir(parents=True)
    (repo / "deps").mkdir()
    (repo / "requirements.txt").write_text("-r ci/common.txt\n", encoding="utf-8")
    (repo / "ci" / "common.txt").write_text("-r base.txt\n", encoding="utf-8")
    (repo / "deps" / "real.txt").write_text("-c pins.txt\n", encoding="utf-8")
    (repo / "constraints.txt").symlink_to("deps/real.txt")
    scope.git(repo, "init", "-q", "-b", "main")
    committed(scope, repo, "nested")
    assert docs.included(repo, ("HEAD",)) == {"ci/common.txt", "ci/base.txt", "deps/real.txt", "deps/pins.txt"}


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


def test_a_replace_ref_never_changes_the_planned_files(scope, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "app.py").write_text("print(1)\n", encoding="utf-8")
    scope.git(repo, "init", "-q", "-b", "main")
    committed(scope, repo, "base")
    base = scope.git(repo, "rev-parse", "HEAD").strip()
    (repo / "app.py").write_text("print(2)\n", encoding="utf-8")
    committed(scope, repo, "real")
    real = scope.git(repo, "rev-parse", "HEAD").strip()
    scope.git(repo, "reset", "-q", "--hard", base)
    (repo / "README.md").write_text("doc\n", encoding="utf-8")
    committed(scope, repo, "decoy")
    scope.git(repo, "replace", real, scope.git(repo, "rev-parse", "HEAD").strip())
    first, last = scope.pinned(repo, base, real)
    assert (first, last) == (scope.git(repo, "rev-parse", f"{base}^{{tree}}").strip(), real)
    assert scope.changed(repo, first, last) == ["app.py"]
    environment = {name: value for name, value in os.environ.items() if name != "GIT_NO_REPLACE_OBJECTS"}
    honoured = subprocess.run(["git", "diff", "--name-only", base, real], cwd=repo, env=environment, capture_output=True, text=True, check=True)
    assert honoured.stdout.split() == ["README.md"]


def test_a_first_release_starts_at_the_empty_tree(scope, docs, tmp_path):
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
    assert docs.included(repo, (empty, "HEAD")) == {"ci/base.txt"}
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
