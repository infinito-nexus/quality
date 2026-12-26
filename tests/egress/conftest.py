import json
import os

import pytest

from tests.egress.isolation_support import build_images, stack_launcher_stopped
from tests.egress.support import docker, peer, remove_labelled
from tests.integration import conftest as integration
from tests.unit.needs import demand, demand_variable, lacking

RUNTIMES = "EGRESS_RUNTIMES"
vulnerability_database = integration.vulnerability_database


def selected_runtimes() -> list:
    return os.environ.get(RUNTIMES, "").split()


def pytest_generate_tests(metafunc):
    if "runtime" in metafunc.fixturenames and selected_runtimes():
        metafunc.parametrize("runtime", selected_runtimes(), scope="module")


@pytest.fixture(scope="session")
def runtime():
    demand_variable(RUNTIMES, 'it names the container runtimes the egress tests run under, such as "runc sysbox-runc"')
    pytest.fail(f"{RUNTIMES} is set and names no runtime")


@pytest.fixture(scope="session", autouse=True)
def offered_runtimes(request):
    if not selected_runtimes():
        request.getfixturevalue("runtime")
    demand("docker")
    offered = json.loads(docker("info", "--format", "{{json .Runtimes}}"))
    missing = [runtime for runtime in selected_runtimes() if runtime not in offered]
    if missing:
        reason = f"{RUNTIMES} names {missing}, which docker info does not offer; it offers {sorted(offered)}"
        pytest.exit(reason, returncode=pytest.ExitCode.USAGE_ERROR)


@pytest.fixture(scope="session", autouse=True)
def labelled_containers(offered_runtimes):
    remove_labelled()
    yield
    remove_labelled()


@pytest.fixture(scope="module")
def quiet_stack():
    with stack_launcher_stopped():
        yield


@pytest.fixture(scope="module")
def pair(tmp_path_factory):
    return build_images(tmp_path_factory.mktemp("images"))


@pytest.fixture(scope="session")
def internet_reachable():
    return json.loads(peer("direct", "example.org:443", network="bridge")) == ["connected"]


@pytest.fixture
def internet(internet_reachable, request):
    if not internet_reachable:
        lacking("the internet inside a container", f"[internet] {request.node.nodeid}: example.org:443 is not reachable on the default bridge")
