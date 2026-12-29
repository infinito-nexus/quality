import fcntl
import os
import stat
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

from quality import QualityError
from quality.db import NETWORK_VARIABLES, open_bundle
from tests.integration.support import (
    OWN_FOLDER,
    RULES,
    TEST_CACHE,
    TEST_DB,
    Target,
    quality,
    tools,
)
from tests.unit import needs
from tests.unit.needs import NETWORK, demand

WRITE_BITS = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
RUN = os.environ.get("PYTEST_XDIST_TESTRUNUID")
RUN_STAMP = OWN_FOLDER / "cache.run"


def max_age_days() -> int:
    return yaml.safe_load((RULES / "limits.yml").read_text(encoding="utf-8"))["db_max_age_days"]


def fresh(root: Path) -> bool:
    try:
        open_bundle(root, max_age_days() - 1, datetime.now(timezone.utc))
    except QualityError:
        return False
    return True


def database_hosts() -> list:
    """
    Returns:
        The hosts `quality db update` fetches the databases of trivy and
        osv-scanner from: of trivy's places the first one that answers, the
        last one where none does.
    """
    catalogue = tools()
    places = [place.partition("/")[0] for place in catalogue["trivy"]["db_repositories"]]
    return [next((host for host in places if not needs.RUN.problem(f"{NETWORK}{host}")), places[-1]), urlsplit(catalogue["osv-scanner"]["offline_url"]).hostname]


def set_writable(root: Path, writable: bool) -> None:
    """
    Args:
        root: Bundle directory.
        writable: True restores owner write access before an update, False takes
            every write bit away.
    """
    if not root.exists():
        return
    for path in [root, *root.rglob("*")]:
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IWUSR if writable else mode & ~WRITE_BITS)


@pytest.fixture(scope="session")
def vulnerability_database():
    TEST_CACHE.mkdir(exist_ok=True)
    with (OWN_FOLDER / "cache.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        decided = RUN is not None and RUN_STAMP.is_file() and RUN_STAMP.read_text(encoding="utf-8") == RUN
        if not decided and not fresh(TEST_DB):
            demand("trivy", *(f"{NETWORK}{host}" for host in database_hosts()))
            set_writable(TEST_DB, True)
            network = {name: os.environ[name] for name in NETWORK_VARIABLES if name in os.environ}
            result = quality(TEST_CACHE, "db", "update", "--db", str(TEST_DB), extra_env=network)
            assert result.returncode == 0, result.stderr
        set_writable(TEST_DB, False)
        if RUN is not None:
            RUN_STAMP.write_text(RUN, encoding="utf-8")
    return TEST_DB


@pytest.fixture
def target(tmp_path, request):
    deep = request.node.get_closest_marker("deep")
    if deep is None:
        return Target.create(tmp_path / "repo")
    request.getfixturevalue("vulnerability_database")
    created = Target.create(tmp_path / "repo", True)
    created.deep_tools = deep.args
    return created


@pytest.fixture(params=["staged", "base"])
def mode(request):
    return request.param
