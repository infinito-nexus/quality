import os
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from quality import QualityError, db, dbhome, modes
from quality.environment import tool_environment
from quality.legal import index
from quality.process import Completed, ToolTimeout
from quality.ruledata import load
from tests.unit.deep.support import DATA, NOW, RULES, bundle_at
from tests.unit.stubs import install_stub


def test_missing_bundle_names_the_update_command(tmp_path):
    with pytest.raises(QualityError, match="quality db update"):
        db.open_bundle(tmp_path / "absent", 7, NOW)


def test_bundle_age_limit(tmp_path):
    limit = timedelta(days=7)
    fresh = db.open_bundle(bundle_at(tmp_path / "fresh", NOW - limit), 7, NOW)
    assert fresh.date == NOW - limit
    with pytest.raises(QualityError, match="older than 7 days.*quality db update"):
        db.open_bundle(bundle_at(tmp_path / "old", NOW - limit - timedelta(seconds=1)), 7, NOW)


def test_aging_bundle_warns_with_expiry_and_still_opens(tmp_path, capsys):
    date = NOW - timedelta(days=6)
    bundle = db.open_bundle(bundle_at(tmp_path / "aging", date), 7, NOW)
    db.warn_if_aging(bundle, 5, 7, NOW)
    err = capsys.readouterr().err
    assert "warning" in err
    assert "expires on 2026-11-12T12:00:00Z" in err
    assert "quality db update" in err
    assert bundle.date == date


def test_young_bundle_does_not_warn(tmp_path, capsys):
    bundle = db.open_bundle(bundle_at(tmp_path / "young", NOW - timedelta(days=4)), 7, NOW)
    db.warn_if_aging(bundle, 5, 7, NOW)
    assert capsys.readouterr().err == ""


def test_note_names_date_and_digest(tmp_path):
    bundle = db.open_bundle(bundle_at(tmp_path / "b", NOW), 7, NOW)
    assert bundle.note() == f"vulnerability database: 2026-11-11T12:00:00Z {bundle.digest}"
    assert bundle.digest.startswith("sha256:")


@pytest.mark.parametrize(
    "manifest",
    ["not json", '{"format": 99, "date": "2026-11-11T12:00:00Z", "digest": "d"}', '{"format": 1}'],
)
def test_unreadable_manifest_fails_closed(tmp_path, manifest):
    (tmp_path / db.MANIFEST).write_text(manifest, encoding="utf-8")
    with pytest.raises(QualityError, match="quality db update"):
        db.open_bundle(tmp_path, 7, NOW)


def test_future_dated_bundle_refused(tmp_path):
    root = bundle_at(tmp_path / "b", NOW + timedelta(seconds=1))
    with pytest.raises(QualityError, match="in the future.*quality db update"):
        db.open_bundle(root, 7, NOW)


def test_content_must_match_the_manifest_digest(tmp_path):
    root = bundle_at(tmp_path / "b", NOW)
    (root / db.TRIVY_DIR / "db" / "trivy.db").write_bytes(b"other")
    with pytest.raises(QualityError, match="does not match its digest.*quality db update"):
        db.open_bundle(root, 7, NOW)
    empty = tmp_path / "manifest-only"
    empty.mkdir()
    db.write_manifest(empty, NOW, db.tree_digest(root))
    with pytest.raises(QualityError, match="does not match its digest.*quality db update"):
        db.open_bundle(empty, 7, NOW)


@pytest.mark.parametrize("linked", ["PyPI", "all.zip"])
def test_a_link_anywhere_in_the_bundle_is_refused(tmp_path, linked):
    root = bundle_at(tmp_path / "b", NOW)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "all.zip").write_bytes(b"zip")
    (root / db.OSV_DIR / "PyPI").mkdir()
    link = root / db.OSV_DIR / "PyPI" / "all.zip"
    if linked == "PyPI":
        (root / db.OSV_DIR / "PyPI").rmdir()
        link = root / db.OSV_DIR / "PyPI"
    link.symlink_to(elsewhere if linked == "PyPI" else elsewhere / "all.zip")
    with pytest.raises(QualityError, match="holds osv/PyPI.*no regular file.*quality db update"):
        db.open_bundle(root, 7, NOW)


def test_a_linked_bundle_directory_is_refused(tmp_path):
    root = bundle_at(tmp_path / "b", NOW)
    link = tmp_path / "link"
    link.symlink_to(root)
    with pytest.raises(QualityError, match="is a link.*point --db at the directory itself"):
        db.open_bundle(link, 7, NOW)
    assert db.open_bundle(root, 7, NOW).digest.startswith("sha256:")


def test_a_link_above_the_bundle_is_resolved_once_at_open(tmp_path):
    verified = bundle_at(tmp_path / "verified" / "db", NOW).resolve()
    forged = tmp_path / "forged" / "db"
    forged.mkdir(parents=True)
    parent = tmp_path / "parent-link"
    parent.symlink_to(verified.parent)
    bundle = db.open_bundle(parent / "db", 7, NOW)
    parent.unlink()
    parent.symlink_to(forged.parent)
    assert bundle.trivy_cache() == verified / db.TRIVY_DIR
    scan = tool_environment("/bin", tmp_path, bundle)
    assert scan["OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY"] == str(verified / db.OSV_DIR)


def fake_fetch(work: Path, *_args) -> None:
    (work / db.TRIVY_DIR / "db").mkdir(parents=True, exist_ok=True)
    (work / db.TRIVY_DIR / "db" / "trivy.db").write_bytes(b"trivy")
    (work / db.OSV_DIR).mkdir(exist_ok=True)


@pytest.mark.needs("a user bound by file modes")
def test_update_stages_beside_the_bundle_inside_a_read_only_tree(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "fetch_trivy", fake_fetch)
    monkeypatch.setattr(db, "fetch_osv", fake_fetch)
    mount = tmp_path / "ro" / "db"
    mount.mkdir(parents=True)
    (tmp_path / "ro").chmod(0o555)
    try:
        with pytest.raises(QualityError, match="cannot stage the update next to .*point --db at a directory inside"):
            db.update(mount, load(RULES), os.environ["PATH"], {})
        db.update(mount / "bundle", load(RULES), os.environ["PATH"], {})
        db.update(mount / "bundle", load(RULES), os.environ["PATH"], {})
    finally:
        (tmp_path / "ro").chmod(0o755)
    assert [path.name for path in mount.iterdir()] == ["bundle"]
    assert db.open_bundle(mount / "bundle", 7, datetime.now(timezone.utc)).handle is not None


def test_update_retires_a_read_only_bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "fetch_trivy", fake_fetch)
    monkeypatch.setattr(db, "fetch_osv", fake_fetch)
    root = bundle_at(tmp_path / "db", NOW)
    for directory in [*(path for path in root.rglob("*") if path.is_dir()), root]:
        directory.chmod(0o555)
    db.update(root, load(RULES), os.environ["PATH"], {})
    assert [path.name for path in tmp_path.iterdir()] == ["db"]
    assert db.open_bundle(root, 7, datetime.now(timezone.utc)).handle is not None


def test_update_removes_what_a_killed_update_left_and_nothing_of_a_running_one(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "fetch_trivy", fake_fetch)
    monkeypatch.setattr(db, "fetch_osv", fake_fetch)
    root = tmp_path / "db"
    with db.staging(root) as running:
        killed = db.staging(root)
        killed.lock.close()
        db.update(root, load(RULES), os.environ["PATH"], {})
        assert {path.name for path in tmp_path.iterdir()} == {"db", running.parent.name}


def test_update_keeps_what_was_put_at_its_place_meanwhile(tmp_path, monkeypatch):
    root = tmp_path / "db"

    def filling_fetch(work: Path, *_args) -> None:
        fake_fetch(work)
        root.mkdir()
        (root / "notes.txt").write_text("keep", encoding="utf-8")

    monkeypatch.setattr(db, "fetch_trivy", filling_fetch)
    monkeypatch.setattr(db, "fetch_osv", fake_fetch)
    with pytest.raises(QualityError, match="holds no vulnerability database"):
        db.update(root, load(RULES), os.environ["PATH"], {})
    assert [path.name for path in tmp_path.rglob("*")] == ["db", "notes.txt"]


def test_update_never_opens_a_tree_swapped_in_for_the_bundle(tmp_path, monkeypatch):
    root = bundle_at(tmp_path / "db", NOW)
    victim = tmp_path / "victim"
    (victim / "inner").mkdir(parents=True)
    (victim / "inner").chmod(0o555)

    def swapping_fetch(work: Path, *_args) -> None:
        fake_fetch(work)
        root.rename(tmp_path / "moved")
        root.symlink_to(victim)

    monkeypatch.setattr(db, "fetch_trivy", swapping_fetch)
    monkeypatch.setattr(db, "fetch_osv", fake_fetch)
    try:
        with pytest.raises(QualityError, match="is not a directory, refusing to replace it"):
            db.update(root, load(RULES), os.environ["PATH"], {})
        assert stat.S_IMODE((victim / "inner").stat().st_mode) == 0o555
    finally:
        (victim / "inner").chmod(0o755)


def test_update_leaves_the_bundle_readable_to_the_image_user(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "fetch_trivy", fake_fetch)
    monkeypatch.setattr(db, "fetch_osv", fake_fetch)
    root = tmp_path / "db"
    db.update(root, load(RULES), os.environ["PATH"], {})
    assert root.stat().st_mode & (stat.S_IROTH | stat.S_IXOTH) == stat.S_IROTH | stat.S_IXOTH


def test_digest_covers_content_not_manifest(tmp_path):
    root = bundle_at(tmp_path / "b", NOW)
    before = db.tree_digest(root)
    db.write_manifest(root, NOW - timedelta(days=1), "other")
    assert db.tree_digest(root) == before
    (root / db.OSV_DIR / "PyPI").mkdir()
    (root / db.OSV_DIR / "PyPI" / "all.zip").write_bytes(b"zip")
    assert db.tree_digest(root) != before


def test_update_refuses_a_foreign_directory(tmp_path):
    foreign = tmp_path / "home"
    foreign.mkdir()
    (foreign / "notes.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(QualityError, match="holds no vulnerability database"):
        db.update(foreign, load(RULES), os.environ["PATH"], {})
    assert (foreign / "notes.txt").read_text(encoding="utf-8") == "keep"


def test_failed_fetch_keeps_the_old_bundle(tmp_path):
    root = bundle_at(tmp_path / "db", NOW)
    before = db.tree_digest(root)
    shims = tmp_path / "shims"
    install_stub(shims, "trivy", "shell/tool.sh", {"exit": 1})
    with pytest.raises(QualityError, match="trivy could not fetch"):
        db.update(root, load(RULES), str(shims), {})
    assert db.tree_digest(root) == before
    assert sorted(path.name for path in tmp_path.iterdir()) == ["db", "shims"]


def test_fetch_trivy_loads_the_vulnerability_and_the_java_database(tmp_path):
    shims, work = tmp_path / "shims", tmp_path / "work"
    work.mkdir()
    log = tmp_path / "calls.log"
    install_stub(shims, "trivy", "shell/tool.sh", {"log": log, "log_format": "args"})
    data = load(RULES)
    db.fetch_trivy(work, data, str(shims), {})
    calls = [line.split() for line in log.read_text(encoding="utf-8").splitlines()]
    settings = data.tool("trivy")
    assert [call[1] for call in calls] == ["--download-db-only", "--download-java-db-only"]
    assert calls[0][calls[0].index("--db-repository") + 1] == settings["db_repositories"][0]
    assert calls[1][calls[1].index("--java-db-repository") + 1] == settings["java_db_repositories"][0]
    assert not (work / "home").exists()


def asked_places(monkeypatch, tmp_path, answers: dict) -> list:
    """
    Args:
        answers: Host to the exit code trivy ends with when it asks there,
            None for a host that never answers.

    Returns:
        The (host, seconds it has) of each question of fetch_trivy(), filled
        while it runs.
    """
    install_stub(tmp_path / "shims", "trivy", "shell/tool.sh", {})
    (tmp_path / "work").mkdir()
    asked = []

    def answered(argv: list, _cwd: str, _env: dict, timeout: int) -> Completed:
        host = argv[next(at for at, word in enumerate(argv) if word.endswith("db-repository")) + 1].partition("/")[0]
        asked.append((host, timeout))
        if answers[host] is None:
            raise ToolTimeout(f"{host} never answered")
        return Completed(answers[host], b"", f"{host} said no\x1b]0;owned\x07".encode())

    monkeypatch.setattr(db, "run", answered)
    return asked


@pytest.mark.parametrize(("answer", "said"), [(1, "mirror.gcr.io said no"), (None, "mirror.gcr.io never answered")])
def test_a_place_that_fails_costs_its_short_time_once_and_the_next_one_serves(tmp_path, monkeypatch, capsys, answer, said):
    asked = asked_places(monkeypatch, tmp_path, {"mirror.gcr.io": answer, "ghcr.io": 0})
    data = load(RULES)
    whole, short = (data.tool("trivy")[key] for key in ("update_timeout", "place_timeout"))
    db.fetch_trivy(tmp_path / "work", data, str(tmp_path / "shims"), {})
    assert asked == [("mirror.gcr.io", short), ("ghcr.io", whole), ("ghcr.io", whole)]
    shown = capsys.readouterr().err
    assert shown.count("asking the next place") == 1
    assert said in shown
    assert "\x1b" not in shown and "\x07" not in shown


def test_a_place_that_never_answers_leaves_the_hosted_update_most_of_its_time():
    meta = yaml.safe_load((RULES.parent / "ansible/roles/web-app-cst-quality-check/meta/services.yml").read_text(encoding="utf-8"))
    hosted = meta["quality-check"]["limits"]["timeouts"]["database"]
    assert load(RULES).tool("trivy")["place_timeout"] < hosted / 2


def test_a_mirror_that_serves_the_databases_is_the_only_place_asked(tmp_path, monkeypatch, capsys):
    asked = asked_places(monkeypatch, tmp_path, {"mirror.gcr.io": 0})
    db.fetch_trivy(tmp_path / "work", load(RULES), str(tmp_path / "shims"), {})
    assert [host for host, _timeout in asked] == ["mirror.gcr.io"] * 2
    assert capsys.readouterr().err == ""


def test_a_database_no_place_serves_names_what_each_one_said(tmp_path, monkeypatch):
    asked = asked_places(monkeypatch, tmp_path, {"mirror.gcr.io": 1, "ghcr.io": 1})
    with pytest.raises(QualityError) as raised:
        db.fetch_trivy(tmp_path / "work", load(RULES), str(tmp_path / "shims"), {})
    assert [host for host, _timeout in asked] == ["mirror.gcr.io", "ghcr.io"]
    assert "mirror.gcr.io said no" in str(raised.value)
    assert "ghcr.io said no" in str(raised.value)


def test_failed_fetch_names_the_tail_of_trivy_stderr_without_credentials(tmp_path, monkeypatch):
    shims, work = tmp_path / "shims", tmp_path / "work"
    work.mkdir()
    install_stub(shims, "trivy", "shell/tool.sh", {})
    noise = [f"INFO\tline {number:02d}" for number in range(30)]
    fatal = [
        "FATAL\tFatal error\trun error: failed to download artifact from ghcr.io/aquasecurity/trivy-java-db:1:",
        "\t* GET https://ghcr.io/token?scope=repository&service=ghcr.io: DENIED: requested access is denied",
        "\tAuthorization: Bearer ghp_faketoken123, proxy auth Basic dXNlcjpwYXNz",
        "\tvia https://robot:hunter2@proxy.example:3128/?access_token=tok456&password=pw789",
    ]
    stderr = "\n".join([*noise, *fatal]).encode()
    monkeypatch.setattr(db, "run", lambda *_args: Completed(1, b"", stderr))
    data = load(RULES)
    with pytest.raises(QualityError) as raised:
        db.fetch_trivy(work, data, str(shims), {})
    message = str(raised.value)
    assert message.startswith(f"trivy could not fetch {data.tool('trivy')['db_repositories'][0]} (exit 1): ")
    assert "DENIED: requested access is denied" in message
    assert "INFO line 14" in message
    assert "INFO line 13" not in message
    for secret in ("ghp_faketoken123", "dXNlcjpwYXNz", "robot", "hunter2", "tok456", "pw789"):
        assert secret not in message


def test_default_cache_is_created_private(tmp_path):
    cache = tmp_path / "cache" / "quality"
    db.guard_cache(cache)
    assert cache.stat().st_mode & 0o777 == db.CACHE_MODE


def test_default_cache_refuses_a_link(tmp_path):
    target = tmp_path / "elsewhere"
    target.mkdir()
    cache = tmp_path / "quality"
    cache.symlink_to(target)
    with pytest.raises(QualityError, match="link, belongs to another user or is writable by others"):
        db.guard_cache(cache)
    assert list(target.iterdir()) == []


@pytest.mark.parametrize("mode", [0o720, 0o702], ids=["group", "others"])
def test_default_cache_refuses_a_directory_others_may_write(tmp_path, mode):
    tmp_path.chmod(0o755)
    db.guard_cache(tmp_path)
    tmp_path.chmod(mode)
    with pytest.raises(QualityError, match="writable by others"):
        db.guard_cache(tmp_path)


def test_default_cache_refuses_the_directory_of_another_user(tmp_path, monkeypatch):
    db.guard_cache(tmp_path)
    stranger = os.getuid() + 1
    monkeypatch.setattr(os, "getuid", lambda: stranger)
    with pytest.raises(QualityError, match="belongs to another user"):
        db.guard_cache(tmp_path)


def test_update_without_db_guards_the_default_cache(tmp_path, monkeypatch):
    target = tmp_path / "elsewhere"
    target.mkdir()
    (tmp_path / "quality").symlink_to(target)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(db, "update", lambda *_args: pytest.fail("fetched into a linked cache"))
    with pytest.raises(QualityError, match="is a link"):
        modes.update_database(None, None)


def test_network_env_passes_only_proxy_and_certificates(tmp_path):
    environ = {"HTTPS_PROXY": "http://proxy", "SSL_CERT_FILE": "/ca", "GITHUB_TOKEN": "t"}
    env = db.network_env("/bin", tmp_path, environ)
    assert env["HTTPS_PROXY"] == "http://proxy"
    assert env["SSL_CERT_FILE"] == "/ca"
    assert "GITHUB_TOKEN" not in env


def test_network_env_keeps_temporary_files_in_the_staging_home(tmp_path):
    assert db.network_env("/bin", tmp_path, {"TMPDIR": str(tmp_path / "inherited")})["TMPDIR"] == str(tmp_path)


def test_scan_environment_has_no_network_and_no_semgrep_metrics(tmp_path):
    bundle = db.Bundle(tmp_path, NOW, "sha256:x", None)
    env = tool_environment("/bin", tmp_path / "home", bundle)
    assert not set(env) & set(db.NETWORK_VARIABLES)
    assert env["SEMGREP_ENABLE_VERSION_CHECK"] == "0"
    assert env["SEMGREP_SEND_METRICS"] == "off"
    assert env["EIO_BACKEND"] == "posix"
    assert env["HOME"] == env["SCANCODE_TEMP"] == str(tmp_path / "home")
    assert env["OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY"] == str(tmp_path / db.OSV_DIR)
    assert "OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY" not in tool_environment("/bin", tmp_path, None)


PACKAGES = {"PyPI": {"alpha": {"1.0": "MIT", "*": "MIT"}}}


def licensed_bundle(root: Path, packages: dict) -> Path:
    (root / db.TRIVY_DIR).mkdir(parents=True)
    licenses = index.write_index(root, packages)
    db.write_manifest(root, NOW, db.tree_digest(root), licenses)
    return root


def test_license_index_round_trips_and_is_covered_by_the_bundle_digest(tmp_path):
    root = licensed_bundle(tmp_path / "bundle", PACKAGES)
    assert index.read_index(root) == PACKAGES
    before = db.tree_digest(root)
    (root / db.LICENSE_DIR / db.LICENSE_INDEX).write_text('{"format": 1, "packages": {}}\n', encoding="utf-8")
    assert db.tree_digest(root) != before
    with pytest.raises(QualityError, match="licence index .* does not match its digest"):
        index.read_index(root)


def test_license_index_is_absent_without_a_bundle_or_an_index(tmp_path):
    assert index.read_index(tmp_path / "absent") is None
    assert index.read_index(bundle_at(tmp_path / "old", NOW)) is None


def legacy_environment(root: Path) -> dict:
    return {"XDG_CACHE_HOME": str(root / "cache"), "XDG_STATE_HOME": str(root / "state"), "HOME": str(root)}


def test_license_index_source_reads_a_legacy_bundle_before_and_after_its_copy(tmp_path, monkeypatch):
    licensed_bundle(tmp_path / "cache" / "quality" / "db", PACKAGES)
    environ = legacy_environment(tmp_path)
    with monkeypatch.context() as patched:
        patched.setattr(db, "tree_digest", lambda root: pytest.fail(f"hashed every database at {root}"))
        assert index.source(None, environ, str(tmp_path / "checked"))() == PACKAGES
    assert not (tmp_path / "state").exists()
    copied = dbhome.bundle_root(None, environ)
    assert index.read_index(copied) == PACKAGES
    index.write_index(tmp_path / "cache" / "quality" / "db", {})
    assert index.source(None, environ, str(tmp_path / "checked"))() == PACKAGES


@pytest.mark.parametrize("home", ["cache", "state"])
def test_a_changed_license_index_is_refused_at_the_legacy_and_the_default_place(tmp_path, home):
    index.write_index(licensed_bundle(tmp_path / home / "quality" / "db", PACKAGES), {})
    with pytest.raises(QualityError, match="licence index .* does not match its digest"):
        index.source(None, legacy_environment(tmp_path), str(tmp_path / "checked"))()


def test_license_index_refuses_a_link_and_a_linked_index(tmp_path):
    root = licensed_bundle(tmp_path / "bundle", PACKAGES)
    (tmp_path / "link").symlink_to(root)
    with pytest.raises(QualityError, match="is a link"):
        index.read_index(tmp_path / "link")
    target = root / db.LICENSE_DIR / db.LICENSE_INDEX
    target.rename(tmp_path / "moved.json")
    target.symlink_to(tmp_path / "moved.json")
    with pytest.raises(QualityError, match="unreadable"):
        index.read_index(root)


def database_options(root: Path, update_missing: bool) -> modes.Options:
    return modes.Options("all", None, None, str(root), False, str(root.parent), None, None, update_missing, False)


def test_check_updates_a_missing_bundle_exactly_once(tmp_path, monkeypatch):
    root = tmp_path / "db"
    calls = []

    def fake_update(option, rules):
        calls.append((option, rules))
        bundle_at(root, datetime.now(timezone.utc).replace(microsecond=0))

    monkeypatch.setattr(modes, "update_database", fake_update)
    bundle = modes.open_database(database_options(root, True), DATA, modes.ALL_TIERS, str(tmp_path / "checked"))
    assert bundle.root == root.resolve()
    assert calls == [(str(root), None)]


def test_check_never_updates_with_a_trivy_of_the_checked_repository(tmp_path, monkeypatch):
    checked = tmp_path / "checked"
    install_stub(checked / "bin", "trivy", "shell/tool.sh", {"touch": tmp_path / "ran"})
    monkeypatch.setenv("PATH", f"{checked / 'bin'}{os.pathsep}{os.environ['PATH']}")
    with pytest.raises(QualityError, match="tool trivy resolves inside the target repository"):
        modes.open_database(database_options(tmp_path / "db", True), DATA, modes.ALL_TIERS, str(checked))
    assert not (tmp_path / "ran").exists()


def test_check_without_update_refuses_a_missing_bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(modes, "update_database", lambda *_args: pytest.fail("updated although refused"))
    with pytest.raises(QualityError, match="no vulnerability database .*quality db update"):
        modes.open_database(database_options(tmp_path / "db", False), DATA, modes.ALL_TIERS, str(tmp_path / "checked"))
