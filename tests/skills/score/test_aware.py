from __future__ import annotations

import unittest

from tests.skills.score.support import SCORE, flags, run
from tests.skills.score.test_score import BASE, CLEAN, PASS, ScoreCase, row

MATCH = "feature/iam-profile-rbac:meta/lifecycle.yml"
NOTE = "meta/lifecycle.yml on feature/iam-profile-rbac"


class TestAwareFields(ScoreCase):
    def test_both_values_print_in_the_line_order_after_architecture(self):
        lines, code = self._score("--branch", "100", "--history", "100", "--message-block")
        self.assertEqual((lines.index("🌿 Branch: 100 %") - lines.index("🏛️ Architecture: 100 %"), lines.index("📜 History: 100 %") - lines.index("🌿 Branch: 100 %"), lines.index("🏆 Score: 93") - lines.index("📜 History: 100 %")), (1, 1, 1))
        self.assertEqual((lines[-1], code), (PASS, 0))

    def test_a_missing_flag_prints_a_dash_and_leaves_the_gate_unchanged(self):
        lines, code = self._score("--history", "100")
        self.assertEqual((row(lines, "🌿"), row(lines, "📜"), lines[-1], code), ("🌿 Branch: –", "📜 History: 100 %", PASS, 0))
        lines, code = self._score("--branch", "100")
        self.assertEqual((row(lines, "🌿"), row(lines, "📜"), lines[-1], code), ("🌿 Branch: 100 %", "📜 History: –", PASS, 0))

    def test_the_old_flags_print_the_old_block_plus_two_dashes(self):
        lines, code = self._score()
        self.assertEqual((lines, code), (CLEAN, 0))
        self.assertEqual([line for line in lines if line.endswith("–") and line[0] in "🌿📜"], ["🌿 Branch: –", "📜 History: –"])


class TestAwareGate(ScoreCase):
    def test_branch_35_with_a_match_exits_3_and_the_gate_line_names_it(self):
        lines, code = self._score("--branch", "35", "--branch-match", MATCH)
        self.assertEqual(code, 3)
        self.assertEqual(row(lines, "🌿"), "🌿 Branch: 35 % ¹")
        self.assertEqual(lines[-1], f"🚦 Gate: ⚠️ ask: branch 35 % < 80 ({NOTE})")
        self.assertEqual(lines[lines.index("---") + 1], f"¹ {NOTE}")

    def test_79_exits_3_and_80_passes_for_branch_and_history(self):
        for field in ("branch", "history"):
            with self.subTest(field=field, value="79"):
                lines, code = self._score(f"--{field}", "79")
                self.assertEqual((code, lines[-1]), (3, f"🚦 Gate: ⚠️ ask: {field} 79 % < 80"))
            with self.subTest(field=field, value="80"):
                self.assertEqual(self._score(f"--{field}", "80")[1], 0)

    def test_a_history_match_is_named_in_the_gate_and_the_note(self):
        lines, code = self._score("--history", "40", "--history-match", "ab12cd3 reverts the lock fix")
        self.assertEqual((code, lines[-1]), (3, "🚦 Gate: ⚠️ ask: history 40 % < 80 (ab12cd3 reverts the lock fix)"))
        self.assertIn("¹ ab12cd3 reverts the lock fix", lines)

    def test_a_low_value_adds_to_other_causes_and_never_hides_a_failed_fix(self):
        lines, code = self._score("--branch", "35", "--branch-match", MATCH, fix="85")
        self.assertEqual((code, lines[-1]), (1, f"🚦 Gate: ⚠️ ask: fix 85 % < 90, branch 35 % < 80 ({NOTE})"))

    def test_the_value_does_not_change_the_score(self):
        self.assertEqual(row(self._score("--branch", "10")[0], "🏆"), "🏆 Score: 93")

    def test_pr_table_carries_both_rows(self):
        done = run(SCORE, [*flags(BASE), "--branch", "100", "--pr-table"], self.tmp, self.env)
        self.assertEqual(done.returncode, 0)
        rows = [line.split(" | ")[:2] for line in done.stdout.splitlines()]
        self.assertIn(["| 🌿 Branch", "100 %"], rows)
        self.assertIn(["| 📜 History", "–"], rows)


class TestAwareUsage(ScoreCase):
    def test_bad_values_and_orphan_matches_exit_2(self):
        cases = (
            ("--branch", "101"), ("--branch", "x"), ("--history", "-1"), ("--branch-match", MATCH),
            ("--history-match", "ab12cd3 why"), ("--branch", "50", "--branch-match", "nocolon"),
            ("--branch", "50", "--branch-match", ":path"), ("--history", "50", "--history-match", "ab12cd3"),
            ("--branch", "50", "--branch-match", MATCH, "--note", "branch=again"),
        )
        for extra in cases:
            with self.subTest(extra=extra):
                done = self._run(*flags(BASE), *extra)
                self.assertEqual((done.returncode, done.stdout), (2, ""))
                self.assertIn("error:", done.stderr)


if __name__ == "__main__":
    unittest.main()
