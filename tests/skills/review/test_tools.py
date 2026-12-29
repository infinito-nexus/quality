import os
import shutil
from types import SimpleNamespace

import pytest

from quality.process import Completed
from tests.skills.review.support import module
from tests.unit.stubs import install_stub

tools = module("tools")

UNREADABLE = "medusa version unreadable"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    folder = tmp_path / "repo"
    (folder / ".git").mkdir(parents=True)
    monkeypatch.setenv("PATH", f"{folder / 'bin'}{os.pathsep}{os.environ['PATH']}")
    return folder


def version_of(repo, program) -> str:
    change = SimpleNamespace(repo=SimpleNamespace(root=str(repo)))
    return tools.medusa_version(change, f"security: medusa {program} from PATH\n".encode())


def test_the_version_of_the_medusa_that_scanned_is_named(repo, tmp_path):
    assert version_of(repo, install_stub(tmp_path / "own", "medusa", "shell/tool.sh", {"stdout": "2026.7.0"})) == "medusa 2026.7.0"


def test_a_medusa_of_the_reviewed_repository_never_starts(repo, tmp_path):
    planted = install_stub(repo / "bin", "medusa", "shell/tool.sh", {"touch": tmp_path / "ran", "stdout": "2026.7.0"})
    assert version_of(repo, planted) == UNREADABLE
    assert not (tmp_path / "ran").exists()


def test_an_interpreter_of_the_reviewed_repository_never_starts_medusa(repo, tmp_path):
    planted = install_stub(repo / "bin", "kvb-quality-python", "shell/tool.sh", {"touch": tmp_path / "ran", "stdout": "2026.7.0"})
    assert shutil.which("kvb-quality-python") == str(planted)
    assert version_of(repo, install_stub(tmp_path / "own", "medusa", "python/probe.py", {})) != "medusa 2026.7.0"
    assert not (tmp_path / "ran").exists()


def test_the_medusa_asked_for_its_version_gets_no_folder_of_the_reviewed_repository(repo, tmp_path, monkeypatch):
    given = []

    def answered(_argv, cwd, env, _seconds):
        given.append((cwd, env["PATH"], env["PYTHONPATH"]))
        return Completed(0, b"2026.7.0", b"")

    monkeypatch.setattr(tools, "run", answered)
    kept = str(tmp_path / "programs")
    monkeypatch.setenv("PATH", os.pathsep.join([str(repo / "bin"), "bin", "", kept]))
    monkeypatch.setenv("PYTHONPATH", f"{repo / 'src'}{os.pathsep}{tmp_path / 'lib'}")
    version_of(repo, install_stub(tmp_path / "own", "medusa", "shell/tool.sh", {}))
    assert given == [(str(tmp_path / "own"), kept, str(tmp_path / "lib"))]


@pytest.mark.parametrize("search", ["", os.pathsep, ".", "{repo}", "{linked}"])
def test_a_script_of_the_review_imports_nothing_of_the_reviewed_repository(repo, tmp_path, monkeypatch, search):
    (tmp_path / "linked").symlink_to(repo)
    search = search.format(repo=repo, linked=tmp_path / "linked")
    script = tmp_path / "own" / "script.py"
    script.parent.mkdir()
    script.write_text("import planted\n", encoding="utf-8")
    (repo / "planted.py").write_text("print('planted')\n", encoding="utf-8")
    library = tmp_path / "lib"
    library.mkdir()
    (library / "planted.py").write_text("print('own')\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", f"{search}{os.pathsep}{library}")
    change = SimpleNamespace(repo=SimpleNamespace(root=str(repo)))
    assert tools.launched([str(script)], change, 60).stdout == b"own\n"
