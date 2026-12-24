import json

from tests.skills.audit.support import SEEDED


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
