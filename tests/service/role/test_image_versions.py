import importlib.util
import os
from pathlib import Path

import pytest
import yaml

from tests.service.support import ROLE
from tests.skills.gitcase import GitCase
from tests.workflows.support import (
    IMAGE_VERSIONS,
    ancestors,
    load,
    step_index,
    uses,
    verifier_of,
    versioned,
)

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("image_versions", ROOT / ".github" / "release" / "image_versions.py")
versions = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(versions)

WEB, SCAN, PROXY = "quality-check", "scan", "proxy"
PACKAGE = "src/quality/__init__.py"
FILES = {
    "service/web/Dockerfile": "FROM python\nCOPY service/web/quality_web .\n",
    "service/web/Dockerfile.dockerignore": "*\n!service/web/quality_web\n**/__pycache__\n",
    "service/web/quality_web/pages.py": "PAGE = 1\n",
    "service/web.env": "ID=1\n",
    "service/nix/Dockerfile": "FROM nix\nCOPY src .\n",
    "service/nix/Dockerfile.dockerignore": "*\n!flake.lock\n  !src\n",
    "flake.lock": "{}\n",
    PACKAGE: '__version__ = "1.0.0"\nNAME = 1\n',
    "README.md": "# app\n",
}


def services(web: str, scan: str, proxy: str) -> dict:
    named = ((WEB, web), (SCAN, scan), (PROXY, proxy))
    text = "".join(f'# nocheck: x\n{name}:\n  image: ghcr.io/x/{name}\n\n  version: "{version}"\n' for name, version in named)
    return {versions.SERVICES: f'other:\n  version: "9.9.9"\n{text}'}


class Released(GitCase):
    def __init__(self, base: Path):
        """
        Args:
            base: Directory for a repository released as v1.0.0, every image
                at 0.1.0 in it.
        """
        self.repo = base / "repo"
        self.repo.mkdir()
        names = {f"GIT_{who}_{what}": "t@example.org" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}
        self.env = {"PATH": os.environ["PATH"], "HOME": str(base), "GIT_CONFIG_NOSYSTEM": "1", **names}
        self.git("init", "-q", "-b", "main")
        self.commit(FILES | services("0.1.0", "0.1.0", "0.1.0"))
        self.git("tag", "v1.0.0")

    def blamed(self) -> set:
        return {line.split()[0] for line in versions.reused(self.repo)}


@pytest.fixture
def released(tmp_path):
    return Released(tmp_path)


@pytest.mark.parametrize(
    ("path", "text", "images"),
    [
        ("service/web/quality_web/pages.py", "PAGE = 2\n", {WEB}),
        ("service/web/quality_web/new.py", "", {WEB}),
        ("service/web/Dockerfile", "FROM python:3\n", {WEB}),
        ("service/web/Dockerfile.dockerignore", "*\n", {WEB}),
        ("service/web.env", "ID=2\n", {WEB}),
        ("src/quality/scan.py", "SCAN = 1\n", {SCAN, PROXY}),
        ("flake.lock", '{"moved": 1}\n', {SCAN, PROXY}),
        (PACKAGE, '__version__ = "1.1.0"\nNAME = 2\n', {SCAN, PROXY}),
        (PACKAGE, '__version__ = "1.1.0"; NAME = 2\nNAME = 1\n', {SCAN, PROXY}),
        (PACKAGE, '__version__ = "1.1.0"\nNAME = 1\n', set()),
        ("README.md", "# more\n", set()),
    ],
    ids=["source", "empty-source", "dockerfile", "allow-list", "arguments", "scan-source", "lock", "release-line-and-code", "code-on-the-release-line", "release-line", "unrelated"],
)
def test_a_changed_source_needs_a_new_version_of_its_images_only(released, path, text, images):
    released.commit({path: text})
    assert released.blamed() == images
    raised = {name: "0.1.1" if name in images else "0.1.0" for name in (WEB, SCAN, PROXY)}
    released.commit({"note.txt": "raised\n", **services(*raised.values())})
    assert released.blamed() == set()


def test_a_deleted_and_a_newly_executable_source_count_as_changed(released):
    released.commit({"README.md": "# two\n"})
    (released.repo / "flake.lock").unlink()
    (released.repo / "service/web/quality_web/pages.py").chmod(0o755)
    assert released.blamed() == {WEB, SCAN, PROXY}


def test_a_failed_release_does_not_free_the_version_it_named(released):
    released.commit({"flake.lock": '{"moved": 1}\n'})
    released.git("tag", "v1.1.0")
    assert released.blamed() == {SCAN, PROXY}
    released.commit({"README.md": "# retried\n"})
    released.git("tag", "v1.1.1")
    assert released.blamed() == {SCAN, PROXY}


def test_an_older_version_is_never_named_again_for_other_sources(released):
    released.commit({"flake.lock": '{"moved": 1}\n', **services("0.1.0", "0.1.1", "0.1.1")})
    released.git("tag", "v1.1.0")
    released.commit({"flake.lock": '{"moved": 2}\n', **services("0.1.0", "0.1.0", "0.1.2")})
    assert released.blamed() == {SCAN}
    released.commit({"flake.lock": "{}\n"})
    assert released.blamed() == set()


def test_a_release_of_another_branch_keeps_its_version_too(released):
    released.git("checkout", "-q", "-b", "hotfix")
    released.commit({"flake.lock": '{"moved": 1}\n', **services("0.1.0", "0.1.1", "0.1.1")})
    released.git("tag", "v1.0.1")
    released.git("checkout", "-q", "main")
    released.commit({"flake.lock": '{"moved": 2}\n', **services("0.1.0", "0.1.1", "0.1.2")})
    released.git("tag", "v1.1.0")
    assert released.blamed() == {SCAN}


def said(repo: Path, capsys) -> tuple:
    code = versions.main([str(repo)])
    return code, capsys.readouterr().err


@pytest.mark.parametrize("depth", [("--depth", "2"), ("--no-tags",)], ids=["shallow", "no-tags"])
def test_a_checkout_without_history_or_tags_is_refused(released, tmp_path, capsys, depth):
    released.commit({"README.md": "# two\n"})
    released.commit({"README.md": "# three\n"})
    released.commit({"README.md": "# four\n"})
    released.git("clone", "-q", *depth, f"file://{released.repo}", str(tmp_path / "copy"))
    code, error = said(tmp_path / "copy", capsys)
    assert code == 1
    assert "needs the full history and its tags" in error
    assert said(released.repo, capsys) == (0, "")


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ({versions.SERVICES: 'scan:\nproxy:\n  version: "0.1.0"\n'}, "names no version of scan"),
        ({"service/web/Dockerfile.dockerignore": "!service/web/quality_web\n"}, "has to start with *"),
    ],
    ids=["no-version", "open-context"],
)
def test_what_the_check_cannot_judge_is_refused(released, capsys, files, message):
    released.commit(files)
    code, error = said(released.repo, capsys)
    assert code == 1
    assert message in error


def test_the_check_reads_every_image_of_the_role_and_its_build_files():
    text = (ROLE / "meta" / "services.yml").read_text(encoding="utf-8")
    built = {name: service["version"] for name, service in yaml.safe_load(text).items() if "image" in service}
    assert built == {name: versions.version(text, name) for name in versions.INPUTS}
    for inputs in versions.INPUTS.values():
        assert all((ROOT / path).exists() for path in versions.sources(ROOT, *inputs))


def test_the_role_builds_the_web_image_with_the_arguments_its_version_is_checked_with():
    arguments = dict(line.split("=") for line in (ROOT / "service" / "web.env").read_text(encoding="utf-8").split())
    served = yaml.safe_load((ROLE / "meta" / "services.yml").read_text(encoding="utf-8"))[WEB]
    user = yaml.safe_load((ROLE / "vars" / "main.yml").read_text(encoding="utf-8"))["QUALITY_CHECK_WEB_UID"]
    assert arguments == {"QUALITY_WEB_PORT": str(served["ports"]["internal"]["http"]), "QUALITY_WEB_ID": str(user)}


def test_image_versions_are_checked_before_a_release_builds():
    jobs = load("release.yml")["jobs"]
    gated = versioned(jobs).keys()
    assert {name for name in jobs if not ({name} | ancestors(jobs, name)) & gated} == {verifier_of(jobs)}


@pytest.mark.parametrize("workflow", ["release.yml", "tests.yml"])
def test_image_versions_are_compared_with_the_full_history(workflow):
    [job] = versioned(load(workflow)["jobs"]).values()
    checkout = step_index(job, lambda step: uses(step, "actions/checkout"))
    assert not job["steps"][checkout]["with"]["fetch-depth"]
    assert step_index(job, lambda step: step.get("run") == IMAGE_VERSIONS) == checkout + 1
