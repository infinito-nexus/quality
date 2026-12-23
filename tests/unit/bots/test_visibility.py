import json
import subprocess

import pytest

from quality.bots import online
from quality.bots.catalogue import UNKNOWN_VISIBILITY
from quality.cli import main
from tests.unit.bots.support import (
    REPO,
    SLUG,
    catalogue,
    fake_github,
    repository_with,
    variant,
)
from tests.unit.bots.test_hosting import GITHUB_REMOTES, MISSING, repository

REVIEWER = ".coderabbit.yaml"


@pytest.mark.parametrize(
    "visibility, expected",
    [("public", (True, False)), ("private", (False, False)), (None, (False, True))],
    ids=["public", "private", "without-token"],
)
def test_the_visibility_github_reports_decides_which_bot_files_are_missing(tmp_path, monkeypatch, capsys, visibility, expected):
    repository(tmp_path, GITHUB_REMOTES[0])
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "app.py"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    connection = None
    if visibility is not None:
        github, _transport = fake_github(variant({f"GET {REPO}": repository_with(visibility=visibility)}))
        connection = online.Connection(github, online.remote_of(github, SLUG), catalogue())
    monkeypatch.setattr(online, "connect", lambda *_arguments: connection)
    main(["check", "--all", "--json", "--github", "--rule", MISSING])
    outcome = json.loads(capsys.readouterr().out)
    missing = REVIEWER in [finding["path"] for finding in outcome["findings"]]
    unknown = any(note.startswith(f"not_covered: {MISSING}") and UNKNOWN_VISIBILITY in note for note in outcome["notes"])
    assert (missing, unknown) == expected
