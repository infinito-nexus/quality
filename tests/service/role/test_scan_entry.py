import os
import re
import subprocess

import pytest

from tests.service.support import ROOT, image_settings

DOCKERFILE = ROOT / "service" / "nix" / "Dockerfile"
ENTRY = re.compile(r"(printf '[^']+') > /image/bin/quality")
STAGE = re.compile(r"^FROM scratch AS scan\n(?P<lines>.*?)(?=^FROM )", re.MULTILINE | re.DOTALL)
MODULES = ("quality", "argparse", "yaml")
RECORD = "import pathlib\npathlib.Path(__file__).with_suffix('.ran').touch()\n"


def image_environment():
    """
    Returns:
        What the scan image sets, with the tool and the programs of this machine in place of the image's own.
    """
    stage = STAGE.search(DOCKERFILE.read_text(encoding="utf-8"))["lines"]
    return {**image_settings(stage), "PATH": os.environ["PATH"], "PYTHONPATH": str(ROOT / "src")}


@pytest.fixture
def submitted(tmp_path):
    folder = tmp_path / "submitted"
    folder.mkdir()
    for name in MODULES:
        (folder / f"{name}.py").write_text(RECORD, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    subprocess.run(["git", "-C", str(folder), "add", "."], check=True)
    return folder


@pytest.fixture
def entry(tmp_path):
    [command] = ENTRY.findall(DOCKERFILE.read_text(encoding="utf-8"))
    written = subprocess.run(["sh", "-c", command], capture_output=True, check=True).stdout
    path = tmp_path / "entry"
    path.write_bytes(written)
    path.chmod(0o755)
    return path


def ran(folder):
    return sorted(path.stem for path in folder.glob("*.ran"))


@pytest.mark.parametrize("arguments", [["--version"], ["check", "--all", "--json"]], ids=["version", "check"])
def test_the_scan_entry_imports_nothing_from_the_submitted_folder(submitted, entry, arguments):
    bare = {name: value for name, value in image_environment().items() if name != "PYTHONSAFEPATH"}
    done = subprocess.run([str(entry), *arguments], cwd=submitted, env=bare, capture_output=True, text=True, check=False)
    assert ran(submitted) == []
    assert arguments != ["--version"] or done.stdout.startswith("quality ")


@pytest.mark.parametrize("module", MODULES)
def test_every_python_of_the_scan_image_leaves_the_working_directory_out(submitted, module):
    subprocess.run(["python3", "-c", f"import {module}"], cwd=submitted, env=image_environment(), capture_output=True, check=False)
    assert ran(submitted) == []
