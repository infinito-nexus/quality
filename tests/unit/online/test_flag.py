import json
import os
import shutil
import socket

import pytest

from quality.cli import main
from quality.modes import check
from quality.repo import Repo
from quality.ruledata import load, locate
from tests.integration.support import Target
from tests.unit.online.support import NO_ENTRY, network_to, refusing_head

LINK = "clean.unreachable-url"
MISSING = "version.image-missing"
PIN_CLASS = "version.image-pin-class"
ONLINE_RULES = (LINK, MISSING, PIN_CLASS)
HOST = "site.dev"
REGISTRY = "registry.dev"
DIGEST = "sha256:" + "a" * 64
UNUSED = "clean.unused-nocheck"
FOUND = (200, {"Content-Type": "application/vnd.oci.image.index.v1+json"}, b"")
SERVED = {
    f"{HOST}/there": FOUND,
    f"{REGISTRY}/v2/app/manifests/1.2.3": FOUND,
    f"{REGISTRY}/v2/app/manifests/{DIGEST}": FOUND,
    f"{REGISTRY}/v2/app/tags/list?n=1000": refusing_head(405, (200, {}, b'{"tags": ["1.2.3"]}')),
    f"{REGISTRY}/v2/tool/manifests/{DIGEST}": FOUND,
    f"{REGISTRY}/v2/tool/tags/list?n=1000": refusing_head(405, (200, {}, b'{"tags": ["main"]}')),
}
PAGE = f"https://{HOST}/there\nhttps://{HOST}/gone\nhttps://{HOST}/there https://{HOST}/also-gone https://{HOST}/gone\n"
IMAGES = f"FROM {REGISTRY}/app:1.2.3 AS a\nFROM {REGISTRY}/app:9.9.9 AS b\nFROM {REGISTRY}/app@{DIGEST} AS c\nFROM {REGISTRY}/tool@{DIGEST} AS d\n"
HITS = [(LINK, "a.md", 2), (LINK, "a.md", 3), (MISSING, "Dockerfile", 2), (PIN_CLASS, "Dockerfile", 3)]


@pytest.fixture
def target(tmp_path, monkeypatch) -> Target:
    """
    Returns:
        An empty repository in the working directory of the test, whose
        environment names no proxy.
    """
    for name in list(os.environ):
        if name.lower().endswith("_proxy"):
            monkeypatch.delenv(name)
    made = Target.create(tmp_path / "repo")
    monkeypatch.chdir(made.path)
    return made


@pytest.fixture
def online(monkeypatch):
    """
    Returns:
        A function that makes a Site and host addresses the network of the
        machine.
    """

    def connect(site, addresses: dict):
        monkeypatch.setattr("quality.online.outcome.system_network", lambda _environ: network_to(site, addresses))
        return site

    return connect


def checked(capsys, *args: str) -> tuple:
    """
    Args:
        capsys: The fixture of that name.
        args: Arguments of `quality check` beside the rules.

    Returns:
        The exit code and the JSON report of the online rules and the check
        of nochecks.
    """
    return reported(capsys, *args, *(part for rule in (*ONLINE_RULES, UNUSED) for part in ("--rule", rule)))


def advanced(target: Target, capsys, mode: str) -> tuple:
    target.advance(mode)
    return checked(capsys, *(("--staged",) if mode == "staged" else ("--base", "main")), "--online")


def reported(capsys, *args: str) -> tuple:
    code = main(["check", *args, "--json"])
    return code, json.loads(capsys.readouterr().out)


def group_of(name: str) -> list:
    """
    Returns:
        The --rule arguments naming each rule of a group that runs without
        a database.
    """
    return [part for rule in load(locate(None)).members(name) if rule.tier != "deep" for part in ("--rule", rule.id)]


def hits(report: dict) -> list:
    return sorted((hit["rule"], hit["path"], hit["line"]) for hit in report["findings"])


def not_covered(report: dict) -> list:
    return sorted(note.split(": ")[1] for note in report["notes"] if note.startswith("not_covered: "))


def filled(target: Target) -> None:
    target.write("a.md", PAGE)
    target.write("Dockerfile", IMAGES)
    target.commit()


def test_flag_finds_what_is_gone_and_leaves_the_rest(target, online, serve, capsys):
    online(serve(SERVED), {})
    filled(target)
    code, report = checked(capsys, "--all", "--online")
    assert (code, hits(report), not_covered(report)) == (1, HITS, [])


def test_repository_whose_targets_are_all_there_is_clean(target, online, serve, capsys):
    online(serve(SERVED), {})
    target.write("a.md", f"https://{HOST}/there\n")
    target.write("Dockerfile", f"FROM {REGISTRY}/app:1.2.3\n")
    target.commit()
    code, report = checked(capsys, "--all", "--online")
    assert (code, hits(report), not_covered(report)) == (0, [], [])


def test_without_the_flag_nothing_is_asked_and_every_rule_is_not_covered(target, online, serve, capsys):
    site = online(serve(SERVED), {})
    filled(target)
    code, report = checked(capsys, "--all")
    assert (code, hits(report), not_covered(report)) == (0, [], sorted(ONLINE_RULES))
    assert site.asked == []


def test_behind_a_proxy_nothing_is_asked_and_every_rule_is_not_covered(target, online, serve, capsys, monkeypatch):
    site = online(serve(SERVED), {})
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    filled(target)
    code, report = checked(capsys, "--all", "--online")
    assert (code, hits(report), not_covered(report)) == (0, [], sorted(ONLINE_RULES))
    assert site.asked == []


@pytest.mark.parametrize("failure", [NO_ENTRY, socket.gaierror(socket.EAI_AGAIN, "try again"), OSError("unreachable")])
def test_without_a_network_every_rule_is_not_covered(target, serve, capsys, monkeypatch, failure: OSError):
    def lookup(_host: str, _port: int) -> list:
        raise failure

    network = network_to(serve(SERVED), {})
    monkeypatch.setattr("quality.online.outcome.system_network", lambda _environ: type(network)(lookup, network.public, network.dial, network.tls))
    filled(target)
    code, report = checked(capsys, "--all", "--online")
    assert (code, hits(report), not_covered(report)) == (0, [], sorted(ONLINE_RULES))


def test_host_that_gives_no_verdict_is_not_covered_with_the_count(target, online, serve, capsys):
    busy = {f"{HOST}/{name}": (429, {}, b"") for name in ("there", "gone")}
    online(serve({**SERVED, **busy}), {})
    target.write("a.md", f"https://{HOST}/there https://{HOST}/gone\nhttps://other.dev/gone\n")
    target.commit()
    code, report = checked(capsys, "--all", "--online")
    assert (code, hits(report)) == (1, [(LINK, "a.md", 2)])
    assert [note for note in report["notes"] if HOST in note] == [f"not_covered: {LINK}: {HOST}: HTTP 429: 2 links"]


def test_target_nobody_can_ask_for_is_not_covered_with_the_count(target, online, serve, capsys):
    online(serve(SERVED), {})
    target.write("a.md", f"https://a..dev/b https://c..dev/d\nhttps://{HOST}/{'a' * 3000}\n")
    target.write("compose.yml", 'services:\n  app:\n    image: "evil.dev?\\ud800/a:1"\n')
    target.commit()
    code, report = checked(capsys, "--all", "--online")
    assert (code, hits(report), not_covered(report)) == (0, [], [LINK, LINK, MISSING])
    assert [note.rpartition(": ")[2] for note in report["notes"] if LINK in note] == ["2 links not asked", "1 links"]


def test_repository_without_a_target_sends_nothing(target, online, serve, capsys):
    site = online(serve(SERVED), {})
    target.write("a.md", "no link\n")
    target.commit()
    assert checked(capsys, "--all", "--online")[0] == 0
    assert site.asked == []


@pytest.mark.parametrize("mode", ["staged", "base"])
def test_change_answers_for_the_targets_it_adds_only(target, online, serve, capsys, mode: str):
    site = online(serve(SERVED), {})
    filled(target)
    target.start_feature(mode)
    target.write("a.md", f"{PAGE}\nhttps://{HOST}/new-gone\nhttps://{HOST}/there\n")
    target.write("Dockerfile", f"{IMAGES}FROM {REGISTRY}/app:8.8.8 AS e\nFROM {REGISTRY}/app:1.2.3 AS f\n")
    code, report = advanced(target, capsys, mode)
    assert (code, hits(report)) == (1, [(LINK, "a.md", 5), (MISSING, "Dockerfile", 5)])
    assert {line.split(" ")[1] for line in site.beside_canaries()} == {f"{HOST}/new-gone", f"{REGISTRY}/v2/app/manifests/8.8.8"}


@pytest.mark.parametrize("mode", ["staged", "base"])
def test_change_that_moves_a_dead_link_adds_none(target, online, serve, capsys, mode: str):
    site = online(serve(SERVED), {})
    filled(target)
    target.start_feature(mode)
    target.git("mv", "a.md", "b.md")
    target.write("b.md", f"one more line\n{PAGE}")
    code, report = advanced(target, capsys, mode)
    assert (code, hits(report)) == (0, [])
    assert site.asked == []


def test_waived_target_is_never_asked_and_its_waiver_never_stale(target, online, serve, capsys):
    site = online(serve(SERVED), {})
    target.write("a.md", f"https://{HOST}/gone <!-- nocheck: {LINK} -- fixture -->\n")
    target.write("b.md", f"https://{HOST}/gone\n")
    target.write("Dockerfile", f"FROM {REGISTRY}/app:9.9.9\n")
    target.write(".qualityignore.yml", f"- rule: {LINK}\n  paths: [b.md]\n  reason: fixture\n- rule: {MISSING}\n  paths: [Dockerfile]\n  reason: fixture\n")
    target.commit()
    code, report = checked(capsys, "--all", "--online")
    assert (code, hits(report), len(report["ignored"]), len(report["nocheck"])) == (0, [], 2, 1)
    assert site.asked == []
    code, report = checked(capsys, "--all")
    assert (code, hits(report)) == (0, [])


def test_marker_of_the_pin_file_keeps_a_digest(target, online, serve, capsys):
    online(serve(SERVED), {})
    target.write(".quality/pins.yml", "sources:\n  - files: [none.yml]\n    image: image\nwaiver: 'keep-pin: \\S+'\n")
    target.write("Dockerfile", f"# keep-pin: fixture\nFROM {REGISTRY}/app@{DIGEST}\n")
    target.commit()
    code, report = checked(capsys, "--all", "--online")
    assert (code, hits(report)) == (0, [])


@pytest.mark.parametrize("case", [("a.py", "x = 1  # nocheck: version -- fixture\n", "version"), ("a.vue", "<!-- nocheck: clean -- fixture -->\n", "clean")])
def test_nocheck_of_a_group_is_judged_by_the_rules_that_run_without_requests(target, online, serve, capsys, case: tuple):
    name, text, group = case
    online(serve(SERVED), {})
    target.write(name, text)
    target.commit()
    for flag in ((), ("--online",)):
        code, report = reported(capsys, "--all", *flag, *group_of(group), "--rule", UNUSED)
        assert (code, hits(report)) == (1, [(UNUSED, name, 1)])


@pytest.mark.parametrize("flag", [(), ("--online",)])
def test_ignore_entry_of_a_group_is_judged_by_the_rules_that_run_without_requests(target, online, serve, capsys, flag: tuple):
    online(serve(SERVED), {})
    target.write("a.py", "x = 1\n")
    target.write(".qualityignore.yml", "- rule: version\n  paths: [a.py]\n  reason: fixture\n")
    target.commit()
    assert main(["check", "--all", *flag, *group_of("version")]) == 2
    assert "stale" in capsys.readouterr().err


def test_waiver_of_an_online_rule_that_keeps_nothing_is_no_finding(target, online, serve, capsys):
    online(serve(SERVED), {})
    target.write("a.py", f"x = 1  # nocheck: {LINK} -- fixture\ny = 1  # nocheck: clean.todo-without-link -- fixture\n")
    target.write(".qualityignore.yml", f"- rule: {MISSING}\n  paths: [a.py]\n  reason: fixture\n")
    target.commit()
    for flag in ((), ("--online",)):
        code, report = reported(capsys, "--all", *flag, "--rule", LINK, "--rule", MISSING, "--rule", UNUSED, "--rule", "clean.todo-without-link")
        assert (code, hits(report)) == (1, [(UNUSED, "a.py", 2)])


def test_one_waiver_of_a_group_is_listed_once(target, online, serve, capsys):
    online(serve(SERVED), {})
    target.write("Dockerfile", f"FROM {REGISTRY}/app\nFROM {REGISTRY}/app:9.9.9\nFROM {REGISTRY}/app@{DIGEST}\n")
    target.write(".qualityignore.yml", "- rule: version\n  paths: [Dockerfile]\n  reason: fixture\n")
    target.commit()
    code, report = checked(capsys, "--all", "--online")
    assert (code, hits(report), len(report["ignored"])) == (0, [], 1)


@pytest.mark.parametrize("mode", ["staged", "base"])
def test_change_that_repairs_a_broken_file_is_judged(target, online, serve, capsys, mode: str):
    online(serve(SERVED), {})
    target.write(".quality/pins.yml", "sources: 3\n")
    target.write("Dockerfile", f"FROM {REGISTRY}/app:9.9.9\n")
    target.commit()
    target.start_feature(mode)
    target.write(".quality/pins.yml", "sources:\n  - files: [none.yml]\n    image: image\n")
    target.write("Dockerfile", f"FROM {REGISTRY}/app:9.9.9\nFROM {REGISTRY}/app:1.2.3\n")
    code, report = advanced(target, capsys, mode)
    assert (code, hits(report)) == (1, [(MISSING, "Dockerfile", 1)])
    assert any(note.startswith("base side failed") and MISSING in note for note in report["notes"])


def test_certificates_nobody_can_read_leave_every_rule_not_covered(target, capsys, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", str(target.path / "none.pem"))
    filled(target)
    code, report = checked(capsys, "--all", "--online")
    assert (code, hits(report), not_covered(report)) == (0, [], sorted(ONLINE_RULES))


def test_change_staged_during_the_check_is_not_part_of_it(target, online, serve, capsys, monkeypatch):
    online(serve(SERVED), {})
    target.write("a.md", f"https://{HOST}/there\n")
    target.commit()

    def slow(options):
        outcome = check(options)
        target.write("a.md", f"https://{HOST}/gone\n")
        target.git("add", "a.md")
        return outcome

    monkeypatch.setattr("quality.modes.check", slow)
    code, report = checked(capsys, "--all", "--online")
    assert (code, hits(report)) == (0, [])


def test_file_staged_while_the_change_is_read_is_part_of_it(target, online, serve, capsys, monkeypatch):
    online(serve(SERVED), {})
    target.write("a.md", "text\n")
    target.commit()
    target.write("a.md", "more text\n")
    target.git("add", "a.md")
    changes = Repo.staged_changes

    def late(repo, rev):
        target.write("b.md", f"https://{HOST}/gone\n")
        target.git("add", "b.md")
        return changes(repo, rev)

    def slow(options):
        outcome = check(options)
        monkeypatch.setattr(Repo, "staged_changes", late)
        return outcome

    monkeypatch.setattr("quality.modes.check", slow)
    code, report = checked(capsys, "--staged", "--online")
    assert (code, hits(report)) == (1, [(LINK, "b.md", 1)])


def test_link_with_a_secret_in_its_query_is_never_sent(target, online, serve, capsys):
    site = online(serve(SERVED), {})
    links = ("a?token=1", "b?X-Amz-Signature=1", "c?api_key=1", "gone?keyword=token")
    target.write("a.md", "".join(f"https://{HOST}/{link}\n" for link in links))
    target.commit()
    code, report = checked(capsys, "--all", "--online")
    assert (code, hits(report)) == (1, [(LINK, "a.md", 4)])
    assert set(site.beside_canaries()) == {f"HEAD {HOST}/gone?keyword=token", f"GET {HOST}/gone?keyword=token"}
    assert [note for note in report["notes"] if "3 links" in note and HOST in note]


@pytest.fixture
def hard(tmp_path, online, serve) -> list:
    """
    Returns:
        The arguments of an online check whose rule data makes the links a
        hard rule.
    """
    online(serve(SERVED), {})
    rules = tmp_path / "rules"
    shutil.copytree(locate(None), rules)
    text = (rules / "clean.yml").read_text(encoding="utf-8")
    (rules / "clean.yml").write_text(text.replace(f"- id: {LINK}\n", f"- id: {LINK}\n  hard: true\n"), encoding="utf-8")
    return ["--rules", str(rules), "--online"]


@pytest.mark.parametrize("mode", [("--base", "main"), ("--all", "--waivers-from", "main")])
@pytest.mark.parametrize("held", [False, True])
def test_hard_rule_heeds_only_the_waivers_of_the_base(target, capsys, hard, mode: tuple, held: bool):
    waiver = f"- rule: {LINK}\n  paths: [a.md]\n  reason: fixture\n"
    target.write("a.md", "text\n")
    if held:
        target.write(".qualityignore.yml", waiver)
    target.start_feature("base")
    target.write(".qualityignore.yml", "" if held else waiver)
    target.write("a.md", f"https://{HOST}/gone\n")
    target.commit()
    code, report = checked(capsys, *mode, *hard)
    assert (code, hits(report)) == ((0, []) if held else (1, [(LINK, "a.md", 1)]))


def test_hard_rule_excuses_no_target_the_changed_file_held(target, capsys, hard):
    target.write("a.md", f"https://{HOST}/gone\n")
    target.start_feature("base")
    target.write("a.md", f"https://{HOST}/gone\nmore text\n")
    target.commit()
    code, report = checked(capsys, "--base", "main", *hard)
    assert (code, hits(report)) == (1, [(LINK, "a.md", 1)])


def test_code_scanning_refuses_answers_the_next_upload_may_lack(target, capsys):
    target.write("a.md", "text\n")
    target.commit()
    assert main(["check", "--all", "--online", "--sarif", "out.sarif"]) == 2
    assert "--sarif refuses" in capsys.readouterr().err
