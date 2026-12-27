import csv
import shutil
import sys
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from quality import QualityError, printable
from quality.adapters import (
    actionlint,
    astgrep,
    gitleaks,
    hadolint,
    jscpd,
    lizard,
    osvscanner,
    passledger,
    rg,
    ruff,
    scancode,
    semgrep,
    shellcheck,
    trivy,
)
from quality.adapters.base import (
    Bound,
    Skipped,
    all_files,
    capped,
    chunked,
    gap_rule,
    one_per_line,
    tagged,
    thread_environment,
)
from quality.adapters.builtin import run_builtin
from quality.adapters.memory import memory_budget, side_by_side, tool_need, tool_threads
from quality.adapters.unbundled import applies, executable, reads_repository, runnable
from quality.adapters.verdict import check_result
from quality.architecture import depcruise, importlinter
from quality.declared import ownruff
from quality.declared.conventions import switched
from quality.gate import code_hit
from quality.limit.board import BOARD
from quality.process import ToolTimeout, Unfinished, run
from quality.ruledata import BUILTIN, RuleData, gitignore_spec, require

REGISTRY = {
    "actionlint": actionlint,
    "ast-grep": astgrep,
    "gitleaks": gitleaks,
    "hadolint": hadolint,
    "jscpd": jscpd,
    "lizard": lizard,
    "osv-scanner": osvscanner,
    "own-ruff": ownruff,
    "passledger": passledger,
    "rg": rg,
    "ruff": ruff,
    "scancode": scancode,
    "semgrep": semgrep,
    "shellcheck": shellcheck,
    "trivy": trivy,
    "lint-imports": importlinter,
    "depcruise": depcruise,
}
PARSE_FAILURES = (ValueError, LookupError, TypeError, csv.Error)


@dataclass(frozen=True)
class Invocation:
    argv: list
    cwd: Path


def refuse_inside(found: str, tool: str, roots: list) -> None:
    """
    Args:
        found: Executable as shutil.which returned it.
        tool: Name for the error.
        roots: Directories of the target the executable must not live in.

    Raises:
        QualityError: The executable or its symlink target lies inside a root.
    """
    for candidate in (Path(found).absolute(), Path(found).resolve()):
        if any(candidate.is_relative_to(root) for root in roots):
            raise QualityError(f"tool {tool} resolves inside the target repository")


@dataclass(frozen=True, eq=False)
class Runtime:
    path_value: str
    env: dict
    empty_file: Path
    repo_root: Path
    verbose: bool
    resources: dict

    def settings(self, raw: dict) -> dict:
        """
        Args:
            raw: A tool's entry in tools.yml.

        Returns:
            The entry plus the values of this run: rules_dir, database (the
            bundle or None), work_dir, empty_json and threads (the --threads
            cap or None). The run's values win.
        """
        return {**raw, **self.resources}

    def resolve(self, tool: str) -> str:
        """
        Args:
            tool: Name of the executable.

        Returns:
            Absolute path of the executable.

        Raises:
            QualityError: The tool is missing or lives inside the target.
        """
        found = shutil.which(tool, path=self.path_value)
        if found is None:
            raise QualityError(f"missing tool: {tool}")
        refuse_inside(found, tool, [self.repo_root])
        return found

    def log(self, text: str) -> None:
        if self.verbose:
            sys.stderr.write(f"quality: {printable(text)}\n")


def selector(binding):
    """
    Args:
        binding: A rule bound to one tool.

    Returns:
        A test of path and kinds: the enforcer's `files` patterns when it names
        them, else the binding's kinds, `any` included.
    """
    patterns = binding.settings.get("files")
    if patterns is None:
        return lambda _path, path_kinds: binding.binds(path_kinds)
    spec = gitignore_spec(patterns)
    return lambda path, _path_kinds: spec.match_file(path)


def reads_by_name(binding, path: str) -> bool:
    """
    Args:
        binding: A rule bound to one tool.
        path: Path relative to the repository root.

    Returns:
        True only when the enforcer's `files` patterns match the path and
        the enforcer does not set `size_guard: false`.
    """
    settings = binding.settings
    guarded = settings.get("size_guard") is not False
    named = "files" in settings
    return guarded and named and selector(binding)(path, frozenset())


def bind_files(data: RuleData, bindings: list, kinds: dict, predicate) -> list:
    """
    Args:
        data: Rule data deciding which kinds of a file a binding sees.
        bindings: Rules bound to one tool.
        kinds: Path to every kind of the file.
        predicate: Selects the rules of this run.

    Returns:
        One Bound per binding with files: those its `files` patterns name, or
        those it binds by a kind the tool may see.
    """
    bound = []
    for binding in bindings:
        if predicate(binding.rule):
            selects = selector(binding)
            files = [
                path
                for path, path_kinds in kinds.items()
                if selects(path, data.visible_kinds(binding, path, path_kinds)) and not binding.rule.excludes(path)
            ]
            if files:
                bound.append(Bound(binding, files, {path: kinds[path] for path in files}))
    return bound


def whole_scope(snapshot, active: list) -> dict:
    """
    Args:
        snapshot: Snapshot a whole_snapshot tool reads.
        active: Its bindings the run selects.

    Returns:
        Path to kinds for the files those bindings can bind: none without an
        active binding, only the files their `files` patterns name when every
        one of them names patterns, else every file of the snapshot.
    """
    paths = snapshot.paths() if active else []
    if active and all(binding.settings.get("files") is not None for binding in active):
        tests = [selector(binding) for binding in active]
        paths = [path for path in paths if any(test(path, frozenset()) for test in tests)]
    snapshot.export(paths)
    return {path: snapshot.kinds_of(path) for path in paths}


def runner_of(adapter, runtime, settings: dict):
    known = adapter.recalled(runtime.settings(settings)) if hasattr(adapter, "recalled") else None
    return known or (adapter.bounded if hasattr(adapter, "bounded") else run)


class Collector:
    def __init__(self, data: RuleData, runtime: Runtime):
        self.data = data
        self.runtime = runtime

    def collect(self, snapshot, paths: list, predicate, tolerant: bool) -> tuple:
        """
        Args:
            snapshot: Snapshot holding the files.
            paths: Files to check; a whole_snapshot tool in tools.yml gets every file.
            predicate: Selects the rules of this run, less the conventions turned off.
            tolerant: True records a failing tool instead of aborting.

        Returns:
            All findings unfiltered and tagged with their tool, the skipped files and
            the failures. The snapshot's `ran` records per file the rules whose tool ran
            on it without failing or skipping it; its `tools`, the tools that ran without failing.
        """
        found = []
        failures = []
        candidates = self.bound_tools(snapshot, paths, switched(snapshot, self.data.rules, predicate))
        tools = runnable(candidates, self.data, self.runtime, snapshot)
        snapshot.export(self.opened(tools, snapshot))
        for (tool, bound), (hits, error) in zip(tools, self.run_all(tools, snapshot), strict=True):
            if error is not None:
                if not tolerant:
                    raise error
                failures.append(str(error))
            else:
                found += tagged(hits, tool)
                snapshot.tools.add(tool)
                record_ran(snapshot, bound, {item.path for item in hits if isinstance(item, Skipped)})
        hits = once_per_gap([item for item in found if not isinstance(item, Skipped)])
        return hits, [item for item in found if isinstance(item, Skipped)], failures + ownruff.failures_of(snapshot)

    def run_all(self, tools: list, snapshot) -> list:
        """
        Args:
            tools: Each tool bound for this run with its rules and their files.
            snapshot: Snapshot they run on, every file they open exported.

        Returns:
            Per tool, in their order, its findings and None, or no findings
            and its QualityError. The external tools run side by side while
            their memory estimates at the run's thread cap fit the budget
            measured now, after the snapshot export took its share of a tmpfs;
            the builtin rules run after them in the calling thread.
        """
        resources = self.runtime.resources
        external = [(tool, bound) for tool, bound in tools if tool != BUILTIN]
        need = {tool: tool_need(tool, self.data.tool(tool), tool_threads(resources["threads"], len(all_files(bound)))) for tool, bound in external}
        results = side_by_side(external, memory_budget(resources["memory_share"]), need.get, lambda tool, bound: self.attempt(tool, bound, snapshot))
        return [results[tool] if tool in results else self.attempt(tool, bound, snapshot) for tool, bound in tools]

    def attempt(self, tool: str, bound: list, snapshot) -> tuple:
        try:
            return self.run_tool(tool, bound, snapshot), None
        except QualityError as error:
            return [], error

    def opened(self, tools: list, snapshot) -> set:
        """
        Args:
            tools: Each tool bound for this run with its rules and their files.
            snapshot: Snapshot they run on.

        Returns:
            The files of the snapshot those tools may open on disk: each
            one's bound files and those its adapter's `opens` names, plus
            every file for a tool marked whole_snapshot and the config files
            it `loads` for any other tool of tools.yml.
        """
        files = set()
        for tool, bound in tools:
            files.update(all_files(bound))
            if tool in REGISTRY and hasattr(REGISTRY[tool], "opens"):
                files.update(REGISTRY[tool].opens(bound, snapshot))
            if tool in self.data.tools:
                settings = self.data.tools[tool]
                files.update(snapshot.paths() if settings.get("whole_snapshot") else require(settings, "loads", f"tools.yml {tool}"))
        return files

    def bound_tools(self, snapshot, paths: list, predicate) -> list:
        snapshot.export(paths)
        kinds = {path: snapshot.kinds_of(path) for path in paths}
        result = []
        for tool, bindings in self.data.bindings().items():
            scope = kinds
            if self.data.tools.get(tool, {}).get("whole_snapshot") or reads_repository(REGISTRY.get(tool)):
                scope = whole_scope(snapshot, [binding for binding in bindings if predicate(binding.rule)])
            bound = bind_files(self.data, bindings, scope, predicate)
            if bound and applies(REGISTRY.get(tool), bound, snapshot):
                result.append((tool, bound))
        return result

    def run_tool(self, tool: str, bound: list, snapshot) -> list:
        if tool == BUILTIN:
            return [hit for item in bound for hit in run_builtin(item, snapshot, self.runtime.resources)]
        if tool not in REGISTRY:
            raise QualityError(f"tool {tool} is allow-listed without an adapter")
        binary = self.runtime.resolve(executable(self.data, tool))
        settings = self.tool_settings(tool, snapshot)
        settings = {**settings, "threads": tool_threads(require(settings, "threads", "runtime"), len(all_files(bound)))}
        hits = []
        commands = REGISTRY[tool].commands(bound, settings, self.config_file(tool, settings))
        for command in commands:
            chunks = capped(chunked(command.files, self.data.limit("argv_max_bytes")), settings.get("files_per_command"))
            if len(chunks) > 1 and settings.get("single_command"):
                raise QualityError(f"{tool} must see its files in one command, over argv_max_bytes")
            for files in chunks:
                hits += self.run_chunk(tool, binary, replace(command, files=files), snapshot)
        return one_per_line(hits) if settings.get("reports_lines") else hits

    def tool_settings(self, tool: str, snapshot) -> dict:
        settings = self.runtime.settings(self.data.tool(tool))
        if hasattr(REGISTRY[tool], "declared"):
            return REGISTRY[tool].declared(settings, snapshot)
        return settings

    def config_file(self, tool: str, settings: dict) -> Path:
        """
        Args:
            tool: Tool name from tools.yml.
            settings: Its entry there.

        Returns:
            The file the tool reads instead of discovering one in the target:
            its `config` text from tools.yml, or the empty file without one.
        """
        text = settings.get("config")
        if text is None:
            return self.runtime.empty_file
        path = self.runtime.empty_file.with_name(f"{tool}.config")
        path.write_text(text, encoding="utf-8")
        return path

    def run_chunk(self, tool: str, binary: str, command, snapshot) -> list:
        """
        Args:
            tool: Tool name from tools.yml.
            binary: Its resolved executable.
            command: One chunk of the adapter's command.
            snapshot: Snapshot holding the files.

        Returns:
            The chunk's findings. A chunk past the tool's timeout runs again
            as two halves with the same timeout, down to single files, so a
            loaded host costs time but never findings; an adapter with
            `overdue` answers for a chunk whose process was killed instead.

        Raises:
            QualityError: A single file, or a tool that must see its files
                in one command, still runs past the timeout; the message
                names that file.
        """
        try:
            with BOARD.tool(tool, len(command.files)):
                return self.staged(tool, binary, command, snapshot)
        except Unfinished as error:
            if hasattr(REGISTRY[tool], "overdue"):
                return REGISTRY[tool].overdue(command, snapshot, error)
            if not isinstance(error, ToolTimeout):
                raise
            files = command.files
            if len(files) == 1:
                raise QualityError(f"{error} on {printable(files[0])}") from None
            if not files or self.data.tool(tool).get("single_command"):
                raise
            middle = len(files) // 2
            first = self.run_chunk(tool, binary, replace(command, files=files[:middle]), snapshot)
            return first + self.run_chunk(tool, binary, replace(command, files=files[middle:]), snapshot)

    def staged(self, tool: str, binary: str, command, snapshot) -> list:
        """
        Args:
            tool, binary, command, snapshot: As run_chunk takes them.

        Returns:
            The chunk's findings. An adapter with `operands` stages its input
            in a work directory, removed afterwards, and the tool runs there;
            one with `in_repository` runs on the work tree in its root.
        """
        adapter = REGISTRY[tool]
        if reads_repository(adapter):
            root = self.runtime.repo_root
            return self.execute(tool, Invocation([binary, *command.prefix, *adapter.in_repository(root)], root), command, snapshot)
        if not hasattr(adapter, "operands"):
            argv = [binary, *command.prefix, *command.files]
            return self.execute(tool, Invocation(argv, snapshot.root), command, snapshot)
        with tempfile.TemporaryDirectory(dir=snapshot.root.parent) as work:
            operands = adapter.operands(command, snapshot, Path(work))
            argv = [binary, *command.prefix, *operands]
            return self.execute(tool, Invocation(argv, Path(work)), command, snapshot)

    def execute(self, tool: str, invocation, command, snapshot) -> list:
        """
        Args:
            tool: Tool name from tools.yml.
            invocation: Arguments and working directory.
            command: The chunk the arguments carry.
            snapshot: Snapshot holding the files.

        Returns:
            The findings. An adapter with `unparsed` names files the tool could
            not parse, which get a finding each while the rest run once more.
            An adapter with `unread` also names the files the tool skipped. An
            adapter with `rescan` names files its first run could not read
            or decide on, which run once more with `rescan` set.
        """
        settings = self.data.tool(tool)
        threads = tool_threads(self.runtime.resources["threads"], len(all_files(command.bound)))
        adapter = REGISTRY[tool]
        result = runner_of(adapter, self.runtime, settings)(
            invocation.argv,
            str(invocation.cwd),
            {**self.runtime.env, **thread_environment(threads)},
            require(settings, "timeout", f"tools.yml {tool}"),
        )
        self.runtime.log(f"tool {tool}: exit {result.code}, files: {' '.join(command.files)}")
        gaps = adapter.unparsed(result, command, settings, snapshot) if hasattr(adapter, "unparsed") else []
        if gaps:
            return self.around(tool, command, gaps, snapshot)
        check_result(adapter, tool, result, settings, command)
        command = replace(command, log=result.stderr)
        try:
            hits = adapter.parse(result.stdout, command, snapshot)
        except PARSE_FAILURES:
            raise QualityError(f"{tool} produced output its adapter does not document") from None
        if hasattr(adapter, "unread"):
            snapshot.unread.update(adapter.unread(command, snapshot))
        first = hasattr(adapter, "rescan") and not command.rescan
        again = adapter.rescan(command, snapshot) if first else []
        if again:
            follow = replace(command, prefix=command.second or command.prefix, files=again, log=b"", rescan=True)
            hits += self.run_chunk(tool, invocation.argv[0], follow, snapshot)
        return hits

    def around(self, tool: str, command, gaps: list, snapshot) -> list:
        """
        Args:
            tool: Tool name from tools.yml.
            command: The chunk whose run failed on some of its files.
            gaps: Those files.
            snapshot: Snapshot holding the files.

        Returns:
            One file-level security.partial-scan finding per gap, plus the
            findings of a run over the remaining files.

        Raises:
            QualityError: No security.partial-scan binding covers a gap.
        """
        hits = []
        for path in gaps:
            rule = gap_rule(command, path)
            if rule is None:
                raise QualityError(f"{tool} could not parse a file, so it stays unchecked")
            hits.append(code_hit(rule, path, None, "lockfile could not be parsed", snapshot))
        rest = [path for path in command.files if path not in gaps]
        if not rest:
            return hits
        return hits + self.run_chunk(tool, self.runtime.resolve(executable(self.data, tool)), replace(command, files=rest), snapshot)


def once_per_gap(hits: list) -> list:
    seen = set()
    kept = []
    for hit in hits:
        key = (hit.rule.id, hit.path)
        if not hit.rule.file_gap() or key not in seen:
            kept.append(hit)
        if hit.rule.file_gap():
            seen.add(key)
    return kept


def record_ran(snapshot, bound: list, skipped: set) -> None:
    for item in bound:
        for path in item.files:
            if path not in skipped:
                snapshot.ran.setdefault(path, set()).add(item.binding.rule.id)
