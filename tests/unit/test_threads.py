import argparse
import os
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from quality import QualityError
from quality.adapters import REGISTRY, Collector, Invocation, memory, scancode
from quality.adapters.base import Bound, Command, thread_environment
from quality.adapters.memory import thread_cap
from quality.cli import thread_count
from quality.ruledata import BUILTIN, load

RULES = Path(__file__).resolve().parents[2] / "rules"
DATA = load(RULES)
CAPS = {
    "rg": ("Dockerfile", "dockerfile", ["--threads", "2"]),
    "ast-grep": ("a.py", "python", ["--threads", "2"]),
    "hadolint": ("Dockerfile", "dockerfile", ["+RTS", "-N2", "-RTS"]),
    "jscpd": ("a.c", "c", ["--workers", "2"]),
    "semgrep": ("a.js", "javascript", ["--jobs", "2"]),
    "scancode": ("a.py", "any", ["--processes", "2"]),
}


def prefixes(tool: str, threads, tmp_path: Path) -> list:
    path, kind, _cap = CAPS[tool]
    binding = next(item for item in DATA.bindings()[tool] if kind in item.kinds)
    files = [f"{index}/{path}" for index in range(2 * scancode.FILES_PER_PROCESS)]
    bound = [Bound(binding, files, {name: frozenset({kind}) for name in files})]
    empty_json = tmp_path / "empty.json"
    empty_json.write_text("{}\n", encoding="utf-8")
    values = {"rules_dir": RULES, "database": None, "work_dir": tmp_path, "empty_json": empty_json, "threads": threads}
    commands = REGISTRY[tool].commands(bound, {**DATA.tool(tool), **values}, tmp_path / "empty.yaml")
    return [command.prefix for command in commands]


def holds(prefix: list, cap: list) -> bool:
    return any(prefix[start : start + len(cap)] == cap for start in range(len(prefix)))


@pytest.mark.parametrize("tool", sorted(CAPS))
def test_each_tool_gets_the_run_thread_cap(tool, tmp_path, monkeypatch):
    monkeypatch.setattr(scancode, "unix_sockets", lambda: True)
    capped = prefixes(tool, 2, tmp_path)
    assert capped and all(holds(prefix, CAPS[tool][2]) for prefix in capped)


def test_the_go_tools_and_ruff_take_the_cap_from_the_environment():
    assert thread_environment(3) == {"GOMAXPROCS": "3", "RAYON_NUM_THREADS": "3"}


ESTIMATES = [[100, 0], [500, 400], [200, 100]]


@pytest.mark.parametrize(
    ("requested", "budget", "cores", "expected"),
    [(3, 100, 16, 3), (None, 2500, 16, 5), (None, 100_000, 16, 16), (None, 100_000, None, 248), (None, 600, 16, 1)],
)
def test_without_threads_the_hungriest_tool_fits_the_budget_at_most_the_cores(requested, budget, cores, expected):
    assert thread_cap(requested, ESTIMATES, budget, cores) == expected


def test_a_pinned_check_takes_at_most_the_cores_it_was_granted(monkeypatch):
    monkeypatch.setattr(memory, "memory_budget", lambda _share: 100_000)
    monkeypatch.setattr(memory.os, "cpu_count", lambda: 20)
    monkeypatch.setattr(memory.os, "sched_getaffinity", lambda _pid: {2, 3, 7})
    assert memory.sized(None, DATA.tools, 0.5) == 3
    monkeypatch.delattr(memory.os, "sched_getaffinity")
    assert memory.sized(None, DATA.tools, 0.5) == 20


def test_the_budget_is_a_share_of_the_tightest_cgroup_room_or_the_host(tmp_path, monkeypatch):
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal: 33554432 kB\nMemAvailable: 8388608 kB\n", encoding="ascii")
    root = tmp_path / "cgroup"
    (root / "a" / "b").mkdir(parents=True)
    (root / "a" / "memory.max").write_text("max\n", encoding="ascii")
    (root / "a" / "memory.current").write_text("0\n", encoding="ascii")
    (root / "a" / "b" / "memory.max").write_text(f"{4 << 30}\n", encoding="ascii")
    (root / "a" / "b" / "memory.current").write_text(f"{1 << 30}\n", encoding="ascii")
    cgroups = tmp_path / "self-cgroup"
    cgroups.write_text("0::/a/b\n", encoding="ascii")
    monkeypatch.setattr(memory, "MEMINFO", meminfo)
    monkeypatch.setattr(memory, "CGROUP_ROOT", root)
    monkeypatch.setattr(memory, "CGROUPS", cgroups)
    assert memory.memory_budget(0.5) == 1536
    cgroups.write_text("0::/a\n", encoding="ascii")
    assert memory.memory_budget(0.5) == 4096
    monkeypatch.setattr(memory, "CGROUPS", tmp_path / "missing")
    assert memory.memory_budget(0.25) == 2048


@pytest.mark.parametrize(
    ("count", "expected"),
    [(1, "0"), (2 * scancode.FILES_PER_PROCESS - 1, "0"), (2 * scancode.FILES_PER_PROCESS, "2"), (3 * scancode.FILES_PER_PROCESS, "3")],
)
def test_scancode_starts_only_processes_that_get_enough_files_on_a_64_gb_host(tmp_path, monkeypatch, count, expected):
    meminfo = tmp_path / "meminfo"
    meminfo.write_text(f"MemTotal: {64 << 20} kB\nMemAvailable: {60 << 20} kB\n", encoding="ascii")
    monkeypatch.setattr(memory, "MEMINFO", meminfo)
    monkeypatch.setattr(memory, "CGROUPS", tmp_path / "missing")
    monkeypatch.setattr(memory.os, "sched_getaffinity", lambda _pid: set(range(20)))
    monkeypatch.setattr(scancode, "unix_sockets", lambda: True)
    threads = memory.sized(None, DATA.tools, 0.5)
    assert threads > 3
    binding = next(item for item in DATA.bindings()["scancode"] if "any" in item.kinds)
    files = [f"{index}.py" for index in range(count)]
    bound = [Bound(binding, files, {path: frozenset({"any"}) for path in files})]
    empty_json = tmp_path / "empty.json"
    empty_json.write_text("{}\n", encoding="utf-8")
    resources = {"rules_dir": RULES, "database": None, "work_dir": tmp_path, "empty_json": empty_json, "threads": threads}
    runtime = SimpleNamespace(resources=resources, resolve=lambda tool: tool, empty_file=tmp_path / "empty.yaml", settings=lambda raw: {**raw, **resources})
    collector = Collector(DATA, runtime)
    prefixes = []
    collector.run_chunk = lambda _tool, _binary, command, _snapshot: prefixes.append(command.prefix) or []
    collector.run_tool("scancode", bound, None)
    assert prefixes and all(holds(prefix, ["--processes", expected]) for prefix in prefixes)


class Ran(Exception):
    pass


@pytest.mark.parametrize(("tool", "kind", "cap", "expected"), [("gitleaks", "any", 20, "3"), ("ruff", "python", 20, "3"), ("gitleaks", "any", 2, "2")])
def test_a_tool_that_reads_its_cap_from_the_environment_gets_the_cap_its_files_reserved(tool, kind, cap, expected, tmp_path):
    binding = next(item for item in DATA.bindings()[tool] if kind in item.kinds)
    files = ["a.py", "b.py", "c.py"]
    bound = [Bound(binding, files, {path: frozenset({kind}) for path in files})]
    shared = {"PATH": "/bin", **thread_environment(cap)}
    collector = Collector(DATA, SimpleNamespace(resources={"threads": cap}, env=shared))
    seen = {}

    def run(_argv, _cwd, env, _timeout):
        seen.update(env)
        raise Ran

    with mock.patch("quality.adapters.run", run), pytest.raises(Ran):
        collector.execute(tool, Invocation([tool], tmp_path), Command([], files, bound), None)
    assert seen == {"PATH": "/bin", **thread_environment(int(expected))}
    assert shared == {"PATH": "/bin", **thread_environment(cap)}


def test_threads_accepts_one_to_the_host_cores():
    assert thread_count("1") == 1
    assert thread_count(str(os.cpu_count())) == os.cpu_count()


@pytest.mark.parametrize("text", ["0", "-1", "", " 1", "+1", "1.0", "abc", "١", "²", str(os.cpu_count() + 1), "9" * 20])
def test_threads_refuses_anything_else(text):
    with pytest.raises(argparse.ArgumentTypeError):
        thread_count(text)


TOOLS = [("ruff", []), (BUILTIN, []), ("rg", []), ("lizard", [])]


class Recorder:
    def __init__(self, barrier):
        self.barrier = barrier
        self.lock = threading.Lock()
        self.running = 0
        self.peak = 0
        self.calling_thread = {}

    def __call__(self, tool: str, _bound: list, _snapshot) -> list:
        self.calling_thread[tool] = threading.current_thread() is threading.main_thread()
        with self.lock:
            self.running += 1
            self.peak = max(self.peak, self.running)
        if self.barrier is not None and tool != BUILTIN:
            self.barrier.wait(timeout=30)
        with self.lock:
            self.running -= 1
        if tool == "rg":
            raise QualityError("rg failed")
        return [tool]


def collector_with(recorder: Recorder) -> Collector:
    collector = Collector(DATA, SimpleNamespace(resources={"threads": 2, "memory_share": 0.5}))
    collector.run_tool = recorder
    return collector


def results(collector: Collector) -> list:
    return [(hits, None if error is None else str(error)) for hits, error in collector.run_all(TOOLS, None)]


def run_all(budget: int, recorder: Recorder) -> list:
    with mock.patch("quality.adapters.memory_budget", return_value=budget):
        return results(collector_with(recorder))


def test_the_budget_is_measured_when_the_tools_start_not_when_the_session_opens():
    recorder = Recorder(None)
    collector = collector_with(recorder)
    with mock.patch("quality.adapters.memory_budget", return_value=1) as measured:
        assert results(collector) == [(["ruff"], None), ([BUILTIN], None), ([], "rg failed"), (["lizard"], None)]
    assert recorder.peak == 1
    measured.assert_called_once_with(0.5)


def test_tools_that_fit_the_budget_run_side_by_side_and_the_builtin_rules_in_the_calling_thread():
    recorder = Recorder(threading.Barrier(3))
    assert run_all(1_000_000, recorder) == [(["ruff"], None), ([BUILTIN], None), ([], "rg failed"), (["lizard"], None)]
    assert recorder.calling_thread == {"ruff": False, BUILTIN: True, "rg": False, "lizard": False}


def test_negative_control_a_tool_over_the_budget_runs_alone():
    recorder = Recorder(None)
    assert run_all(1, recorder) == [(["ruff"], None), ([BUILTIN], None), ([], "rg failed"), (["lizard"], None)]
    assert recorder.peak == 1


def test_the_gate_holds_back_a_need_that_does_not_fit_beside_the_running_one():
    gate = memory.Gate(10)
    entered = threading.Event()

    def second():
        with gate.hold(6):
            entered.set()

    with gate.hold(6):
        waiter = threading.Thread(target=second)
        waiter.start()
        assert not entered.wait(0.2)
    waiter.join(timeout=5)
    assert entered.is_set()
    with gate.hold(4), gate.hold(4):
        assert gate.free == 2
