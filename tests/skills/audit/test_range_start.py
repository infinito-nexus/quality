import hashlib
import json
import os
import pty
import shutil
import struct
import subprocess
import zlib

import pytest

from tests.skills.audit.support import SEEDED, ledger, needs_node, recorded
from tests.unit.stubs import install_stub

COMMITTED = "value = 1\n"
SWAPPED = "value = 2\n"
OLD = (1700000000, 1700000000)


def swapped(target, name: str, other: str) -> None:
    """
    Args:
        target: The repository.
        name: The loose object that gets other bytes and keeps its id.
        other: The object whose bytes it gets.
    """
    held = target.git("rev-parse", name).strip()
    kind = target.git("cat-file", "-t", other).strip()
    data = subprocess.run(["git", "cat-file", kind, other], cwd=target.repo, env=target.env, capture_output=True, check=True).stdout
    path = target.repo / ".git" / "objects" / held[:2] / held[2:]
    path.unlink()
    path.write_bytes(zlib.compress(b"%s %d\0" % (kind.encode(), len(data)) + data))


def lone_delta(target, name: str, base: str) -> None:
    """
    Args:
        target: The repository.
        name: The tree, shorter than 128 bytes, that gets a second copy in a
            pack, as a delta.
        base: The tree the delta counts from, which that pack lacks, so git
            reads the copy nowhere but in pack-objects.
    """
    held, other = (target.git("rev-parse", one).strip() for one in (name, base))
    data = subprocess.run(["git", "cat-file", "tree", held], cwd=target.repo, env=target.env, capture_output=True, check=True).stdout
    delta = bytes([int(target.git("cat-file", "-s", other)), len(data), len(data)]) + data
    entry = bytes([0xF0 | len(delta) & 15, len(delta) >> 4]) + bytes.fromhex(other) + zlib.compress(delta)
    pack = b"PACK" + struct.pack(">II", 2, 1) + entry
    pack += hashlib.sha1(pack).digest()
    key = bytes.fromhex(held)
    index = b"\377tOc" + struct.pack(">257I", 2, *(key[0] <= first for first in range(256)))
    index += key + struct.pack(">II", zlib.crc32(entry), 12) + pack[-20:]
    place = target.repo / ".git" / "objects" / "pack" / f"pack-{pack[-20:].hex()}"
    place.with_suffix(".pack").write_bytes(pack)
    place.with_suffix(".idx").write_bytes(index + hashlib.sha1(index).digest())


def shown(target, plan: dict) -> str:
    """
    Returns:
        What the diff of the plan prints between its two ids.
    """
    call = [*plan["git"]["diff"], *plan["pinned"]]
    return subprocess.run(call, cwd=target.repo, env={**target.env, **plan["git"]["env"]}, capture_output=True, text=True, check=True).stdout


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
        with os.fdopen(main, "rb") as printed, os.fdopen(terminal, "wb") as out:
            subprocess.run([*call, *args], cwd=target.repo, env={**target.env, **env}, stdout=out, stderr=subprocess.PIPE, check=True)
            return printed.read1().decode()

    assert "+print(2)" in called(calls["diff"], *plan["pinned"], **calls["env"])
    assert called(calls["blob"], held, **calls["env"]).splitlines() == ["print(1)"]
    assert [name for name, mark in marks.items() if mark.exists()] == []
    called([arg for arg in calls["diff"] if not arg.startswith("--ignore-submodules")], *plan["pinned"])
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


@pytest.mark.parametrize(
    ("name", "other"),
    [("HEAD:pkg/app.py", "HEAD~1:pkg/app.py"), ("HEAD:pkg", "HEAD~1:pkg"), ("HEAD", "HEAD~1"), ("HEAD~1:pkg/app.py", "HEAD:pkg/app.py"), ("HEAD~1:", "HEAD~2:"), ("HEAD~1", "HEAD~2")],
    ids=["blob", "folder", "commit", "blob of the start", "tree of the start", "commit of the start"],
)
def test_an_object_with_other_bytes_than_its_id_stands_for_ends_the_audit(target, name, other):
    target.commit({"pkg/app.py": COMMITTED})
    target.commit({"pkg/app.py": SWAPPED, "README.md": "# app\n\nMore.\n"})
    start = f"{target.git('rev-parse', 'HEAD~1').strip()}..HEAD"
    assert target.prepare("--range", start).returncode == 0
    held = target.git("rev-parse", name).strip()
    swapped(target, name, other)
    result = target.prepare("--range", start)
    assert (result.returncode, result.stdout) == (2, "")
    assert held in result.stderr


def test_a_second_copy_of_an_object_never_shows_other_bytes(target):
    target.commit({"app.py": COMMITTED})
    target.commit({"app.py": SWAPPED, "lib.py": "x = 1\n"})
    held = target.git("rev-parse", "HEAD:app.py").strip()
    loose = target.repo / ".git" / "objects" / held[:2] / held[2:]
    genuine = loose.read_bytes()
    swapped(target, held, "HEAD~1:app.py")
    subprocess.run(["git", "pack-objects", "-q", ".git/objects/pack/pack"], cwd=target.repo, env=target.env, input=f"{held}\n".encode(), capture_output=True, check=True)
    loose.unlink()
    loose.write_bytes(genuine)
    result = target.prepare("--range", "HEAD~1..HEAD")
    if result.returncode == 0:
        assert f"+{SWAPPED}" in shown(target, json.loads(result.stdout))
    else:
        assert (result.returncode, held in result.stderr) == (2, True)


def test_a_copy_only_a_part_of_git_can_read_never_hides_a_file(target):
    target.commit({"scripts/c.sh": "true\n", "docs/a.md": "a\n"})
    target.commit({"scripts/collect.sh": "cat ../*.md\n"})
    target.commit({"README.md": "# app\n\nMore.\n"})
    ranged = ("--range", "HEAD~1..HEAD")
    listed, hidden = ("rev-list", "--objects", "--no-walk", "HEAD"), target.git("rev-parse", "HEAD:scripts/collect.sh").strip()
    assert "verdict" not in json.loads(target.prepare(*ranged).stdout)
    assert hidden in target.git(*listed)
    lone_delta(target, "HEAD:scripts", "HEAD:docs")
    swapped(target, "HEAD:scripts", "HEAD~2:scripts")
    assert hidden not in target.git(*listed)
    result = target.prepare(*ranged)
    assert (result.returncode, result.stdout) == (2, "")
    assert "audit a fresh clone" in result.stderr


def test_an_object_folder_the_caller_adds_never_shows_other_bytes(target):
    target.commit({"app.py": COMMITTED})
    target.commit({"app.py": SWAPPED})
    target.env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = str(target.repo / ".git" / "objects")
    assert target.prepare("--range", "HEAD~1..HEAD").returncode == 0
    swapped(target, "HEAD:app.py", "HEAD~1:app.py")
    assert "holds other bytes" in target.prepare("--range", "HEAD~1..HEAD").stderr


def test_a_refused_audit_leaves_no_object_store(target):
    result = target.prepare("--range", "HEAD..HEAD")
    assert "changes no file" in result.stderr
    assert list(target.out.glob("objects-*")) == []


def test_the_calls_of_the_plan_read_what_the_audit_read(target):
    target.commit({"app.py": COMMITTED})
    target.commit({"app.py": SWAPPED})
    plan = json.loads(target.prepare("--range", "HEAD~1..HEAD").stdout)
    swapped(target, "HEAD:app.py", "HEAD~1:app.py")
    assert target.git("show", "HEAD:app.py") == COMMITTED
    assert f"+{SWAPPED}" in shown(target, plan)


@needs_node
def test_the_object_store_ends_with_its_audit(target):
    target.commit({"app.py": COMMITTED})
    plan = json.loads(target.prepare().stdout)
    kept = target.out / f"objects-{plan['tree']}"
    assert kept.is_dir()
    recorded(target.out / f"run-{plan['tree']}", plan["profile"], [], ledger(["app.py"]))
    assert target.attest("8").returncode == 0
    assert not kept.exists()


def test_an_object_with_other_bytes_leaves_no_accept_command_of_an_earlier_run(target):
    target.commit({"app.py": COMMITTED})
    commands = target.out / f"accept-{json.loads(target.prepare().stdout)['tree']}.txt"
    commands.write_text("security.py accept\n", encoding="utf-8")
    swapped(target, "HEAD:app.py", "HEAD:README.md")
    assert "holds other bytes" in target.prepare().stderr
    assert commands.read_text(encoding="utf-8") == ""


def test_a_commit_graph_never_gives_a_commit_another_tree(target):
    target.commit({"app.py": COMMITTED})
    before, after = (target.git("rev-parse", f"{name}^{{tree}}").strip() for name in ("HEAD~1", "HEAD"))
    target.git("commit-graph", "write", "--reachable")
    graph = target.repo / ".git" / "objects" / "info" / "commit-graph"
    data = graph.read_bytes().replace(bytes.fromhex(after), bytes.fromhex(before))
    graph.unlink()
    graph.write_bytes(data)
    plan = json.loads(target.prepare().stdout)
    assert (plan["tree"], plan["files"]) == (after, ["app.py"])
    assert f"+{COMMITTED}" in shown(target, plan)
    assert target.git("diff", *plan["pinned"]) == ""


def test_a_range_from_the_empty_tree_is_checked_too(target):
    empty = target.git("mktree", "--missing", "-z").strip()
    assert target.prepare("--range", f"{empty}..HEAD").returncode == 0
    swapped(target, "HEAD:app.py", "HEAD:README.md")
    assert "holds other bytes" in target.prepare("--range", f"{empty}..HEAD").stderr


@needs_node
def test_the_tree_an_audit_carries_from_is_checked_too(target):
    target.commit({"app.py": COMMITTED, "lib.py": "print(2)\n"})
    plan = json.loads(target.prepare().stdout)
    recorded(target.out / f"run-{plan['tree']}", plan["profile"], [], ledger(["app.py", "lib.py"]))
    assert target.attest("8").returncode == 0
    target.commit({"app.py": SWAPPED})
    target.commit({"lib.py": "print(3)\n"})
    ranged = ("--range", "HEAD~1..HEAD", "--carry", plan["tree"])
    assert target.prepare(*ranged).returncode == 0
    swapped(target, plan["tree"], "HEAD^{tree}")
    result = target.prepare(*ranged)
    assert (result.returncode, result.stdout) == (2, "")
    assert f"{plan['tree']} holds other bytes" in result.stderr


@pytest.mark.parametrize("other", ["../clean", "../.."], ids=["below", "above"])
def test_another_work_tree_than_the_folder_asked_for_is_never_audited(target, other):
    target.commit({"app.py": COMMITTED, "clean/app.py": COMMITTED})
    target.git("config", "core.worktree", "..")
    assert target.prepare().returncode == 0
    target.git("config", "core.worktree", other)
    result = target.prepare()
    assert (result.returncode, result.stdout) == (2, "")
    assert "unset core.worktree" in result.stderr


def test_the_diff_of_the_plan_shows_the_commit_and_never_the_work_tree(target):
    first = target.git("rev-parse", "HEAD").strip()
    path = target.repo / "app.py"
    path.write_text(COMMITTED, encoding="utf-8")
    os.utime(path, OLD)
    (target.repo / "lib").mkdir()
    target.git("update-index", "--add", "--cacheinfo", f"160000,{first},lib")
    target.git("add", "app.py")
    target.git("commit", "-q", "-m", "submodule")
    for key, value in (("core.trustctime", "false"), ("core.checkStat", "minimal"), ("diff.ignoreSubmodules", "all")):
        target.git("config", key, value)
    path.write_text(SWAPPED, encoding="utf-8")
    os.utime(path, OLD)
    plan = json.loads(target.prepare().stdout)
    printed = shown(target, plan)
    assert (f"+{COMMITTED}" in printed, f"+{SWAPPED}" in printed, f"+Subproject commit {first}" in printed) == (True, False, True)
    assert f"+{SWAPPED}" in target.git("diff", *plan["pinned"])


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
