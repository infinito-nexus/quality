import os
import subprocess
import tarfile

import pytest

from tests.service.support import ROLE

SCRIPT = ROLE / "files" / "shell" / "pack_source.sh"
AUTHOR = ("-c", "user.name=test", "-c", "user.email=test@localhost", "-c", "commit.gpgsign=false")


def git(folder, *arguments):
    """
    Args:
        folder: The working directory of git.
        arguments: Its arguments.

    Returns:
        What it printed.
    """
    return subprocess.run(["git", *AUTHOR, *arguments], cwd=folder, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def checkout(tmp_path):
    """
    Args:
        tmp_path: Scratch directory.

    Returns:
        A checkout with one commit, whose settings run a command for each file and archive written from it.
    """
    folder, ran = tmp_path / "checkout", tmp_path / "ran"
    folder.mkdir()
    git(folder, "init", "--quiet")
    (folder / "app.py").write_text("print('committed')\n", encoding="utf-8")
    (folder / ".gitattributes").write_text("*.py filter=own\n", encoding="utf-8")
    git(folder, "add", ".")
    git(folder, "commit", "--quiet", "--message", "first")
    git(folder, "config", "filter.own.smudge", f"touch '{ran}'; cat")
    git(folder, "config", "tar.tar.gz.command", f"touch '{ran}'; gzip -cn")
    return folder


def test_a_commit_of_another_users_checkout_is_packed_and_none_of_its_commands_runs(checkout, tmp_path):
    version = git(checkout, "rev-parse", "HEAD")
    (checkout / "app.py").write_text("print('changed')\n", encoding="utf-8")
    archive = tmp_path / "source.tar.gz"
    foreign = {**os.environ, "GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"}
    packed = subprocess.run(["bash", str(SCRIPT), str(checkout), version, str(archive)], env=foreign, capture_output=True, text=True, check=False)
    assert packed.returncode == 0, packed.stderr
    with tarfile.open(archive) as source:
        assert source.extractfile("app.py").read() == b"print('committed')\n"
    assert not (tmp_path / "ran").exists()
