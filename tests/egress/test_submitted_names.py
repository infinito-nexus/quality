import pytest

from tests.egress.isolation_support import Bench, file_job
from tests.egress.support import SCAN_IMAGE, STACK_PROXY

pytestmark = pytest.mark.usefixtures("vulnerability_database", "quiet_stack", "pair")
NAMES = ("ordinary.py", "quality.py", "argparse.py", "yaml.py")


def test_an_upload_named_like_a_module_is_scanned_as_data(tmp_path, runtime):
    with Bench(tmp_path / "bench", SCAN_IMAGE, STACK_PROXY, runtime) as bench:
        jobs = {name: bench.submit(file_job(name, "import os\n")) for name in NAMES}
        bench.run()
        reports = {name: bench.report(job) for name, job in jobs.items()}
    for name, report in reports.items():
        assert report["status"] == "done", (name, report)
        found = {(finding["rule"], finding["path"]) for finding in report["result"]["findings"]}
        assert ("coding.unused-import", name) in found, (name, found)
