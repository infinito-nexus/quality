import shutil
import subprocess
import sys

import pytest

from tests.integration.support import ROOT, Target, git_env

pytestmark = pytest.mark.needs("make")
PAGE = "service/web/page.html"
QUOTED = "v2.0.0';>ran;'"
STUBS = ("service/rendered/pages.py", "service/rendered/check.py", "service/dev/config.json", "service/web/requirements.txt", "tests/service/requirements.txt", "tests/service/pytest.txt")


@pytest.fixture
def releases(tmp_path):
    """
    Args:
        tmp_path: Scratch directory of the test.

    Returns:
        A repository with this Makefile whose last release is v1.0.0 and whose
        nearest tags are QUOTED and v1, each on a commit with another page; the steps
        that draw and compare pages do nothing.
    """
    target = Target.create(tmp_path / "repo")
    shutil.copy(ROOT / "Makefile", target.path / "Makefile")
    target.write("service/web.env", (ROOT / "service" / "web.env").read_text(encoding="utf-8"))
    target.write("ansible/roles/web-app-cst-quality-check/files/a", "")
    for stub in STUBS:
        target.write(stub, "")
    target.write(".gitignore", ".venv/\nbuild/\n")
    for page, tag in (("one", "v1.0.0"), ("two", QUOTED), ("three", None)):
        target.write(PAGE, page)
        target.commit()
        if tag is not None:
            target.git("tag", tag)
    target.git("tag", "v1")
    commands = target.path / ".venv" / "service" / "bin"
    commands.mkdir(parents=True)
    (commands / "python").symlink_to(sys.executable)
    (commands / "pytest").touch()
    return target


def rendered(target, *variables: str) -> subprocess.CompletedProcess:
    argv = ["make", "rendered", "RENDERED_SHELL=env", *variables]
    return subprocess.run(argv, cwd=target.path, env=git_env(), capture_output=True, text=True, check=False)


@pytest.mark.parametrize(
    ("variables", "base", "page"),
    [((), "v1.0.0", "one"), ((f"RENDERED_BASE={QUOTED}",), QUOTED, "two"), (("RENDERED_BASE=HEAD",), "HEAD", "three")],
    ids=["last-release", "quoted-name", "commit"],
)
def test_the_base_of_the_rendered_check_is_a_name_and_no_command(releases, variables, base, page):
    result = rendered(releases, *variables)
    assert not (releases.path / "ran").exists()
    assert result.returncode == 0, result.stderr
    assert (releases.path / "build" / "rendered" / "base" / PAGE).read_text(encoding="utf-8") == page
    commit = releases.git("rev-parse", f"{base}^{{commit}}").stdout.strip()
    assert f"rendered: before is {base}, commit {commit}" in result.stdout.splitlines()


@pytest.mark.parametrize("object_name", [None, "renamed"], ids=["no-tag", "tag-object-of-another-name"])
def test_a_history_without_a_release_names_the_missing_base(releases, object_name):
    if object_name is not None:
        releases.git("tag", "-a", object_name, "v1.0.0^{commit}", "-m", "release")
        releases.git("update-ref", "refs/tags/v1.0.1", f"refs/tags/{object_name}")
    releases.git("tag", "-d", "v1.0.0")
    result = rendered(releases)
    assert result.returncode == 2
    assert "RENDERED_BASE is required" in result.stderr
    assert not (releases.path / "ran").exists()
