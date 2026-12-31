import ast
import contextlib
import http.client
import os
import signal
import ssl
import subprocess
import sys
import time
import urllib.error
from pathlib import Path

import pytest

from quality.environment import tool_environment
from tests.unit import needs
from tests.unit.stubs import install_stub

SUITE = Path("tests") / "unit" / "fixtures" / "needs" / "suite.py"
RULES_HOLDER, ASKER = SUITE.with_name("rules.py"), SUITE.with_name("ask.py")
SKIPS = {"skip", "skipif", "importorskip", "skipIf", "skipTest", "skipUnless", "SkipTest"}
RUNNERS = {"pytest", "unittest"}
AWAITING = {"raises", "assertRaises"}
LIGHT = "import sys; sys.modules['pathspec'] = None; import tests.conftest"
HELPER = needs.ROOT / "tests" / "unit" / "needs.py"
NO_DAEMON = "error: cannot connect to socket at '/nix/var/nix/daemon-socket/socket'"


@pytest.fixture
def programs(tmp_path, monkeypatch) -> Path:
    """
    Returns:
        An empty folder that is the whole PATH the needs are checked on.
    """
    folder = tmp_path / "bin"
    folder.mkdir()
    monkeypatch.setitem(needs.CALLER, "PATH", str(folder))
    monkeypatch.setattr(needs, "RUN", needs.Run())
    return folder


@pytest.mark.parametrize(
    ("behaviour", "why"),
    [
        ({"stdout": "ruff 1.0\n"}, ""),
        ({"stderr": f"warning: old\n{NO_DAEMON}\n\n", "exit": 1}, f"exits 1: {NO_DAEMON}"),
        ({"stdout": "only here\n", "exit": 3}, "exits 3: only here"),
        ({"exit": 4}, "exits 4"),
    ],
    ids=["works", "names-its-error-last", "writes-to-stdout", "silent"],
)
@pytest.mark.parametrize("name", ["nix", "gpg", "ssh-keygen", "node", "ruff"])
def test_a_need_is_met_only_by_a_program_that_does_its_work(programs, name, behaviour, why):
    assert needs.checked(name) == f"{name} is not on PATH"
    install_stub(programs, name, "shell/tool.sh", behaviour)
    assert needs.checked(name) == (why and f"{name} {why}")


def test_docker_without_its_daemon_is_named_without_the_address_of_the_daemon(programs):
    assert needs.checked("docker") == "docker is not on PATH"
    install_stub(programs, "docker", "shell/tool.sh", {})
    assert needs.checked("docker") == ""
    install_stub(programs, "docker", "shell/tool.sh", {"stderr": "failed to connect to tcp://build.example:2375\n", "exit": 1})
    assert needs.checked("docker").startswith("docker reaches no daemon")
    assert "build.example" not in needs.checked("docker")


def test_a_version_is_asked_without_the_home_and_the_tokens_of_the_caller(monkeypatch):
    seen = {}
    monkeypatch.setitem(needs.CALLER, "SEMGREP_APP_TOKEN", "a-token")
    monkeypatch.setitem(needs.CALLER, "HOME", "/home/caller")
    monkeypatch.setattr(needs, "broken", lambda _argv, env: seen.update(env))
    needs.checked("semgrep")
    assert seen["PATH"] == needs.CALLER["PATH"]
    assert seen.items() <= tool_environment(needs.CALLER["PATH"], Path(seen["HOME"]), None).items()
    assert not {"a-token", "/home/caller"} & set(seen.values())


def test_a_program_that_cannot_start_is_no_error_of_the_helper(programs):
    (programs / "ruff").write_bytes(b"\x7fELF")
    (programs / "ruff").chmod(0o755)
    assert needs.checked("ruff").startswith("ruff does not run: ")


def test_nix_has_to_write_into_its_store_and_gpg_into_a_home_of_its_own(programs, tmp_path):
    for name in ("nix", "gpg"):
        install_stub(programs, name, "shell/tool.sh", {"log": tmp_path / name, "log_format": "args"})
        assert needs.checked(name) == ""
    assert needs.STORE_WRITE in (tmp_path / "nix").read_text(encoding="utf-8")
    assert "--quick-gen-key" in (tmp_path / "gpg").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("behaviour", "why"),
    [({}, "the one on PATH runs none, git 2.56 does"), ({"stderr": "git: 'hook' is not a git command\n", "exit": 1}, "git exits 1: git: 'hook' is not a git command")],
    ids=["runs-none", "too-old"],
)
def test_a_git_that_runs_no_hook_of_its_config_is_named(programs, behaviour, why):
    install_stub(programs, "git", "shell/tool.sh", behaviour)
    assert needs.configured_hooks() == why


def test_an_account_that_no_file_mode_binds_is_named(monkeypatch):
    def refused(_path):
        raise PermissionError

    monkeypatch.setattr(needs.Path, "touch", lambda _path: None)
    assert needs.bound_by_modes().startswith(f"user {os.geteuid()} writes into")
    monkeypatch.setattr(needs.Path, "touch", refused)
    assert needs.bound_by_modes() == ""


@pytest.mark.parametrize(
    ("raised", "why"),
    [
        (urllib.error.HTTPError("https://host.example/", 403, "Forbidden", None, None), ""),
        (urllib.error.URLError(ssl.SSLCertVerificationError("unknown issuer")), ""),
        (urllib.error.URLError(ssl.SSLEOFError(8, "cut off")), "it does not answer: cut off"),
        (urllib.error.URLError(OSError("no route")), "it does not answer: no route"),
        (TimeoutError("timed out"), "it does not answer: timed out"),
        (OSError("Tunnel failed: 502 \x1b[31mred"), "it does not answer: Tunnel failed: 502 [31mred"),
        (ValueError("no address: http:/user:password@proxy.example"), "the address of the proxy is not readable"),
        (http.client.InvalidURL("nonnumeric port: 'password@proxy.example'"), "the address of the proxy is not readable"),
    ],
    ids=["refused", "untrusted", "cut", "unreachable", "slow", "steers-the-terminal", "names-a-password", "quotes-a-password"],
)
def test_a_host_that_answers_anything_is_reached(monkeypatch, raised, why):
    def urlopen(*_args, **_options):
        raise raised

    monkeypatch.setattr(needs.urllib.request, "urlopen", urlopen)
    assert needs.checked("network to host.example") == why


@pytest.mark.parametrize(
    ("here", "silent", "why"),
    [
        (True, "github.com", ""),
        (False, None, ""),
        (False, "registry.npmjs.org", "they are not on this machine, and registry.npmjs.org: it does not answer"),
    ],
    ids=["on-this-machine", "can-be-fetched", "neither"],
)
def test_the_inputs_of_the_flake_are_here_or_can_be_fetched(programs, monkeypatch, here, silent, why):
    install_stub(programs, "nix", "shell/tool.sh", {} if here else {"exit": 1})
    needs.RUN.answers["nix"] = ""
    monkeypatch.setattr(needs, "unanswered", lambda host: "it does not answer" if host == silent else "")
    assert needs.checked("inputs of flake.lock") == why


def test_the_inputs_of_the_flake_need_a_nix_that_works(programs):
    assert needs.checked("inputs of flake.lock") == "nix is not on PATH"


def test_an_input_of_an_unknown_kind_is_no_guess():
    with pytest.raises(LookupError, match="gitlab"):
        needs.host_of({"type": "gitlab", "owner": "a", "repo": "b"})


def test_the_helper_loads_where_a_package_of_quality_is_missing():
    result = subprocess.run([sys.executable, "-c", LIGHT], cwd=needs.ROOT, env={"PATH": os.environ["PATH"]}, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def test_a_need_nobody_checks_stops_the_test_with_its_name():
    with pytest.raises(LookupError, match="'nixx'"):
        needs.demand("nixx")


@pytest.mark.parametrize(
    ("code", "stderr", "installed", "blamed"),
    [
        (2, "quality: missing tool: ruff\n", None, True),
        (2, "quality: ruff exited with undocumented code 127\n", {"exit": 127}, True),
        (2, "quality: ruff exited with undocumented code 9\n", {}, False),
        (1, "quality: missing tool: ruff\n", None, False),
        (2, "quality: .ruff.toml is no file, my-ruff neither\n", None, False),
    ],
    ids=["missing", "broken", "works-here", "findings", "another-word"],
)
def test_a_stopped_run_is_skipped_only_for_a_tool_this_machine_lacks(programs, code, stderr, installed, blamed):
    if installed is not None:
        install_stub(programs, "ruff", "shell/tool.sh", installed)
    ended = pytest.raises(pytest.skip.Exception, match="needs ruff: ") if blamed else contextlib.nullcontext()
    with ended:
        needs.demand_blamed(code, stderr, str(programs))


def test_a_tool_the_test_hid_or_faked_is_not_blamed_on_the_machine(programs, tmp_path):
    install_stub(tmp_path / "shims", "ruff", "shell/tool.sh", {"exit": 1})
    for path_value in (str(tmp_path), f"{tmp_path / 'shims'}{os.pathsep}{programs}"):
        needs.demand_blamed(needs.STOPPED, "quality: missing tool: ruff\n", path_value)


def test_a_tool_quality_has_to_do_without_is_not_blamed(programs):
    unbundled = needs.programs().keys() - needs.bundled_tools().keys()
    assert unbundled
    for name in unbundled:
        needs.demand_blamed(needs.STOPPED, f"quality: missing tool: {name}\n", str(programs))


def suite(tmp_path: Path, behaviour: dict, *options: str) -> tuple:
    """
    Args:
        tmp_path: The test's own folder.
        behaviour: What the ruff of the run does.
        options: Further options of pytest.

    Returns:
        The finished pytest over SUITE and how often it asked ruff.
    """
    log = tmp_path / "asked"
    log.touch()
    install_stub(tmp_path / "bin", "ruff", "shell/tool.sh", {"log": log, "log_format": "args", **behaviour})
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", "PYTHONDONTWRITEBYTECODE": "1"}
    argv = [sys.executable, "-m", "pytest", "--basetemp", str(tmp_path / "run"), *options, str(SUITE)]
    result = subprocess.run(argv, cwd=needs.ROOT, env=env, capture_output=True, text=True, check=False, timeout=120)
    return result, len(log.read_text(encoding="utf-8").splitlines())


@pytest.mark.parametrize("workers", [(), ("-n", "2")], ids=["one-process", "workers"])
def test_a_missing_need_is_worked_out_once_and_skips_every_test_that_has_it(tmp_path, workers):
    result, asked = suite(tmp_path, {"stderr": "no licence\n", "exit": 1}, *workers)
    assert (result.returncode, asked) == (0, 1), result.stdout + result.stderr
    assert "10 skipped" in result.stdout
    assert "[9] tests/unit/needs.py:" in result.stdout.replace("SKIPPED ", "")
    assert "needs ruff: ruff exits 1: no licence" in result.stdout


def test_the_option_turns_a_missing_need_into_a_failure_but_not_what_ci_goes_without(tmp_path):
    result, _asked = suite(tmp_path, {"stderr": "no licence\n", "exit": 1}, "--missing-need", "fail")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "1 failed, 1 skipped, 8 errors" in result.stdout
    assert "needs ruff: ruff exits 1: no licence" in result.stdout
    assert f"needs medusa: medusa is not on PATH; CI goes without it on purpose: {needs.OUTSIDE_CI['medusa']}" in result.stdout


def test_a_met_need_lets_the_test_run_under_the_option(tmp_path):
    result, _asked = suite(tmp_path, {}, "--missing-need", "fail")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "9 passed, 1 skipped" in result.stdout


def named(node: ast.expr) -> str:
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")


def can_skip(node: ast.AST) -> bool:
    if isinstance(node, ast.ImportFrom):
        names = {alias.name for alias in node.names}
        return not SKIPS.isdisjoint(names) or ("*" in names and node.module in RUNNERS)
    return isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and node.attr in SKIPS


def awaited(node: ast.AST) -> set:
    if isinstance(node, ast.Call) and named(node.func) in AWAITING:
        return {part for argument in (*node.args, *node.keywords) for part in ast.walk(argument)}
    return set()


def skips(source: str) -> list:
    """
    Args:
        source: Text of a Python file.

    Returns:
        The line of each name that can skip a test, however it is used; the
        exceptions a `raises` waits for are none.
    """
    nodes = list(ast.walk(ast.parse(source)))
    expected = set().union(*map(awaited, nodes))
    return sorted({node.lineno for node in nodes if can_skip(node) and node not in expected})


def test_every_way_to_skip_past_the_helper_is_seen():
    lines = [
        "@pytest.mark.skip",
        "def test_a(): pytest.skip('x')",
        "@unittest.skipIf(True, 'x')",
        "def test_b(self): self.skipTest('x')",
        "mark = pytest.mark.skipif(True, reason='x')",
        "module = pytest.importorskip('x')",
        "pytestmark = [pytest.mark.skip]",
        "case = pytest.param(1, marks=pytest.mark.skip)",
        "def test_c(): raise unittest.SkipTest('x')",
        "def test_d(): raise pytest.skip.Exception('x')",
        "from pytest import skip as leave",
        "from unittest import SkipTest",
        "import pytest as runner; runner.skip('x')",
        "from pytest import *; skip('x')",
        "def helper(case): case.skipTest('x')",
        "marks = pytest.mark; marks.skip",
        "from _pytest.outcomes import skip",
    ]
    others = [
        "with pytest.raises(pytest.skip.Exception): demand('nix')",
        "with pytest.raises(expected_exception=pytest.skip.Exception): demand('nix')",
        "self.assertRaises(unittest.SkipTest)",
        "self.skip = 1",
    ]
    assert skips("\n".join([*lines, *others])) == list(range(1, len(lines) + 1))


def test_no_test_skips_past_the_helper():
    files = [path for path in (needs.ROOT / "tests").rglob("*.py") if path != HELPER]
    assert files
    found = [f"{path.relative_to(needs.ROOT)}:{line}" for path in files for line in skips(path.read_text(encoding="utf-8"))]
    assert found == [], "name the need with tests/unit/needs.py: a mark needs(), demand() or lacking()"


@contextlib.contextmanager
def running(tmp_path: Path, program: Path, *args: str):
    """
    Args:
        tmp_path: Holds `temp`, the folder for temporary files, and `bin`,
            the programs in front of PATH.
        program: One of the fixtures that keep a folder of the tests.
        args: Its arguments.

    Yields:
        The process, in a group of its own that is killed at the end.
    """
    (tmp_path / "temp").mkdir(exist_ok=True)
    path = f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"
    env = {**os.environ, "PATH": path, "TMPDIR": str(tmp_path / "temp"), "PYTHONPATH": f"{needs.ROOT / 'src'}{os.pathsep}{needs.ROOT}"}
    argv = [sys.executable, "-B", str(program), *args]
    with subprocess.Popen(argv, cwd=needs.ROOT, env=env, stdout=subprocess.PIPE, text=True, start_new_session=True) as process:
        try:
            yield process
        finally:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)


def folders(tmp_path: Path, kind: str) -> set:
    return {path.name for path in (tmp_path / "temp").glob(f"quality-test-{kind}-*")}


def test_the_rules_a_killed_run_left_are_swept_and_those_of_a_running_one_stay(tmp_path):
    with running(tmp_path, RULES_HOLDER, "60") as first:
        kept = Path(first.stdout.readline().strip())
        [held] = folders(tmp_path, "rules")
        with running(tmp_path, RULES_HOLDER, "0") as second:
            assert Path(second.stdout.readline().strip()) != kept
            assert second.wait(timeout=60) == 0
        assert folders(tmp_path, "rules") == {held}
        assert (kept / "tools.yml").is_file()
    assert folders(tmp_path, "rules") == {held}
    with running(tmp_path, RULES_HOLDER, "0") as third:
        assert third.wait(timeout=60) == 0
    assert folders(tmp_path, "rules") == set()


def test_the_home_a_killed_probe_left_is_swept_and_that_of_a_running_one_stays(tmp_path):
    mark = tmp_path / "started"
    install_stub(tmp_path / "bin", "ruff", "shell/tool.sh", {"touch": mark, "sleep": 60})
    with running(tmp_path, ASKER, "ruff"):
        deadline = time.monotonic() + 60
        while not mark.exists():
            assert time.monotonic() < deadline
            time.sleep(0.05)
        [held] = folders(tmp_path, "needs")
        install_stub(tmp_path / "bin", "ruff", "shell/tool.sh", {"stdout": "ruff 1.0\n"})
        with running(tmp_path, ASKER, "ruff") as second:
            assert second.stdout.readline() == "''\n"
        assert folders(tmp_path, "needs") == {held}
    with running(tmp_path, ASKER, "ruff") as third:
        assert third.stdout.readline() == "''\n"
        third.wait(timeout=60)
    assert folders(tmp_path, "needs") == set()
