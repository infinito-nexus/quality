import contextlib
import hashlib
import importlib.util
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

from tests.unit.stubs import STUBS

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = REPO_ROOT / "skills" / "kvb-quality-security" / "scripts"
SECURITY = SCRIPTS / "security.py"
SOURCE = REPO_ROOT / "src"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
CACHE = "__pycache__"
GIT_DIR = os.path.dirname(shutil.which("git"))
PLACEHOLDER = "placeholder-value-never-shown"
BASE = "class RuleBasedScanner:\n    MAX_RULE_SCAN_LINES = {lines}\n"
CONFIG = """@dataclass
class MedusaConfig:
    exclude_paths: List[str] = field(default_factory=lambda: ["build/", "env/"])
    exclude_files: List[str] = field(default_factory=lambda: ["*.min.js"])
"""
PARALLEL = """MAX_SCAN_FILE_SIZE = {size}
PER_SCANNER_TIMEOUT = {timeout}


class MedusaParallelScanner:
    FILE_SCANNERS = {{".py": "python", ".json": "json", ".js": "javascript"}}

    def find_scannable_files(self):
        special_exact_names: Set[str] = {{"mcp.json"}}
        special_prefixes = ("Dockerfile", ".env")
        env_suffix = ".env"
        ai_context_dir_names: Set[str] = {{".claude"}}
"""
SIZE = "2 * 1024 * 1024"
LINES = "50_000"
KNOB_TIMEOUT = 'int(os.environ.get("MEDUSA_SCANNER_TIMEOUT") or 60)'
HAND = "review trust boundaries, secrets and injection in the diff by hand, then pass --security '~<n>' to kvb-quality-score"
ANSWERS = {
    "bandit": '{"results": [{"test_id": "B307"}]}\n', "gitleaks": '[{"RuleID": "token"}]\n', "hadolint": '[{"code":"DL3007"}]\n',
    "semgrep": '{"results": [{"check_id": "eval"}]}\n', "shellcheck": '[{"code":2086}]\n',
}
MARKERS = ("pid.txt", "child.txt")
WAIT = 5.0
START_SECONDS = 20


@contextlib.contextmanager
def handled(handler, *numbers: int) -> Iterator[None]:
    """
    Args:
        handler: what the signals do in the block, and in a program started in
            it, as signal.signal() takes it.
        numbers: the signals.
    """
    previous = {number: signal.signal(number, handler) for number in numbers}
    try:
        yield
    finally:
        for number, earlier in previous.items():
            signal.signal(number, earlier)


def gone(pid: int, wait: float) -> bool:
    """
    Args:
        pid: the process to watch.
        wait: seconds to wait for it to end.

    Returns:
        Whether the process is gone or a zombie within wait seconds.
    """
    until = time.monotonic() + wait
    while True:
        try:
            state = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()[0]
        except OSError:
            return True
        if state in "ZX":
            return True
        if time.monotonic() >= until:
            return False
        time.sleep(0.05)


def ended(pids: list[int]) -> None:
    for pid in pids:
        if not gone(pid, 0):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)


def launch() -> ModuleType:
    """
    Returns:
        launch.py of the skill under a name of its own, so a module of the
        same name elsewhere never stands in for it; it imports no sibling.
    """
    spec = importlib.util.spec_from_file_location("kvb_quality_security_launch", SCRIPTS / "launch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def headline(result: subprocess.CompletedProcess) -> str:
    """
    Returns:
        The first line a scan printed, above those of its open findings.
    """
    return result.stdout.partition("\n")[0] + "\n"


class SecurityCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        venv = self.base / "venv"
        self.bin = venv / "bin"
        self.bin.mkdir(parents=True)
        real = Path(sys.executable).resolve()
        for name in ("python", "python3"):
            (self.bin / name).symlink_to(real)
        (venv / "pyvenv.cfg").write_text(f"home = {real.parent}\ninclude-system-site-packages = false\n", encoding="utf-8")
        version = f"python{sys.version_info.major}.{sys.version_info.minor}"
        self.package = venv / "lib" / version / "site-packages" / "medusa"
        self.limits(SIZE, LINES, KNOB_TIMEOUT)
        (self.package / "__init__.py").write_text("", encoding="utf-8")
        (self.package / "config.py").write_text(CONFIG, encoding="utf-8")
        shutil.copyfile(FIXTURES / "entry.py", self.package / "__main__.py")
        self.medusa = self.bin / "medusa"
        self.install_medusa(str(self.bin / "python"))
        self.repo = self.base / "repo"
        self.repo.mkdir()
        self.env = {
            "PATH": f"{self.bin}:{GIT_DIR}",
            "HOME": str(self.base),
            "PYTHONPATH": str(SOURCE),
            "PYTHONDONTWRITEBYTECODE": "1",
            "AGENTS_COUNCIL_ROOT": str(self.base / "council"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.org",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.org",
        }
        self.git("init", "-q", "-b", "main")
        self.write("app.py", "print(1)\n")
        self.write("old.py", "x = 1  # MARK-CRITICAL\n")
        self.write("gone.py", "y = 2  # MARK-HIGH\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")

    def limits(self, size: str, lines: str, timeout: str) -> None:
        """
        Args:
            size: the expression the fake medusa assigns MAX_SCAN_FILE_SIZE.
            lines: the expression it assigns MAX_RULE_SCAN_LINES.
            timeout: the expression it assigns PER_SCANNER_TIMEOUT.
        """
        parallel = PARALLEL.format(size=size, timeout=timeout)
        for name, text in (("core/parallel.py", parallel), ("scanners/base.py", BASE.format(lines=lines))):
            (self.package / name).parent.mkdir(parents=True, exist_ok=True)
            (self.package / name).write_text(text, encoding="utf-8")

    def install_medusa(self, interpreter: str) -> None:
        """
        Args:
            interpreter: the program the fake medusa's shebang names.
        """
        source = (STUBS / "python" / "medusa.py").read_text(encoding="utf-8")
        self.medusa.write_text(f"#!{interpreter} -E\n" + source, encoding="utf-8")
        self.medusa.chmod(0o755)

    def sealed(self) -> str:
        """
        Returns:
            The sha256 of what sha256sum prints for every file of the fake
            medusa's package, sorted by name, the interpreter's caches left
            out.
        """
        files = {path.relative_to(self.package).as_posix(): path for path in self.package.rglob("*") if path.is_file() and CACHE not in path.parts}
        lines = "".join(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {name}\n" for name, path in sorted(files.items()))
        return hashlib.sha256(lines.encode()).hexdigest()

    def planted(self, name: str) -> Path:
        """
        Args:
            name: the fixture to install as a medusa script.

        Returns:
            A folder of its own that holds it, for the front of PATH.
        """
        folder = self.base / "planted"
        folder.mkdir()
        shutil.copyfile(FIXTURES / name, folder / "medusa")
        (folder / "medusa").chmod(0o755)
        return folder

    def git(self, *args: str) -> None:
        subprocess.run(["git", *args], cwd=self.repo, env=self.env, capture_output=True, check=True)

    def started(self, names: tuple[str, ...]) -> list[int]:
        """
        Args:
            names: the files the fake medusa writes its own pid or its
                child's to.

        Returns:
            Those pids, once all are written; all are killed on cleanup.
        """
        markers = [self.bin / name for name in names]
        until = time.monotonic() + START_SECONDS
        while not all(m.exists() and m.read_text(encoding="utf-8") for m in markers) and time.monotonic() < until:
            time.sleep(0.05)
        pids = [int(m.read_text(encoding="utf-8")) for m in markers]
        self.addCleanup(ended, pids)
        return pids

    def write(self, path: str, text: str) -> None:
        (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / path).write_text(text, encoding="utf-8")

    def scan(self, *extra: str, env: dict[str, str]) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SECURITY), "--repo", str(self.repo), "--base", "HEAD", *extra],
            cwd=self.base, env=env, capture_output=True, text=True, check=False,
        )

    def scan_after(self, statement: str) -> subprocess.CompletedProcess:
        """
        Args:
            statement: Python run in the scan's process before security.py
                starts, the modules of the skill importable.

        Returns:
            What the scan did.
        """
        wrap = (
            "import os, runpy, sys; sys.argv = sys.argv[1:]; sys.path.insert(0, os.path.dirname(sys.argv[0])); "
            f"{statement}; runpy.run_path(sys.argv[0], run_name='__main__')"
        )
        return subprocess.run(
            [sys.executable, "-c", wrap, str(SECURITY), "--repo", str(self.repo), "--base", "HEAD"],
            cwd=self.base, env=self.env, capture_output=True, text=True, check=False,
        )

    def accept(self, *flags: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SECURITY), "accept", "--repo", str(self.repo), *flags],
            cwd=self.base, env=self.env, capture_output=True, text=True, check=False,
        )
