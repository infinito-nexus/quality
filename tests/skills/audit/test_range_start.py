import json
import os
import pty
import shutil
import subprocess

import pytest

from tests.skills.audit.support import SEEDED
from tests.unit.stubs import install_stub


def test_the_range_starts_at_the_newest_release_tag(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    plan = json.loads(target.prepare().stdout)
    assert plan["range"] == f"{target.git('rev-parse', 'refs/tags/v1.0.0^{commit}').strip()}..HEAD"
    assert plan["files"] == ["app.py"]
    assert plan["profile"] == "quick"


def test_the_newest_release_is_the_highest_version_and_not_the_last_name(target):
    for name in ("v1.9.0", "v1.10.0"):
        target.commit({"app.py": f"print('{name}')\n"})
        target.release(name)
    target.commit({"lib.py": "x = 1\n"})
    plan = json.loads(target.prepare().stdout)
    assert plan["range"] == f"{target.git('rev-parse', 'refs/tags/v1.10.0^{commit}').strip()}..HEAD"
    assert plan["files"] == ["lib.py"]


def test_a_release_tag_whose_message_is_not_utf8_still_starts_the_range(target):
    target.commit({"app.py": "print(2)\n"})
    message = target.repo.parent / "message"
    message.write_bytes(b"v1.1.0 caf\xe9\n")
    target.git("tag", "-s", "-F", str(message), "v1.1.0")
    released = target.git("rev-parse", "refs/tags/v1.1.0^{commit}").strip()
    target.commit({"lib.py": "x = 1\n"})
    plan = json.loads(target.prepare().stdout)
    assert plan["range"] == f"{released}..HEAD"
    assert plan["files"] == ["lib.py"]


def test_a_shadow_ref_never_replaces_the_verified_tag_as_the_range_start(target):
    verified = target.git("rev-parse", "refs/tags/v1.0.0^{commit}").strip()
    target.commit({"app.py": "print(2)\n"})
    target.git("update-ref", "refs/v1.0.0", "HEAD")
    target.commit({"lib.py": f"x = 1\n{SEEDED}\n"})
    plan = json.loads(target.prepare().stdout)
    assert plan["range"] == f"{verified}..HEAD"
    assert plan["files"] == ["app.py", "lib.py"]


def test_a_signed_prerelease_tag_object_renamed_to_a_release_never_starts_the_range(target):
    verified = target.git("rev-parse", "refs/tags/v1.0.0^{commit}").strip()
    target.commit({"app.py": "print(2)\n"})
    target.release("v1.0.1-rc1")
    target.git("update-ref", "refs/tags/v1.0.1", target.git("rev-parse", "refs/tags/v1.0.1-rc1").strip())
    target.commit({"lib.py": "x = 1\n"})
    plan = json.loads(target.prepare().stdout)
    assert plan["range"] == f"{verified}..HEAD"
    assert plan["files"] == ["app.py", "lib.py"]


def test_without_a_release_tag_the_range_must_be_named(target):
    target.git("tag", "-d", "v1.0.0")
    result = target.prepare()
    assert result.returncode == 2
    assert "--range" in result.stderr


def test_a_program_the_repository_names_never_checks_the_signature_of_a_tag(target):
    mark = target.home / "ran"
    checker = install_stub(target.home / "checker", "ssh-keygen", "shell/tool.sh", {"touch": mark})
    target.commit({"app.py": "print(2)\n"})
    target.git("config", "gpg.ssh.program", str(checker))
    result = target.prepare()
    assert (result.returncode, mark.exists()) == (2, False), result.stderr
    assert "pass --range" in result.stderr
    assert target.prepare("--range", "HEAD~1..HEAD").returncode == 0
    subprocess.run(["git", "verify-tag", "v1.0.0"], cwd=target.repo, env=target.env, capture_output=True, check=False)
    assert mark.exists()


def test_a_program_the_caller_names_checks_the_signature_of_a_tag(target):
    target.git("config", "--global", "gpg.ssh.program", shutil.which("ssh-keygen"))
    target.commit({"app.py": "print(2)\n"})
    assert target.prepare().returncode == 0


@pytest.mark.parametrize("included", [False, True], ids=["set", "included"])
def test_a_signer_only_the_repository_trusts_never_starts_the_range(target, included):
    stranger = target.home / "stranger"
    trusted = target.git("config", "--global", "gpg.ssh.allowedSignersFile").strip()
    target.signing(stranger)
    target.commit({"app.py": "print(2)\n"})
    target.release("v1.0.1")
    target.git("config", "--global", "gpg.ssh.allowedSignersFile", trusted)
    target.commit({"lib.py": "x = 1\n"})
    assert json.loads(target.prepare().stdout)["files"] == ["app.py", "lib.py"]
    place = ("--file", str(target.home / "more")) if included else ("--local",)
    target.git("config", *place, "gpg.ssh.allowedSignersFile", str(stranger / "allowed_signers"))
    if included:
        target.git("config", "include.path", str(target.home / "more"))
    target.git("verify-tag", "v1.0.1")
    result = target.prepare()
    assert (result.returncode, result.stdout) == (2, "")
    assert "pass --range" in result.stderr


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("gpg.ssh.revocationFile", "/dev/null"),
        ("gpg.ssh.revocationFile", ":(optional)/missing"),
        ("gpg.minTrustLevel", "undefined"),
        ("GPG.ssh.ALLOWEDSIGNERSFILE", "/dev/null"),
    ],
)
def test_the_repository_never_says_whose_signature_counts(target, key, value):
    target.commit({"app.py": "print(2)\n"})
    target.git("config", key, value)
    result = target.prepare()
    assert (result.returncode, result.stdout) == (2, "")
    assert "global config" in result.stderr


@pytest.mark.parametrize(("key", "value"), [("gpg.ssh.allowedSignersFile", ".git/signers"), ("gpg.ssh.program", ".git/checker"), ("gpg.ssh.program", "~/checker")])
def test_a_relative_path_of_the_caller_never_leads_into_the_repository(target, key, value):
    target.commit({"app.py": "print(2)\n"})
    shutil.copyfile(target.home / "signing" / "allowed_signers", target.repo / ".git" / "signers")
    (target.repo / ".git" / "checker").symlink_to(shutil.which("ssh-keygen"))
    target.git("config", "--global", key, value)
    result = target.prepare()
    assert (result.returncode, result.stdout) == (2, "")
    assert "global config" in result.stderr


def test_the_plain_settings_of_the_caller_are_used(target):
    (target.home / "allowed").write_bytes((target.home / "signing" / "allowed_signers").read_bytes())
    for key, value in (("gpg.ssh.allowedSignersFile", "~/allowed"), ("gpg.ssh.program", "ssh-keygen"), ("gpg.minTrustLevel", "undefined")):
        target.git("config", "--global", key, value)
    target.commit({"app.py": "print(2)\n"})
    assert target.prepare().returncode == 0


def test_a_ref_that_moves_during_the_scan_never_makes_code_a_document(target):
    start = target.git("rev-parse", "HEAD").strip()
    target.commit({"app.py": "print(2)\n"})
    target.moves = [[str(target.repo), start]]
    plan = json.loads(target.prepare().stdout)
    assert target.git("rev-parse", "HEAD").strip() == start
    assert plan["files"] == ["app.py"]


@pytest.mark.parametrize("name", ["Dockerfile", "requirements.txt"])
def test_a_submodule_named_like_a_build_file_starts_no_program_of_the_repository(target, name):
    mark = target.home / "ran"
    target.commit({".gitattributes": "*.py diff=own\n"})
    (target.repo / name).mkdir()
    target.git("update-index", "--add", "--cacheinfo", f"160000,{target.git('rev-parse', 'HEAD~1').strip()},{name}")
    target.git("commit", "-q", "-m", "submodule")
    target.release("v1.1.0")
    target.commit({"README.md": "# app\n\nMore.\n"})
    target.git("config", "diff.own.textconv", f"touch '{mark}'; cat")
    result = target.prepare()
    assert (result.returncode, mark.exists()) == (0, False), result.stderr
    assert json.loads(result.stdout)["verdict"] == "skipped: docs-only"
    target.git("show", f"HEAD:{name}")
    assert mark.exists()


def test_the_git_calls_of_the_plan_start_no_program_of_the_repository(target):
    marks = {name: target.home / name for name in ("fsmonitor", "external", "textconv", "pager")}
    first = target.git("rev-parse", "HEAD").strip()
    target.commit({"app.py": "print(2)\n", ".gitattributes": "*.py diff=own\n"})
    (target.repo / "lib").mkdir()
    target.git("update-index", "--add", "--cacheinfo", f"160000,{first},lib")
    target.git("commit", "-q", "-m", "submodule")
    target.git("config", "core.fsmonitor", f"touch '{marks['fsmonitor']}'; false")
    target.git("config", "diff.external", f"touch '{marks['external']}'; true")
    target.git("config", "diff.own.textconv", f"touch '{marks['textconv']}'; cat")
    for name in ("diff", "cat-file"):
        target.git("config", f"pager.{name}", f"touch '{marks['pager']}'; cat")
    plan = json.loads(target.prepare().stdout)
    calls, held = plan["git"], f"{plan['pinned'][0]}:app.py"

    def called(call: list, *args: str, **env: str) -> str:
        main, terminal = pty.openpty()
        with os.fdopen(main, "rb") as shown, os.fdopen(terminal, "wb") as out:
            subprocess.run([*call, *args], cwd=target.repo, env={**target.env, **env}, stdout=out, stderr=subprocess.PIPE, check=True)
            return shown.read1().decode()

    assert "+print(2)" in called(calls["diff"], *plan["pinned"], **calls["env"])
    assert called(calls["blob"], held, **calls["env"]).splitlines() == ["print(1)"]
    assert [name for name, mark in marks.items() if mark.exists()] == []
    called(calls["diff"], *plan["pinned"])
    assert [name for name, mark in marks.items() if mark.exists()] == ["fsmonitor"]
    called(["git", "cat-file", "blob"], held)
    target.git("diff", *plan["pinned"])
    target.git("diff", "--no-ext-diff", *plan["pinned"])
    assert all(mark.exists() for mark in marks.values())


def test_the_git_calls_of_the_plan_never_lead_to_a_git_in_the_repository(target):
    planted = target.home / "planted"
    target.commit({"app.py": "print(2)\n"})
    (target.repo / ".git" / "info" / "exclude").write_text("/git\n/git.stub/\n", encoding="utf-8")
    install_stub(target.repo, "git", "shell/tool.sh", {"touch": planted})
    plan = json.loads(target.prepare().stdout)
    calls, agent = plan["git"], {**target.env, "PATH": f".:{target.env['PATH']}"}
    for call in ([*calls["diff"], *plan["pinned"]], [*calls["blob"], f"{plan['pinned'][0]}:app.py"]):
        subprocess.run(call, cwd=target.repo, env={**agent, **calls["env"]}, capture_output=True, check=True)
    assert not planted.exists()
    subprocess.run(["git", "version"], cwd=target.repo, env=agent, capture_output=True, check=True)
    assert planted.exists()


def test_an_out_directory_inside_the_tree_starts_no_program_of_the_repository(target):
    mark, planted = target.home / "ran", target.home / "planted"
    target.out = target.repo / "audit"
    (target.repo / ".git" / "info" / "exclude").write_text("/audit\n/git\n/git.stub/\n", encoding="utf-8")
    target.commit({"app.py": "print(2)\n"})
    target.git("config", "core.fsmonitor", f"touch '{mark}'; false")
    install_stub(target.repo, "git", "shell/tool.sh", {"touch": planted})
    before = target.env["PATH"]
    target.env["PATH"] = f":.:{before}"
    result = target.prepare()
    assert (result.returncode, mark.exists(), planted.exists()) == (0, False, False), result.stderr
    target.env["PATH"] = before
    target.git("ls-files", "--stage")
    assert mark.exists()


def test_a_prerelease_tag_never_starts_the_range(target):
    target.commit({"app.py": "print(2)\n"})
    target.release("v1.0.1-rc1")
    target.commit({"lib.py": "x = 1\n"})
    for name in ("v1.0.2-nightly", "v1.0.3.1"):
        target.release(name)
    plan = json.loads(target.prepare().stdout)
    assert plan["range"] == f"{target.git('rev-parse', 'refs/tags/v1.0.0^{commit}').strip()}..HEAD"
    assert plan["files"] == ["app.py", "lib.py"]


def test_a_tag_on_a_merged_side_commit_never_moves_the_start(target):
    target.commit({"app.py": "print(2)\n"})
    target.git("checkout", "-q", "-b", "side", "v1.0.0")
    target.commit({"lib.py": "x = 1\n"})
    target.release("v99.0.0")
    target.git("checkout", "-q", "main")
    target.git("merge", "-q", "--no-ff", "-m", "merge", "side")
    plan = json.loads(target.prepare().stdout)
    assert plan["range"] == f"{target.git('rev-parse', 'refs/tags/v1.0.0^{commit}').strip()}..HEAD"
    assert plan["files"] == ["app.py", "lib.py"]
