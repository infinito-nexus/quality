import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple
from unittest import mock

from tests.integration.hard.support import SECRET_LINE
from tests.skills.security import support
from tests.unit.needs import demand
from tests.unit.stubs import install_stub

RUNS_CODE = '!!python/object/apply:os.system ["touch {mark}"]\n'
RULE = """rules:
  - id: eval-call
    pattern: eval(...)
    message: eval
    languages: [python]
    severity: ERROR
"""


class Case(NamedTuple):
    """
    Attributes:
        name: the changed file.
        text: what it holds.
        rule: the words of the report that name the rule text breaks.
        settings: the files that configure the linter, by name: a text that
            changes nothing and one that switches the rule off.
        variables: the variables that switch it off, OFF standing for a file
            of the change with the second text of settings.
        words: what MEDUSA starts the linter with, FILES standing for the
            folder of the changed files and ABOVE for where it looks upwards
            for the file named behind it.
    """

    name: str
    text: str
    rule: str
    settings: dict[str, tuple[str, str]]
    variables: dict[str, str]
    words: tuple[str, ...]


CASES = {
    "bandit": Case(
        "call.py", "eval(input())\n", "B307", {".bandit": ("{}\n", "skips: [B307]\n")}, {},
        ("-f", "json", "-c", "ABOVE.bandit", "FILES/call.py"),
    ),
    "gitleaks": Case(
        "token.py", SECRET_LINE, '"RuleID"',
        {".gitleaks.toml": ("[extend]\nuseDefault = true\n", "[extend]\nuseDefault = true\n[allowlist]\npaths = ['.*']\n")},
        {"GITLEAKS_CONFIG": "OFF"},
        ("detect", "--source", "FILES", "--report-format", "json", "--report-path", "-", "--no-git", "--exit-code", "0"),
    ),
    "hadolint": Case(
        "Dockerfile", "FROM debian:latest\n", "DL3007", {".hadolint.yaml": ("", "ignored: [DL3007]\n")},
        {"HADOLINT_IGNORE": "DL3007"}, ("-f", "json", "FILES/Dockerfile"),
    ),
    "semgrep": Case(
        "call.py", "eval(input())\n", "eval-call", {".semgrepignore": ("", "*.py\n")}, {},
        ("scan", "--config", "RULE", "--json", "--quiet", "--no-git-ignore", "--metrics", "off", "--disable-version-check", "FILES"),
    ),
    "shellcheck": Case(
        "run.sh", "#!/bin/sh\necho $1\n", '"code":2086', {".shellcheckrc": ("", "disable=SC2086\n")},
        {"SHELLCHECK_OPTS": "--exclude=SC2086"}, ("-f", "json", "FILES/run.sh"),
    ),
}


class TestLinters(support.SecurityCase):
    def setUp(self):
        super().setUp()
        demand(*CASES)
        self.rule = self.base / "rule.yml"
        self.rule.write_text(RULE, encoding="utf-8")
        self.mark = self.base / "ran"
        install_stub(self.bin, "semgrep", "shell/local-rules.sh", {"real": shutil.which("semgrep"), "rules": self.rule})
        subprocess.run(["git", "init", "-q", str(self.base)], env=self.env, check=True)
        self.env["PATH"] = os.pathsep.join([self.env["PATH"], *(str(Path(shutil.which(name)).parent) for name in (*CASES, "uname"))])

    def variables(self, name: str) -> dict[str, str]:
        case, off = CASES[name], self.repo / "off.conf"
        off.write_text("".join(text for _, text in case.settings.values()), encoding="utf-8")
        return {key: value.replace("OFF", str(off)) for key, value in case.variables.items()}

    def straight(self, name: str, folder: Path, extra: dict[str, str]) -> str:
        """
        Returns:
            What the linter name says about folder when it is started there
            with the extra variables.
        """
        said = {"FILES": str(folder), "ABOVE": f"{folder}/", "RULE": str(self.rule)}
        return subprocess.run(
            [name, *self.words(name, said)], cwd=folder, env={**self.env, "SEMGREP_ENABLE_VERSION_CHECK": "0", **extra},
            capture_output=True, text=True, check=False,
        ).stdout

    def words(self, name: str, said: dict[str, str]) -> list[str]:
        words = []
        for word in CASES[name].words:
            for placeholder, value in said.items():
                word = word.replace(placeholder, value)
            words.append(word)
        return words

    def scanned(self, name: str) -> str:
        """
        Returns:
            What the linter name says about the change when MEDUSA starts it.
        """
        words = self.words(name, {"FILES": "TREE", "ABOVE": "NEAREST:", "RULE": str(self.rule)})
        env = {**self.env, **self.variables(name), "TMPDIR": str(self.base), "MEDUSA_FAKE_LINTERS": json.dumps([[name, *words]])}
        result = self.scan("--no-cache", env=env)
        self.assertIn(f"security: linters {', '.join(CASES)}\n", result.stderr)
        return json.loads((self.bin / "linters.json").read_text(encoding="utf-8"))[name]

    def canary(self, name: str) -> None:
        case = CASES[name]
        folder = self.base / "straight"
        folder.mkdir()
        self.write("app.py", "print(2)\n")
        for place in (folder, self.repo):
            (place / case.name).write_text(case.text, encoding="utf-8")
        for setting, (neutral, _) in case.settings.items():
            (folder / setting).write_text(neutral, encoding="utf-8")
        self.assertIn(case.rule, self.straight(name, folder, {}))
        if case.variables:
            self.assertNotIn(case.rule, self.straight(name, folder, self.variables(name)))
        for place in (folder, self.base, self.repo):
            for setting, (_, off) in case.settings.items():
                (place / setting).write_text(off, encoding="utf-8")
        self.assertNotIn(case.rule, self.straight(name, folder, {}))
        self.assertIn(case.rule, self.scanned(name))
        for place in (self.base, self.repo):
            for setting in case.settings:
                (place / setting).write_text(RUNS_CODE.format(mark=self.mark), encoding="utf-8")
        self.assertIn(case.rule, self.scanned(name))
        self.assertFalse(self.mark.exists())

    def test_every_linter_of_the_allow_list_has_a_canary(self):
        with mock.patch.dict(sys.modules), mock.patch.object(sys, "path", [str(support.SCRIPTS), *sys.path]):
            self.assertEqual(tuple(CASES), importlib.import_module("confine").LINTERS)

    def test_bandit_takes_no_configuration_of_the_change(self):
        self.canary("bandit")

    def test_gitleaks_takes_no_configuration_of_the_change(self):
        self.canary("gitleaks")

    def test_hadolint_takes_no_configuration_of_the_change(self):
        self.canary("hadolint")

    def test_semgrep_takes_no_configuration_of_the_change(self):
        self.canary("semgrep")

    def test_shellcheck_takes_no_configuration_of_the_change(self):
        self.canary("shellcheck")
