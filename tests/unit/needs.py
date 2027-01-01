import contextlib
import fcntl
import functools
import http.client
import json
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CALLER = dict(os.environ)
PROBE_S = 120
ANSWER_S = 20
NETWORK = "network to "
NIX = ("nix", "--extra-experimental-features", "nix-command flakes")
STORE_WRITE = 'builtins.toFile "quality-test-needs" "works"'
LOCKED_INPUTS = (
    "map (node: (builtins.fetchTree node.locked).outPath) (builtins.filter (node: node ? locked)"
    " (builtins.attrValues (builtins.fromJSON (builtins.readFile {lock})).nodes))"
)
KEY = ("--batch", "--passphrase", "", "--quick-gen-key", "Needs <needs@example.org>", "ed25519", "sign", "never")
QUIET = {"LC_ALL": "C.UTF-8", "SEMGREP_ENABLE_VERSION_CHECK": "0", "SEMGREP_SEND_METRICS": "off", "EIO_BACKEND": "posix"}
OTHER_TOOLS = ("ansible-playbook", "bandit", "make", "node", "prospector")
CHILDREN = "a system that lists the children of a process below /proc"
CONFIG_HOOKS = "git that runs a hook its config names"
STOPPED = 2
LIVE_STACK = "the live stack"
FREE_HOUR = "a free hour of the live stack"
STEADY_YEAR = "a day away from the turn of the year"
FLAKE_INPUTS = "inputs of flake.lock"
REGISTRIES = {"github": "github.com"}
OUTSIDE_CI = {
    "20 CPUs": "a runner has 4, and the budget of the deep tier holds for 20",
    "EGRESS_RUNTIMES": "the egress tests join the stack of `make up` and change networks and containers of the host",
    "INFINITO_CORE_DIR": "a runner has no checkout of core and no stack it deployed",
    "QUALITY_CORE_DIR": "a benchmark reads a checkout of core at one commit",
    "QUALITY_E2E_BINARY": "`make test-e2e` clones two more repositories and runs under the docker runtime of a sandbox host",
    LIVE_STACK: "`make verify-compose` deploys it through a checkout of core",
    FREE_HOUR: "the live stack counts the submissions of everybody per hour",
    STEADY_YEAR: "no licence answer is kept on 31 December and 1 January",
    "the internet inside a container": "the egress tests that ask it run beside the stack of `make up`",
    CHILDREN: "macOS lists none, so there a run at its limit ends the groups it knows of only",
    "a quiet host": "nobody but the provider decides how busy a shared runner is, and a budget holds on a quiet one only",
    "an adapter for every rule": "a pending rule has none yet",
    "medusa": "quality does not bundle it, and the tests of the skill bring a stand-in",
}


def printed(text: str) -> str:
    """
    Args:
        text: What a program wrote to one of its streams.

    Returns:
        Its last line that is not blank, where a program names its error,
        without what steers a terminal.
    """
    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    return "".join(filter(str.isprintable, lines[-1])) if lines else ""


def broken(argv: tuple, env: dict) -> str:
    """
    Args:
        argv: A program by its name and the arguments of a call that has to succeed.
        env: Environment of the call.

    Returns:
        Why the program does not work here, empty when the call succeeds.
    """
    name = argv[0]
    if shutil.which(name, path=env["PATH"]) is None:
        return f"{name} is not on PATH"
    try:
        result = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=PROBE_S, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"{name} does not run: {error}"
    if result.returncode == 0:
        return ""
    said = printed(result.stderr) or printed(result.stdout)
    return ": ".join(part for part in (f"{name} exits {result.returncode}", said) if part)


def own_scratch():
    """
    Returns:
        A new folder for one probe. Those of killed runs are removed first,
        one a running test still holds stays. quality is imported here, since
        this file also loads where src is not on the path.
    """
    from quality.agent.scratch import Scratch

    return Scratch("quality-test-needs-", None)


def version_of(name: str) -> str:
    """
    Args:
        name: A program that prints its version.

    Returns:
        Why it does not, with a home of its own and the settings quality
        gives its tools: with the caller's, semgrep asks its server and stores
        a token it finds there. Of quality only what needs no package is
        imported, since the virtual environment of the service holds less.
    """
    with own_scratch() as home:
        return broken((name, "--version"), {**QUIET, "PATH": CALLER["PATH"], "HOME": str(home), "SCANCODE_TEMP": str(home)})


def nix_store() -> str:
    return broken((*NIX, "eval", "--raw", "--expr", STORE_WRITE), CALLER)


def docker_daemon() -> str:
    """
    Returns:
        Why docker does not work here. What `docker info` says holds the
        address of the daemon, which may be private, so it is not repeated.
    """
    why = broken(("docker", "info"), CALLER)
    return "docker reaches no daemon, `docker info` says why" if why and shutil.which("docker", path=CALLER["PATH"]) else why


@contextlib.contextmanager
def gpg_home():
    """
    Yields:
        A new folder for the homes of gpg. It lies right below the temporary
        folder, since the path of the agent's socket may hold 107 characters,
        fewer than the folder of a test can take.
    """
    with tempfile.TemporaryDirectory(prefix="gpg-", ignore_cleanup_errors=True) as folder:
        yield Path(folder)


def gpg_key() -> str:
    with gpg_home() as folder:
        home = folder / "home"
        home.mkdir(mode=0o700)
        return broken(("gpg", *KEY), {"PATH": CALLER["PATH"], "HOME": str(folder), "GNUPGHOME": str(home)})


def bound_by_modes() -> str:
    """
    Returns:
        Why the mode of a folder binds nobody here, empty when this account
        cannot write into a folder of mode 0500.
    """
    with own_scratch() as scratch:
        closed = scratch / "closed"
        closed.mkdir(mode=0o500)
        try:
            (closed / "written").touch()
        except PermissionError:
            return ""
        return f"user {os.geteuid()} writes into a folder of mode 0500, as root does"


def configured_hooks() -> str:
    """
    Returns:
        Why git runs no hook its config names here. Git learned that long
        after 2.43, so a test that keeps such a hook from running proves
        nothing with an older one.
    """
    with own_scratch() as scratch:
        env, folder, ran = {**QUIET, "PATH": CALLER["PATH"], "HOME": str(scratch)}, scratch / "bare", scratch / "ran"
        hook = ("-c", f"hook.needs.command=touch {ran}", "-c", "hook.needs.event=pre-commit")
        why = broken(("git", "init", "--quiet", "--bare", str(folder)), env)
        why = why or broken(("git", f"--git-dir={folder}", *hook, "hook", "run", "--ignore-missing", "pre-commit"), env)
        return why if why or ran.exists() else "the one on PATH runs none, git 2.56 does"


def listed_children() -> str:
    return "" if Path(f"/proc/{os.getpid()}/task/{os.getpid()}/children").is_file() else "there is no such list, as on macOS"


def ssh_key() -> str:
    with own_scratch() as scratch:
        return broken(("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(scratch / "key")), CALLER)


def unanswered(host: str) -> str:
    """
    Args:
        host: Host name a test fetches from.

    Returns:
        Why no request reaches it, empty for any answer: a refusal and an
        untrusted certificate are for the test to judge, a handshake that
        something on the way cuts is no answer.
    """
    try:
        with urllib.request.urlopen(f"https://{host}/", timeout=ANSWER_S):
            return ""
    except urllib.error.HTTPError:
        return ""
    except urllib.error.URLError as error:
        return "" if isinstance(error.reason, ssl.SSLCertVerificationError) else f"it does not answer: {printed(str(error.reason))}"
    except (ValueError, http.client.InvalidURL):
        return "the address of the proxy is not readable"
    except (OSError, http.client.HTTPException) as error:
        return f"it does not answer: {printed(str(error))}"


def host_of(locked: dict) -> str:
    """
    Args:
        locked: The `locked` part of a node of flake.lock.

    Returns:
        The host nix fetches that input from.
    """
    return urlsplit(locked["url"]).hostname if "url" in locked else REGISTRIES[locked["type"]]


def flake_inputs() -> str:
    """
    Returns:
        Why nix cannot read the inputs flake.lock names: it does not work, or
        they are not on this machine and a host they come from does not answer.
    """
    if RUN.problem("nix"):
        return RUN.problem("nix")
    lock = ROOT / "flake.lock"
    expression = LOCKED_INPUTS.format(lock=lock)
    if not broken((*NIX, "eval", "--offline", "--impure", "--json", "--expr", expression), CALLER):
        return ""
    nodes = json.loads(lock.read_text(encoding="utf-8"))["nodes"].values()
    hosts = sorted({host_of(node["locked"]) for node in nodes if "locked" in node})
    return next((f"they are not on this machine, and {host}: {why}" for host in hosts if (why := RUN.problem(f"{NETWORK}{host}"))), "")


@functools.cache
def programs() -> dict:
    """
    Returns:
        The programs of rules/tools.yml with their settings, without the
        entries that run the `binary` of another one.
    """
    catalogue = yaml.safe_load((ROOT / "rules" / "tools.yml").read_text(encoding="utf-8"))
    return {name: settings for name, settings in catalogue.items() if "binary" not in settings}


def bundled_tools() -> dict:
    """
    Returns:
        The tools of tools.yml the flake pins and every test host carries:
        all of programs() but those marked `unbundled`, which come from PATH
        or not at all.
    """
    return {name: settings for name, settings in programs().items() if not settings.get("unbundled")}


@functools.cache
def checks() -> dict:
    """
    Returns:
        Need to the function that says why it does not work here, or an
        empty text; any host stands behind NETWORK as well.
    """
    found = {name: functools.partial(version_of, name) for name in (*programs(), *OTHER_TOOLS, "medusa")}
    found.update({"nix": nix_store, "docker": docker_daemon, "gpg": gpg_key, "ssh-keygen": ssh_key, "a user bound by file modes": bound_by_modes, CONFIG_HOOKS: configured_hooks, CHILDREN: listed_children, FLAKE_INPUTS: flake_inputs})
    return found


def checked(name: str) -> str:
    """
    Args:
        name: A need of checks(), or NETWORK and a host.

    Returns:
        Why it does not work here, empty when it does.

    Raises:
        LookupError: No check has that name.
    """
    if name.startswith(NETWORK):
        return unanswered(name.removeprefix(NETWORK))
    if name not in checks():
        raise LookupError(f"no check knows the need {name!r}")
    return checks()[name]()


class Run:
    def __init__(self):
        """
        Attributes:
            fails: True turns a missing need into a failure, as `--missing-need fail` asks.
            folder: Folder all xdist workers of this run share, None without workers.
            answers: Need to why it does not work here, as far as this process knows.
        """
        self.fails = False
        self.folder = None
        self.answers = {}

    def start(self, fails: bool, folder: Path | None) -> None:
        self.fails = fails
        self.folder = folder

    def problem(self, name: str) -> str:
        if name not in self.answers:
            self.answers[name] = checked(name) if self.folder is None else self.shared(name)
        return self.answers[name]

    def shared(self, name: str) -> str:
        """
        Args:
            name: A need of checked().

        Returns:
            Its answer from the file of this run, which the first worker that
            asks writes while the others wait.
        """
        with (self.folder / f"need-{re.sub(r'[^A-Za-z0-9.]+', '-', name)}.json").open("a+", encoding="utf-8") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            stream.seek(0)
            known = stream.read()
            if known:
                return json.loads(known)
            answer = checked(name)
            stream.write(json.dumps(answer))
            return answer


RUN = Run()
needs_flake = pytest.mark.needs("nix", FLAKE_INPUTS)


def lacking(name: str, why: str) -> None:
    """
    Args:
        name: What the running test needs.
        why: Why it does not work on this machine.

    Raises:
        pytest.skip.Exception: Missing needs are skipped, or CI goes without
            this one on purpose.
        pytest.fail.Exception: Any other need under `--missing-need fail`.
    """
    reason = f"needs {name}: {why}"
    if not RUN.fails:
        pytest.skip(reason)
    if name in OUTSIDE_CI:
        pytest.skip(f"{reason}; CI goes without it on purpose: {OUTSIDE_CI[name]}")
    pytest.fail(reason, pytrace=False)


def demand(*names: str) -> None:
    """
    Args:
        names: Needs of the running test; the first missing one ends it as
            lacking() says.
    """
    for name in names:
        why = RUN.problem(name)
        if why:
            lacking(name, why)


def demand_variable(name: str, meaning: str) -> str:
    """
    Args:
        name: Environment variable that has to name something for the test.
        meaning: What it names and what sets it.

    Returns:
        Its value; a test without it ends as lacking() says.
    """
    value = os.environ.get(name)
    if not value:
        lacking(name, f"it is not set, {meaning}")
    return value


def demand_blamed(code: int, stderr: str, path_value: str) -> None:
    """
    Args:
        code: Exit code of a run of `quality`.
        stderr: What that run wrote to its stderr.
        path_value: The PATH it looked for its tools on.

    Raises:
        pytest.skip.Exception: It stopped and names a tool this machine
            lacks, which ends the test as lacking() says. A tool that works,
            one the test hid or faked itself and one quality has to do without
            are left for the test to judge.
    """
    if code != STOPPED:
        return
    for name in bundled_tools():
        blamed = re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", stderr)
        if blamed and path_value.endswith(CALLER["PATH"]) and shutil.which(name, path=path_value) == shutil.which(name, path=CALLER["PATH"]):
            demand(name)
