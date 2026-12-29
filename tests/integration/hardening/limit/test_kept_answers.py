import json

import pytest

from quality.legal import recall
from tests.integration.hardening.limit.support import environment, finished
from tests.integration.support import edit_yaml, launcher_argv, path_with, rules_copy
from tests.unit.needs import STEADY_YEAR, lacking
from tests.unit.stubs import install_stub

ORIGIN = "legal.foreign-origin"
SECONDS = 6
MIT = "MIT License\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software\n"
FILES = {"LICENSE": MIT, "a.py": "GPL\n", "b.py": "y = 1\n", "c.py": "GPL\n\n", "z.py": "HELD\n"}


@pytest.fixture
def scanner(tmp_path):
    root = tmp_path / "scanner"
    install_stub(root / "bin", "scancode", "python/scancode.py", {"log": root / "log", "errors": "", "exit": 0, "held": ""})
    index = root / "lib" / "python3.14" / "site-packages" / recall.RULE_INDEX
    index.parent.mkdir(parents=True)
    index.write_bytes(b"rules")
    return root


def test_the_check_after_a_stopped_first_scan_reads_only_the_rest(target, tmp_path, scanner):
    if recall.year() is None:
        lacking(STEADY_YEAR, "it turns within a day")
    for name, text in FILES.items():
        target.write(name, text)
    target.commit()
    rules = rules_copy(tmp_path / "rules", True)
    edit_yaml(rules / "tools.yml", lambda tools: tools["scancode"].update(part_files=2))
    argv = launcher_argv("check", "--all", "--json", "--check-seconds", str(SECONDS), "--rules", str(rules), "--rule", ORIGIN)
    env = {**environment(tmp_path / "tmp", path_with(scanner / "bin")), "XDG_CACHE_HOME": str(tmp_path / "cache")}
    stopped = finished(argv, target, env)
    assert stopped.returncode == 2, stopped.stderr
    assert [entry["tool"] for entry in json.loads(stopped.stdout)["stopped"]["open"]] == ["scancode"]
    before = scans(scanner)
    (scanner / "bin" / "scancode.stub" / "held").unlink()
    done = finished(argv, target, env)
    assert done.returncode == 1, done.stderr
    assert [hit["path"] for hit in json.loads(done.stdout)["findings"]] == ["a.py", "c.py"]
    assert [before, scans(scanner)[len(before) :]] == [[2, 2], [1]]


def scans(scanner) -> list:
    return [len(json.loads(line)["names"]) for line in (scanner / "log").read_text(encoding="utf-8").splitlines()]
