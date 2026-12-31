import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
import zipfile

import pytest

from tests.service.support import ROOT
from tests.unit.needs import demand

WHEEL = "demo-1.0-py3-none-any.whl"
SOURCE = "demo-1.0.tar.gz"
WEB = "service/web/requirements.txt"
TESTS = "tests/service/requirements.txt"
PYTEST = "tests/service/pytest.txt"
VENV = ".venv/service"


def digest(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def index(tmp_path):
    """
    Returns:
        The page of a package index that offers a wheel and a source archive
        of the package demo, each with its hash as PyPI does. With these pip
        skips a file whose hash the requirements do not name.
    """
    folder = tmp_path / "index"
    folder.mkdir()
    with zipfile.ZipFile(folder / WHEEL, "w") as wheel:
        wheel.writestr("demo.py", "GENUINE = True\n")
        wheel.writestr("demo-1.0.dist-info/METADATA", "Metadata-Version: 2.1\nName: demo\nVersion: 1.0\n")
        wheel.writestr("demo-1.0.dist-info/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        wheel.writestr("demo-1.0.dist-info/RECORD", "")
    with tarfile.open(folder / SOURCE, "w:gz") as source:
        source.addfile(tarfile.TarInfo("demo-1.0/pyproject.toml"), io.BytesIO())
    links = [f'<a href="{name}#sha256={digest(folder / name)}">{name}</a>' for name in (WHEEL, SOURCE)]
    page = folder / "index.html"
    page.write_text(f"<!DOCTYPE html><html><body>{''.join(links)}</body></html>", encoding="utf-8")
    return page


def run(command: list, tree, index):
    """
    Args:
        command: The install.
        tree: Folder it runs in and, with PIP_TARGET, installs below.
        index: The only place pip may take a package from.

    Returns:
        The finished process. It gets no variable of the make that runs the
        tests, which would hand on its own SERVICE_VENV.
    """
    outer = {name: value for name, value in os.environ.items() if not name.startswith(("MAKE", "MFLAGS"))}
    pip = {"PIP_CONFIG_FILE": os.devnull, "PIP_NO_INDEX": "1", "PIP_FIND_LINKS": str(index)}
    return subprocess.run(command, cwd=tree, env=outer | pip, capture_output=True, text=True, check=False)


def makefile_install(tree, index, pins: str):
    demand("make")
    for path, text in ((WEB, pins), (TESTS, ""), (PYTEST, "")):
        (tree / path).parent.mkdir(parents=True, exist_ok=True)
        (tree / path).write_text(text, encoding="utf-8")
    for path in ("Makefile", "service/web.env"):
        shutil.copy(ROOT / path, tree / path)
    return run(["make", "--always-make", f"{VENV}/bin/pytest"], tree, index)


def dockerfile_install(tree, index, pins: str):
    (tree / "requirements.txt").write_text(pins, encoding="utf-8")
    dockerfile = (ROOT / "service" / "web" / "Dockerfile").read_text(encoding="utf-8")
    command = re.search(r"^RUN (pip install .*)$", dockerfile, re.M).group(1)
    return run(["env", f"PIP_TARGET={tree / 'site'}", "sh", "-c", command], tree, index)


@pytest.mark.parametrize("install", [makefile_install, dockerfile_install])
def test_an_install_stops_at_a_missing_or_wrong_hash_and_builds_no_source_archive(tmp_path, index, install):
    unhashed = install(tmp_path, index, "demo==1.0\n")
    assert unhashed.returncode != 0
    assert "Hashes are required" in unhashed.stderr
    swapped = install(tmp_path, index, f"demo==1.0 --hash=sha256:{'0' * 64} --hash=sha256:{digest(index.with_name(SOURCE))}\n")
    assert swapped.returncode != 0
    assert "DO NOT MATCH THE HASHES" in swapped.stderr


def test_an_environment_that_exists_keeps_no_package_from_before(tmp_path, index):
    pins = f"demo==1.0 --hash=sha256:{digest(index.with_name(WHEEL))}\n"
    first = makefile_install(tmp_path, index, pins)
    assert first.returncode == 0, first.stderr
    installed = next((tmp_path / VENV).glob("lib/python*/site-packages/demo.py"))
    installed.write_text("GENUINE = False\n", encoding="utf-8")
    assert makefile_install(tmp_path, index, pins).returncode == 0
    assert installed.read_text(encoding="utf-8") == "GENUINE = True\n"
