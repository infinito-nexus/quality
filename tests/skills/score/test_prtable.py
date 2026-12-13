from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

from tests.skills.score.support import (
    JOURNAL_NAME,
    LABELS,
    SCORE,
    Fixture,
    TempCase,
    flags,
    git_env,
    init_repo,
    run,
)
from tests.skills.score.test_labels import BASE, VARIANTS, LabelCase

MISSING = "-"


def cells(line: str) -> list[str]:
    return [item.strip() for item in line.strip().strip("|").split(" | ")]


def tables(text: str) -> list[list[list[str]]]:
    """Args:
        text: --pr-table output.

    Returns:
        Each markdown table of it as rows of cells, header and rule dropped.
    """
    found = []
    for part in text.split("\n\n"):
        lines = part.splitlines()
        if lines and lines[0].startswith("|"):
            found.append([cells(line) for line in lines[2:]])
    return found


class PrTableCase(TempCase):
    def score(self, cwd: Path, *args: str) -> subprocess.CompletedProcess:
        return run(SCORE, [*flags(BASE), "--pr-table", *args], cwd, self.env)

    def commit(self, repo: Path, subject: str, block: str) -> str:
        env = git_env(repo.parent)
        messages = [item for part in (subject, block) if part for item in ("-m", part)]
        subprocess.run(["git", "commit", "-q", "--allow-empty", *messages], cwd=repo, env=env, capture_output=True, check=True)
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=repo, env=env, capture_output=True, text=True, check=True).stdout.strip()


class TestOverallTable(PrTableCase):
    def test_one_row_per_block_line_with_its_meaning_and_the_gate_last(self):
        labels = json.loads(LABELS.read_text(encoding="utf-8"))
        meanings = {f"{item['emoji']} {item['label']}": item["meaning"] for group in labels.values() for item in group.values()}
        for values in VARIANTS:
            with self.subTest(values=values):
                plain = run(SCORE, flags({**BASE, **values}), self.tmp, self.env)
                done = run(SCORE, [*flags({**BASE, **values}), "--pr-table"], self.tmp, self.env)
                rows = tables(done.stdout)[0]
                block = [line for line in plain.stdout.splitlines()[1:] if line]
                self.assertEqual([f"{name}: {value}" for name, value, _ in rows], block)
                self.assertEqual([meaning for _, _, meaning in rows], [meanings[name] for name, _, _ in rows])
                self.assertEqual(rows[-1][0], "🚦 Gate")
                self.assertEqual(done.returncode, plain.returncode)

    def test_a_note_marks_its_value_and_follows_the_table(self):
        done = self.score(self.tmp, "--note", "legal=one dependency unchecked")
        values = {name: value for name, value, _ in tables(done.stdout)[0]}
        self.assertEqual(values["⚖️ Legal"], "100 % ¹")
        self.assertIn("\n\n¹ one dependency unchecked", done.stdout)

    def test_prints_the_table_and_writes_no_journal_row(self):
        done = self.score(self.tmp)
        self.assertEqual((done.returncode, len(tables(done.stdout))), (0, 1))
        self.assertFalse((self.council / JOURNAL_NAME).exists())


class TestCommitTable(PrTableCase):
    def test_each_commit_shows_the_values_of_its_last_block_or_a_dash(self):
        fixture = Fixture(self.tmp / "fixture")
        done = self.score(fixture.a, "--commits", f"{fixture.old}..{fixture.plain}")
        short = {sha: fixture.git(fixture.a, "rev-parse", "--short", sha) for sha in (fixture.new, fixture.estimated, fixture.malformed, fixture.plain)}
        rows = {row[0]: row[2:] for row in tables(done.stdout)[1]}
        self.assertEqual(rows[short[fixture.new]], ["92 %", "3 %", "100 %", MISSING, MISSING, MISSING, MISSING])
        self.assertEqual(rows[short[fixture.estimated]], ["90 %", "5 %", "~80 %", MISSING, MISSING, MISSING, MISSING])
        self.assertEqual(rows[short[fixture.malformed]], ["95 %", "2 %", MISSING, MISSING, MISSING, MISSING, MISSING])
        self.assertEqual(rows[short[fixture.plain]], [MISSING] * 7)
        self.assertEqual(len(rows), 5)

    def test_former_labels_legal_architecture_and_a_pipe_in_the_subject(self):
        repo = self.tmp / "repo"
        init_repo(repo, "main", "https://example.org/repo.git")
        first = self.commit(repo, "feat: a | b", "Metrics:\n🎯 Fix: 91 %\n💥 Break: 4 %\n💸 Cost: 90 %\n🛡️ Security: ~95 % ¹\n⚖️ Legal: 98 %\n🏛️ Architecture: 100 %\n🏆 Score: 80")
        second = self.commit(repo, "fix: c", "🎯 Fix: 99 %\n💥 Break: 1 %\n🏆 Score: 98")
        done = self.score(repo, "--commits", "HEAD~2..HEAD")
        self.assertEqual(tables(done.stdout)[1], [[first, "feat: a \\| b", "91 %", "4 %", "~95 %", "98 %", "100 %", MISSING, MISSING], [second, "fix: c", "99 %", "1 %", MISSING, MISSING, MISSING, MISSING, MISSING]])

    def test_one_commit_prints_the_overall_table_alone(self):
        repo = self.tmp / "repo"
        init_repo(repo, "main", "https://example.org/repo.git")
        self.commit(repo, "fix: c", "🎯 Fix: 99 %\n🏆 Score: 98")
        self.assertEqual(len(tables(self.score(repo, "--commits", "HEAD~1..HEAD").stdout)), 1)


class TestUsage(PrTableCase):
    def test_commits_without_pr_table_exits_2(self):
        done = run(SCORE, [*flags(BASE), "--commits", "HEAD~1..HEAD"], self.tmp, self.env)
        self.assertEqual((done.returncode, done.stdout), (2, ""))

    def test_an_unreadable_range_exits_2_or_4_with_one_stderr_line(self):
        for critical, code in (("0", 2), ("1", 4)):
            with self.subTest(critical=critical):
                done = run(SCORE, [*flags({**BASE, "critical": critical}), "--pr-table", "--commits", "nowhere..HEAD"], self.tmp, self.env)
                self.assertEqual((done.returncode, done.stdout), (code, ""))
                self.assertEqual(len(done.stderr.splitlines()), 1, done.stderr)


class TestMeaningLabels(LabelCase):
    def test_a_meaning_changed_in_a_temporary_label_file_shows_in_the_table(self):
        labels = json.loads(LABELS.read_text(encoding="utf-8"))
        labels["metrics"]["fix"]["meaning"] = "How sure we are"
        script = self.copy_skill(json.dumps(labels, ensure_ascii=False))
        rows = tables(self.score(script, *flags(BASE), "--pr-table").stdout)[0]
        self.assertEqual(rows[0], ["🎯 Fix", "95 %", "How sure we are"])


if __name__ == "__main__":
    unittest.main()
