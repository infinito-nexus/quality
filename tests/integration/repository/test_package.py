import ast
import importlib
import importlib.metadata
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

from tests.distribution.support import SYSTEM, copy_of, nix_eval
from tests.integration.support import (
    DEEP_TOOLS,
    ROOT,
    TEST_DB,
    catalogue,
    git,
    pending_tools,
    report,
)
from tests.unit.needs import demand_blamed, lacking, needs_flake

SERVICE_PATHS = ("service/web/", "ansible/roles/web-app-cst-quality-check/")
REQUIREMENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
SEPARATORS = re.compile(r"[-_.]+")
SHARED_WORKFLOW = Path(".github/workflows/quality.yml")
SCAN_IMAGE = "service/nix/Dockerfile"
LAUNCHER = """import sys
sys.path.insert(0, sys.argv.pop(1))
from quality.cli import main
sys.exit(main(sys.argv[1:]))
"""


def project() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def package_root(package: str, mapping: dict) -> Path:
    """
    Args:
        package: A dotted package name.
        mapping: tool.setuptools.package-dir of pyproject.toml.

    Returns:
        The directory setuptools builds the package from: the longest
        mapped prefix of the package, "" mapping the root, with the rest
        of the name as subdirectories.
    """
    prefix = max((key for key in mapping if key == "" or package == key or package.startswith(f"{key}.")), key=len)
    rest = package.removeprefix(prefix).lstrip(".")
    return ROOT / mapping[prefix] / rest.replace(".", "/")


def third_party_imports() -> set:
    """
    Returns:
        The top-level modules the shipped packages import that are neither
        in the standard library nor one of the shipped packages.
    """
    setuptools = project()["tool"]["setuptools"]
    shipped = set(setuptools["packages"])
    found = set()
    for package in shipped:
        for path in package_root(package, setuptools["package-dir"]).glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    found |= {alias.name.split(".")[0] for alias in node.names}
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    found.add(node.module.split(".")[0])
    return found - set(sys.stdlib_module_names) - {package.split(".")[0] for package in shipped}


def tracked_files() -> list:
    listing = git(ROOT, "ls-files", "-c", "-z").stdout
    return [name for name in listing.split("\0") if name]


def copy_of_this_repository(destination: Path) -> None:
    for name in tracked_files():
        source = ROOT / name
        if source.is_file():
            target_file = destination / name
            target_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target_file)


@pytest.fixture(scope="module")
def wheel(tmp_path_factory) -> Path:
    work = tmp_path_factory.mktemp("wheel")
    copy = work / "copy"
    copy_of_this_repository(copy)
    for path in SERVICE_PATHS:
        planted = copy / path / "planted.py"
        planted.parent.mkdir(parents=True, exist_ok=True)
        planted.write_text("x = 1\n", encoding="utf-8")
    dist = work / "dist"
    subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--no-isolation", "--outdir", dist, copy],
        check=True,
        capture_output=True,
    )
    return next(dist.glob("kvb_quality-*.whl"))


def run_wheel(wheel: Path, unpacked: Path, cwd: Path, *args: str) -> subprocess.CompletedProcess:
    """
    Args:
        wheel: The built wheel.
        unpacked: Folder to unpack it to.
        cwd: The repository `quality check --all` reads.
        args: Further arguments of that command.

    Returns:
        The run of the unpacked program, which finds no checkout around it.
    """
    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(unpacked)
    return run_program(unpacked, cwd, *args)


def run_program(package: Path, cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-I", "-B", "-c", LAUNCHER, str(package), "check", "--all", *args],
        cwd=cwd,
        env={"PATH": os.environ["PATH"], "TMPDIR": tempfile.gettempdir()},
        capture_output=True,
        text=True,
        check=False,
    )


def test_wheel_judges_callers_with_its_packaged_workflow(wheel, target, tmp_path):
    rule = "coding.workflow-caller-rights"
    path = ".github/workflows/ci.yml"
    asked = next(job["permissions"] for job in yaml.safe_load((ROOT / SHARED_WORKFLOW).read_text(encoding="utf-8"))["jobs"].values())
    call = {"permissions": asked, "uses": f"infinito-nexus/quality/{SHARED_WORKFLOW}@main"}
    short = {"permissions": {}, "uses": call["uses"]}
    target.write(path, yaml.safe_dump({"on": "push", "jobs": {"enough": call, "short": short}}))
    target.commit()
    result = run_wheel(wheel, tmp_path / "unpacked", target.path, "--rule", rule)
    assert result.returncode == 1, result.stderr
    assert result.stdout.count(f"{rule} [") == 1
    assert "job short gives too few rights: job " in result.stdout
    assert (tmp_path / "unpacked" / "quality" / "workflows" / SHARED_WORKFLOW.name).read_bytes() == (ROOT / SHARED_WORKFLOW).read_bytes()


def test_ort_evaluates_the_declared_license():
    declared = project()["project"]["license"]
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ort.yml").read_text(encoding="utf-8"))
    scanned = [job["env"]["PROJECT_LICENSE"] for job in workflow["jobs"].values() if "PROJECT_LICENSE" in job.get("env", {})]
    assert scanned == [declared]


def test_every_script_resolves_to_a_callable():
    scripts = project()["project"]["scripts"]
    assert scripts
    for target in scripts.values():
        module, function = target.split(":")
        assert callable(getattr(importlib.import_module(module), function))


def test_mirrors_list_the_right_project():
    remote, *packages = (ROOT / "MIRRORS").read_text(encoding="utf-8").splitlines()
    assert remote
    assert [urlsplit(url)[:3] for url in packages] == [("https", "pypi.org", f"/project/{project()['project']['name']}/")]


def canonical(name: str) -> str:
    """
    Args:
        name: A distribution name, as metadata or a requirement spells it.

    Returns:
        Its normalized form, under which PyYAML and pyyaml are one name.
    """
    return SEPARATORS.sub("-", name).lower()


def test_dependencies_are_exactly_the_third_party_imports_of_the_shipped_code():
    distributions = importlib.metadata.packages_distributions()
    imported = {canonical(distribution) for module in third_party_imports() for distribution in distributions[module]}
    declared = {canonical(REQUIREMENT_NAME.match(requirement).group(0)) for requirement in project()["project"]["dependencies"]}
    assert imported
    assert imported == declared


def test_distribution_names_match_across_case_and_separators_only():
    assert canonical("Zope.Interface") == canonical("zope_interface") == canonical("ZOPE-interface")
    assert canonical("zope-interface") != canonical("zopeinterface")


def test_a_package_resolves_through_its_longest_mapped_prefix():
    mapping = {"": "src", "pkg.data": "data"}
    assert package_root("pkg.data", mapping) == ROOT / "data"
    assert package_root("pkg.data.nested", mapping) == ROOT / "data" / "nested"
    assert package_root("pkg.database", mapping) == ROOT / "src" / "pkg" / "database"
    assert package_root("pkg", mapping) == ROOT / "src" / "pkg"


def test_every_package_under_src_ships():
    source = ROOT / "src"
    found = {".".join(path.parent.relative_to(source).parts) for path in source.rglob("__init__.py")}
    assert found - set(project()["tool"]["setuptools"]["packages"]) == set()


def test_package_excludes_service(wheel):
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        entry_points = next(name for name in names if name.endswith("entry_points.txt"))
        assert "quality = quality.cli:main" in archive.read(entry_points).decode()
    assert "quality/cli.py" in names
    assert "quality/rules/tools.yml" in names
    assert "quality/rules/semgrep/javascript.yml" in names
    assert "quality/rules/agents.md" in names
    assert [name for name in names if name.startswith("quality/workflows/")] == ["quality/workflows/quality.yml"]
    leaked = [name for name in names if "service" in name or "ansible" in name or "planted" in name]
    assert leaked == []


@needs_flake
def test_package_excludes_service_from_image(tmp_path):
    attribute = f"packages.{SYSTEM}.image.drvPath"
    image = nix_eval(ROOT, attribute)
    planted = copy_of(ROOT, tmp_path / "planted")
    for path in SERVICE_PATHS:
        (planted / path / "planted.py").write_text("x = 1\n", encoding="utf-8")
    assert nix_eval(planted, attribute) == image
    control = copy_of(ROOT, tmp_path / "control")
    (control / "src" / "quality" / "planted.py").write_text("x = 1\n", encoding="utf-8")
    assert nix_eval(control, attribute) != image
    source = Path(nix_eval(ROOT, f"packages.{SYSTEM}.default.src"))
    assert [path for path in source.rglob("*") if "service" in path.name or "ansible" in path.name] == []
    patterns = project()["tool"]["setuptools"]["package-data"]["quality.rules"]
    shipped = {path.relative_to(ROOT) for pattern in patterns for path in (ROOT / "rules").glob(pattern)}
    assert shipped
    assert [path for path in sorted(shipped) if not (source / path).is_file()] == []


@needs_flake
def test_the_flake_builds_from_the_shared_workflow_and_no_other():
    source = Path(nix_eval(ROOT, f"packages.{SYSTEM}.default.src"))
    assert [path.relative_to(source) for path in (source / ".github").rglob("*") if path.is_file()] == [SHARED_WORKFLOW]
    assert (source / SHARED_WORKFLOW).read_bytes() == (ROOT / SHARED_WORKFLOW).read_bytes()


def scan_image(folder: Path) -> Path:
    """
    Args:
        folder: Empty folder.

    Returns:
        The folder that holds what the last stage of the web app's scan image
        copies from the repository to /opt/quality.
    """
    stage = (ROOT / SCAN_IMAGE).read_text(encoding="utf-8").partition(" AS scan\n")[2].partition("\nFROM ")[0]
    allowed = (ROOT / f"{SCAN_IMAGE}.dockerignore").read_text(encoding="utf-8").splitlines()
    for name, place in re.findall(r"^COPY (\S+) /opt/quality/(\S+)$", stage, re.MULTILINE):
        assert f"!{name}" in allowed, name
        (folder / place).parent.mkdir(parents=True, exist_ok=True)
        (shutil.copytree if (ROOT / name).is_dir() else shutil.copyfile)(ROOT / name, folder / place)
    return folder


def test_the_scan_image_judges_callers_with_its_copy_of_the_workflow(target, tmp_path):
    rule = "coding.workflow-caller-rights"
    call = {"permissions": {}, "uses": f"infinito-nexus/quality/{SHARED_WORKFLOW}@main"}
    target.write(".github/workflows/ci.yml", yaml.safe_dump({"on": "push", "jobs": {"short": call}}))
    target.commit()
    result = run_program(scan_image(tmp_path / "opt") / "src", target.path, "--rule", rule)
    assert (result.returncode, result.stderr) == (1, "")
    assert result.stdout.count(f"{rule} [") == 1


@pytest.mark.deep
def test_wheel_runs_from_its_packaged_rules(wheel, target, tmp_path):
    target.write("a.py", "import os\n")
    target.write("app.js", "new Function(location.hash)();\n")
    target.commit()
    result = run_wheel(wheel, tmp_path / "unpacked", target.path, "--db", str(TEST_DB))
    demand_blamed(result.returncode, result.stderr, os.environ["PATH"])
    assert result.returncode == 1, result.stderr
    assert "coding.unused-import" in result.stdout
    assert "security.static-analysis" in result.stdout


@pytest.mark.deep
def test_all_on_this_repository(target):
    pending = pending_tools()
    if pending:
        lacking("an adapter for every rule", f"pending rules still wait for {', '.join(pending)}")
    copy_of_this_repository(target.path)
    target.commit()
    assert target.check("--all").returncode == 0


@pytest.mark.deep
def test_all_on_this_repository_reports_what_it_cannot_claim(target):
    copy_of_this_repository(target.path)
    target.commit()
    result = target.check("--all", "--json", "--verbose")
    document = report(result)
    pending = sorted(rule["id"] for rule in catalogue() if rule.get("pending"))
    assert document["findings"] == []
    assert [note for note in document["notes"] if note.startswith("parse incomplete:")] == []
    assert result.returncode == (2 if pending else 0)
    assert [entry for entry in document["ignored"] if entry["rule"] == "coding.dockerfile"] == []
    assert {"path": "service/dev/Dockerfile", "line": 2, "rule": "coding.dockerfile"} in (
        document["nocheck"]
    )
    assert sorted(document["incomplete"]) == pending
    assert "security.secret" not in pending
    assert "coding.dockerfile" not in pending
    for tool in ("gitleaks", "hadolint"):
        assert f"tool {tool}: exit 0" in result.stderr
    for tool in DEEP_TOOLS:
        assert f"tool {tool}:" in result.stderr
