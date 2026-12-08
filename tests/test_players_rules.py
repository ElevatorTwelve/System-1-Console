from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "vendor"))

from players import make_player
from run_episode import GAME_RULES, presented_instruction


class RuleInstructionTests(unittest.TestCase):
    def test_every_game_has_goal_boundaries_and_how_to_play(self):
        for game, rules in GAME_RULES.items():
            with self.subTest(game=game):
                self.assertIn("GOAL:", rules)
                self.assertIn("HOW TO PLAY:", rules)
                self.assertIn("BOUNDARIES:", rules)

    def test_baseline_and_optimized_both_include_rules(self):
        baseline = presented_instruction("microsoft", "baseline", "minesweeper", "Choose one cell.")
        optimized = presented_instruction("microsoft", "optimized", "minesweeper", "Choose one cell.")
        self.assertIn("eight neighbours", baseline)
        self.assertIn("eight neighbours", optimized)
        self.assertIn("CURRENT DECISION:", baseline)
        self.assertIn("STRATEGY:", optimized)

    def test_thx_endpoint_accepts_base_or_full_systemone_url(self):
        with patch.dict(os.environ, {"THX02_BASE_URL": "http://127.0.0.1:18200/v1/systemone", "THX_API_KEY": "test"}):
            self.assertEqual(make_player("thx-direct").endpoint, "http://127.0.0.1:18200/v1/systemone")
        with patch.dict(os.environ, {"THX02_BASE_URL": "http://127.0.0.1:18200", "THX_API_KEY": "test"}):
            self.assertEqual(make_player("thx-direct").endpoint, "http://127.0.0.1:18200/v1/systemone")



class V3ProfileTests(unittest.TestCase):
    def test_reverted_cell_matches_baseline_instruction(self):
        base = presented_instruction("jev", "baseline", "invaders", "Pick.")
        opt = presented_instruction("jev", "optimized", "invaders", "Pick.")
        self.assertEqual(base, opt)

    def test_kept_cell_has_strategy(self):
        opt = presented_instruction("jev", "optimized", "snake", "Pick.")
        self.assertIn("STRATEGY:", opt)

    def test_default_timeout_is_seven_seconds(self):
        from players import DEFAULT_TIMEOUT_S
        self.assertEqual(DEFAULT_TIMEOUT_S, 7.0)

if __name__ == "__main__":
    unittest.main()
