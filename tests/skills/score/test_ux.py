from __future__ import annotations

import unittest

from tests.skills.score.support import flags
from tests.skills.score.test_score import BASE, CLEAN, PASS, ScoreCase, row


class TestUxField(ScoreCase):
    def test_a_value_prints_and_multiplies_into_the_score(self):
        lines, code = self._score("--ux", "90", "--message-block")
        self.assertEqual((row(lines, "✨"), row(lines, "🏆"), code), ("✨ UX: 90 %", "🏆 Score: 84", 3))
        self.assertEqual(lines[-1], "🚦 Gate: ⚠️ ask: ux 90 % < 100")

    def test_a_value_sits_between_architecture_and_branch(self):
        lines, _ = self._score("--ux", "100")
        self.assertEqual(lines.index("✨ UX: 100 %") - lines.index("🏛️ Architecture: 100 %"), 1)
        self.assertEqual(lines.index("🌿 Branch: –") - lines.index("✨ UX: 100 %"), 1)

    def test_an_estimate_prints_with_a_tilde(self):
        lines, code = self._score("--ux", "~90")
        self.assertEqual((row(lines, "✨"), lines[-1], code), ("✨ UX: ~90 %", "🚦 Gate: ⚠️ ask: ux ~90 % < 100", 3))

    def test_100_passes_and_leaves_the_score_of_the_block_without_it(self):
        lines, code = self._score("--ux", "100")
        self.assertEqual((row(lines, "🏆"), lines[-1], code), ("🏆 Score: 93", PASS, 0))

    def test_a_missing_flag_prints_a_dash_and_changes_nothing(self):
        lines, code = self._score()
        self.assertEqual((lines, code), (CLEAN, 0))

    def test_a_value_outside_the_range_exits_2(self):
        done = self._run(*flags(BASE), "--ux", "101")
        self.assertEqual((done.returncode, done.stdout), (2, ""))


if __name__ == "__main__":
    unittest.main()
