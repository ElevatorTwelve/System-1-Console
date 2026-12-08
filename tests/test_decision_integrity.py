from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "vendor"))

from grid_games import MinesweeperGame
from players import Decision, SystemOnePlayer, decision_timeout, make_player
import players as players_mod
from run_episode import (error_cause, mines_pick_kind, mines_two_stage_decide,
                         run_chess, run_go, run_invaders, run_mines)


class ErrorPlayer:
    def decide(self, state_text, image, actions, descriptions, instruction):
        return Decision("", {}, 0.0, 0.01, error="HTTP 400: synthetic provider failure")


class FixedPlayer:
    def __init__(self, action):
        self.action = action

    def decide(self, state_text, image, actions, descriptions, instruction):
        return Decision(self.action, {}, 1.0, 0.01)


class ProviderErrorTests(unittest.TestCase):
    def test_chess_provider_error_is_not_an_illegal_move(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = run_chess({"white": ErrorPlayer(), "black": ErrorPlayer()},
                              {"white": "jev", "black": "jev"}, 1, 80, Path(tmp))
        self.assertEqual(trace["final"]["termination"], "provider_error")
        self.assertEqual(trace["final"]["invalid"], 0)
        self.assertIsNone(trace["final"]["winner"])

    def test_mines_provider_error_is_not_a_mine_death(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = run_mines(ErrorPlayer(), "jev", 1, 300, Path(tmp))
        self.assertEqual(trace["final"]["death_cause"], "provider_error")

    def test_model_pick_is_executed_verbatim_even_when_invalid(self):
        # A pick outside the legal list is the model's decision. The harness
        # flags it (valid_pick False) but does not swap in another move.
        with tempfile.TemporaryDirectory() as tmp:
            trace = run_chess({"white": FixedPlayer("z9z9"), "black": FixedPlayer("e7e5")},
                              {"white": "jev", "black": "jev"}, 1, 80, Path(tmp))
        self.assertEqual(trace["steps"][0]["action"], "z9z9")
        self.assertFalse(trace["steps"][0]["valid_pick"])
        self.assertTrue(trace["final"]["termination"].startswith("illegal_move"))


class SeededOpeningTests(unittest.TestCase):
    def test_chess_opening_moves_are_marked_and_not_decision_calls(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = run_chess({"white": FixedPlayer("e2e4"), "black": FixedPlayer("e7e5")},
                              {"white": "jev", "black": "jev"}, 7, 80, Path(tmp),
                              opening_plies=6)
        openings = [s for s in trace["steps"] if s["returned_model"] == "seeded-opening"]
        self.assertEqual(len(openings), 6)
        self.assertEqual(trace["final"]["opening_plies"], 6)
        self.assertEqual(trace["decision_calls"], len(trace["steps"]) - 6)

    def test_same_seed_gives_same_opening(self):
        traces = []
        for _ in range(2):
            with tempfile.TemporaryDirectory() as tmp:
                traces.append(run_chess({"white": ErrorPlayer(), "black": ErrorPlayer()},
                                        {"white": "jev", "black": "jev"}, 42, 80, Path(tmp),
                                        opening_plies=6))
        seq = [[s["action"] for s in t["steps"][:6]] for t in traces]
        self.assertEqual(seq[0], seq[1])


class TwoStageMinesTests(unittest.TestCase):
    def test_column_then_cell_both_come_from_the_model(self):
        game = MinesweeperGame(seed=3)
        seen = []

        class Scripted:
            def decide(self, state_text, image, actions, descriptions, instruction):
                seen.append(actions)
                return Decision("AD" if len(seen) == 1 else "AD16", {}, 1.0, 0.01)

        decision, col_record = mines_two_stage_decide(Scripted(), "jev", game, None, "baseline")
        self.assertEqual(len(seen[0]), 30)          # columns A-AD
        self.assertTrue(all(a.startswith("AD") for a in seen[1]))
        self.assertEqual(decision.action, "AD16")
        self.assertEqual(col_record["action"], "AD")

    def test_invalid_column_pick_is_returned_verbatim(self):
        game = MinesweeperGame(seed=3)
        decision, col_record = mines_two_stage_decide(FixedPlayer("ZZ"), "jev", game, None, "baseline")
        self.assertEqual(decision.action, "ZZ")
        self.assertFalse(col_record["valid_pick"])


class TimeoutPlayer:
    def decide(self, state_text, image, actions, descriptions, instruction):
        return Decision("", {}, 0.0, 10.0, error="TIMEOUT after 10s: synthetic")


class HardTimeoutTests(unittest.TestCase):
    def test_error_cause_split(self):
        self.assertEqual(error_cause("TIMEOUT after 10s: x"), "timeout")
        self.assertEqual(error_cause("HTTP 500: x"), "provider_error")

    def test_chess_timeout_loses_turn_not_the_game(self):
        # Both sides always time out: turns pass back and forth until
        # the ply limit. Nobody makes an illegal move, nobody forfeits.
        with tempfile.TemporaryDirectory() as tmp:
            trace = run_chess({"white": TimeoutPlayer(), "black": TimeoutPlayer()},
                              {"white": "jev", "black": "jev"}, 1, 20, Path(tmp))
        # Passing flips the same position back and forth, so the game
        # ends by the repetition draw rule before the ply limit.
        self.assertEqual(trace["final"]["termination"], "draw_rule")
        self.assertEqual(trace["final"]["invalid"], 0)
        self.assertGreater(trace["final"]["timeouts"], 0)
        self.assertIsNone(trace["final"]["winner"])

    def test_chess_timeout_in_check_forfeits(self):
        from chess_game import ChessEpisode
        # King's Gambit Declined line: Qh4+ checks, but g3/Ke2 exist.
        ep = ChessEpisode()
        for uci in ("e2e4", "e7e5", "f2f4", "d8h4"):
            ep.step(uci)
        self.assertTrue(ep.board.is_check())
        result = ep.pass_turn()
        self.assertEqual(result["termination"], "timeout_forfeit:white")
        self.assertEqual(result["winner"], "black")

    def test_go_timeout_is_a_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = run_go({"black": TimeoutPlayer(), "white": TimeoutPlayer()},
                           {"black": "jev", "white": "jev"}, 1, 9, 200, Path(tmp))
        self.assertEqual(trace["final"]["termination"], "two_passes")
        self.assertEqual(trace["final"]["timeouts"], 2)

    def test_mines_timeout_reveals_nothing_and_counts_the_turn(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = run_mines(TimeoutPlayer(), "jev", 1, 5, Path(tmp))
        self.assertEqual(trace["final"]["revealed"], 0)
        self.assertEqual(trace["final"]["timeouts"], 5)
        self.assertNotEqual(trace["final"]["death_cause"], "timeout")

    def test_invaders_timeout_ticks_the_world(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace = run_invaders(TimeoutPlayer(), "jev", 1, 600, Path(tmp))
        self.assertGreater(trace["final"]["ticks"], 0)
        self.assertGreater(trace["final"]["timeouts"], 0)
        self.assertNotEqual(trace["final"]["death_cause"], "timeout")

    def test_slow_successful_response_is_discarded_as_timeout(self):
        original = players_mod._post_json

        def slow(url, body, key="", timeout=10.0):
            import time as _t
            _t.sleep(0.3)
            return {"answers": {"action": {"choice": "a", "probabilities": {"a": 1.0}, "confidence": 1.0}}}

        players_mod._post_json = slow
        try:
            player = SystemOnePlayer("t", "http://example.invalid", "m", timeout_s=0.05)
            decision = player.decide("state", None, ["a", "b"], {"a": "A", "b": "B"}, "pick")
        finally:
            players_mod._post_json = original
        self.assertTrue(decision.error.startswith("TIMEOUT"))
        self.assertEqual(decision.action, "")

    def test_env_sets_default_budget(self):
        import os
        old = os.environ.get("DECISION_TIMEOUT_S")
        os.environ["DECISION_TIMEOUT_S"] = "3"
        try:
            self.assertEqual(decision_timeout(), 3.0)
            self.assertEqual(make_player("jev").timeout_s, 3.0)
        finally:
            if old is None:
                os.environ.pop("DECISION_TIMEOUT_S", None)
            else:
                os.environ["DECISION_TIMEOUT_S"] = old


class MinesPickKindTests(unittest.TestCase):
    def test_opening_and_invalid_labels(self):
        game = MinesweeperGame(seed=3)
        self.assertEqual(mines_pick_kind(game, "P8"), "opening")
        self.assertEqual(mines_pick_kind(game, "nope"), "invalid_pick")
        self.assertEqual(mines_pick_kind(game, "ZZ99"), "invalid_pick")

    def test_forced_safe_after_zero_reveal(self):
        game = MinesweeperGame(seed=3)
        game.step("A1")
        kinds = {mines_pick_kind(game, action) for action in game.legal_actions()[:60]}
        self.assertTrue(kinds <= {"forced_safe", "frontier_guess", "blind_guess", "known_mine_pick"})


if __name__ == "__main__":
    unittest.main()
