import os
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from quality.ruledata import require

MIB = 1 << 20
ESTIMATE = "memory_mib"
MEMINFO = Path("/proc/meminfo")
CGROUPS = Path("/proc/self/cgroup")
CGROUP_ROOT = Path("/sys/fs/cgroup")
UNIFIED = "0"
UNLIMITED = "max"


def host_available() -> int:
    """
    Returns:
        Bytes the host can still hand out: MemAvailable of /proc/meminfo, or
        the physical memory on a host without /proc.
    """
    if not MEMINFO.exists():
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    for line in MEMINFO.read_text(encoding="ascii").splitlines():
        name, _, value = line.partition(":")
        if name == "MemAvailable":
            return int(value.split()[0]) * 1024
    raise ValueError(f"{MEMINFO} names no MemAvailable")


def cgroup_room() -> int | None:
    """
    Returns:
        The fewest bytes any cgroup v2 above this process may still grow by,
        its own included, or None without a memory.max that binds.
    """
    if not CGROUPS.exists():
        return None
    rooms = []
    for line in CGROUPS.read_text(encoding="ascii").splitlines():
        hierarchy, _, path = line.split(":", 2)
        if hierarchy != UNIFIED:
            continue
        directory = CGROUP_ROOT / path.lstrip("/")
        while directory.is_relative_to(CGROUP_ROOT):
            limit, current = directory / "memory.max", directory / "memory.current"
            if limit.exists() and current.exists() and limit.read_text(encoding="ascii").strip() != UNLIMITED:
                rooms.append(int(limit.read_text(encoding="ascii")) - int(current.read_text(encoding="ascii")))
            if directory == CGROUP_ROOT:
                break
            directory = directory.parent
    return min(rooms, default=None)


def memory_budget(share: float) -> int:
    """
    Args:
        share: Part of the available memory one check may take, from
            limits.yml.

    Returns:
        MiB the external tools of one check may hold at once: that share of
        the host's available memory or of the cgroup's room, whichever is
        smaller.
    """
    room = cgroup_room()
    available = host_available() if room is None else min(host_available(), room)
    return int(max(available, 0) * share) // MIB


def estimate(tool: str, settings: dict) -> list:
    """
    Args:
        tool: Tool name from tools.yml.
        settings: Its entry there.

    Returns:
        Its memory_mib: MiB it takes at start and per thread.
    """
    return require(settings, ESTIMATE, f"tools.yml {tool}")


def tool_threads(threads: int, files: int) -> int:
    """
    Args:
        threads: The run's thread cap.
        files: How many files the tool gets.

    Returns:
        The threads the tool runs: the cap, at most one per file and at
        least one.
    """
    return max(1, min(threads, files))


def tool_need(tool: str, settings: dict, threads: int) -> int:
    """
    Args:
        tool: Tool name from tools.yml.
        settings: Its entry there.
        threads: The run's thread cap.

    Returns:
        MiB the tool is estimated to take at that cap.
    """
    base, per_thread = estimate(tool, settings)
    return base + per_thread * threads


def granted_cores() -> int | None:
    """
    Returns:
        The cores this process may run on, fewer than the host has under
        taskset or in a cpuset; the host's cores on a platform without
        affinity, or None where Python cannot tell.
    """
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count()


def thread_cap(requested: int | None, estimates: list, budget: int, cores: int | None) -> int:
    """
    Args:
        requested: The --threads value, or None.
        estimates: Each tool's estimate().
        budget: MiB of memory_budget().
        cores: granted_cores().

    Returns:
        The threads each external tool may run: the requested value, else
        as many as the hungriest tool fits into the budget, at most the
        cores and at least one.
    """
    if requested is not None:
        return requested
    fits = [(budget - base) // per_thread for base, per_thread in estimates if per_thread]
    return max(1, min(bound for bound in (cores, *fits) if bound is not None))


def sized(requested: int | None, tools: dict, share: float) -> int:
    """
    Args:
        requested: The --threads value, or None.
        tools: tools.yml.
        share: memory_share of limits.yml.

    Returns:
        The run's threads per tool, from the memory budget at the start.
    """
    estimates = [estimate(tool, settings) for tool, settings in tools.items()]
    return thread_cap(requested, estimates, memory_budget(share), granted_cores())


def side_by_side(jobs: list, budget: int, need, work) -> dict:
    """
    Args:
        jobs: (tool, payload) pairs.
        budget: MiB of memory_budget().
        need: Function of a tool giving the MiB it takes.
        work: Function of a tool and its payload giving its result.

    Returns:
        Per tool, its result. The tools start side by side; one whose need
        does not fit the rest of the budget waits until running ones end.
    """
    gate = Gate(budget)

    def gated(tool: str, payload):
        with gate.hold(need(tool)):
            return work(tool, payload)

    with ThreadPoolExecutor(max(len(jobs), 1)) as pool:
        futures = {tool: pool.submit(gated, tool, payload) for tool, payload in jobs}
        return {tool: future.result() for tool, future in futures.items()}


class Gate:
    def __init__(self, budget: int):
        """
        Args:
            budget: MiB of memory_budget().
        """
        self.budget = max(budget, 1)
        self.free = self.budget
        self.changed = threading.Condition()

    @contextmanager
    def hold(self, need: int):
        """
        Args:
            need: MiB one tool is estimated to take; a need over the budget
                waits until the tool is the only one running.
        """
        taken = max(1, min(need, self.budget))
        with self.changed:
            self.changed.wait_for(lambda: self.free >= taken)
            self.free -= taken
        try:
            yield
        finally:
            with self.changed:
                self.free += taken
                self.changed.notify_all()
