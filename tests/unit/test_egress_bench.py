import json

from tests.egress import isolation_support
from tests.service.support import TEXT_JOB, Harness

HEADER = {"updated": "2026-11-01T00:00:00Z", "digest": "sha256:" + "ab" * 32}


def test_the_launcher_reads_the_bundle_of_the_egress_bench(tmp_path, monkeypatch):
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "manifest.json").write_text(json.dumps({"format": 1, "date": HEADER["updated"], "digest": HEADER["digest"]}), encoding="utf-8")
    (suite / "vulnerabilities.db").write_text("", encoding="utf-8")
    monkeypatch.setattr(isolation_support, "TEST_DB", suite)
    bench = isolation_support.Bench(tmp_path / "bench", "scan-image", "127.0.0.1", "runc")
    harness = Harness(tmp_path / "launcher")
    harness.config["database"] = bench.config["database"]
    harness.submit(1, TEXT_JOB)
    harness.run()
    assert harness.report(1)["database"] == HEADER
    assert [path.name for path in (bench.db / "bundle").iterdir() if path.stat().st_nlink > 1] == ["vulnerabilities.db"]
