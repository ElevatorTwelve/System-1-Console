from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "vendor"))

from chess_game import ChessEpisode
from go_game import BLACK, EMPTY, WHITE, GoGame
from grid_games import MinesweeperGame, SnakeGame, col_label
from invaders_game import InvadersGame


class SnakeTests(unittest.TestCase):
    def test_self_collision_records_fatal_head(self):
        game = SnakeGame(seed=1)
        game.snake = [(5, 5), (5, 6), (6, 6), (6, 5), (7, 5)]
        game.direction = "right"
        result = game.step("right")
        self.assertEqual(result["death_cause"], "self")
        self.assertEqual(result["fatal_head"], [6, 5])

    def test_wall_death(self):
        game = SnakeGame(width=4, height=4, seed=1)
        game.snake = [(3, 1), (2, 1), (1, 1)]
        game.direction = "right"
        result = game.step("right")
        self.assertFalse(result["alive"])
        self.assertEqual(result["death_cause"], "wall")

    def test_repeated_state_is_loop_detected(self):
        game = SnakeGame(seed=1, max_no_food_steps=100)
        game.food = (0, 0)
        game.state_history = {game._state_key()}
        result = None
        for action in ["down", "left", "up", "right", "down"]:
            result = game.step(action)
        self.assertEqual(result["death_cause"], "loop_detected")
        self.assertFalse(result["alive"])

    def test_no_food_limit_ends_and_caps_survival_score(self):
        game = SnakeGame(seed=1, max_no_food_steps=3)
        game.food = (0, 0)
        game.state_history.clear()
        game.step("right")
        game.step("right")
        result = game.step("right")
        self.assertEqual(result["death_cause"], "no_progress")
        self.assertEqual(result["score"], 3)

    def test_food_grows(self):
        game = SnakeGame(seed=1)
        game.food = (game.snake[0][0] + 1, game.snake[0][1])
        before = len(game.snake)
        result = game.step("right")
        self.assertEqual(result["length"], before + 1)
        self.assertEqual(result["foods"], 1)


class MinesweeperTests(unittest.TestCase):
    def test_default_grid_is_30_by_16(self):
        game = MinesweeperGame(seed=3)
        self.assertEqual((game.width, game.height, game.mines), (30, 16, 75))

    def test_column_labels_beyond_z_round_trip(self):
        self.assertEqual(col_label(0), "A")
        self.assertEqual(col_label(25), "Z")
        self.assertEqual(col_label(26), "AA")
        self.assertEqual(col_label(29), "AD")
        self.assertEqual(MinesweeperGame.parse("AD16"), (29, 15))
        self.assertEqual(MinesweeperGame.parse("A1"), (0, 0))
        self.assertIsNone(MinesweeperGame.parse("16AD"))
        actions = MinesweeperGame(seed=3).legal_actions()
        self.assertEqual(len(actions), 30 * 16)
        self.assertIn("AD16", actions)

    def test_default_render_fits_provider_image_limits(self):
        img = MinesweeperGame(seed=3).render()
        self.assertEqual(img.size, (1234, 674))

    def test_first_click_safe_and_mine_death(self):
        game = MinesweeperGame(seed=3)
        result = game.step("E5")
        self.assertTrue(result["alive"])
        mine = next(iter(game.mine_set))
        action = f"{col_label(mine[0])}{mine[1] + 1}"
        result = game.step(action)
        self.assertFalse(result["alive"])
        self.assertEqual(result["death_cause"], "mine")


class GoTests(unittest.TestCase):
    def test_capture_corner_stone(self):
        game = GoGame(size=9)
        game.board[0][0] = WHITE
        game.board[0][1] = BLACK
        game.turn = BLACK
        result = game.step("A8")
        self.assertEqual(result["event"], "capture")
        self.assertEqual(game.board[0][0], EMPTY)
        self.assertEqual(game.captures[BLACK], 1)

    def test_suicide_illegal(self):
        game = GoGame(size=9)
        game.board[0][1] = BLACK
        game.board[1][0] = BLACK
        game.turn = WHITE
        result = game.step("A9")
        self.assertTrue(result["termination"].startswith("illegal_move"))

    def test_two_passes_score_with_komi(self):
        game = GoGame(size=9)
        game.step("pass")
        result = game.step("pass")
        self.assertTrue(game.done)
        self.assertEqual(result["winner"], "white")
        self.assertEqual(result["white_score"], 6.5)


class ChessTests(unittest.TestCase):
    def test_start_legal_moves(self):
        episode = ChessEpisode()
        self.assertEqual(len(episode.legal_actions()), 20)

    def test_scholars_mate(self):
        episode = ChessEpisode()
        for uci in ["e2e4", "e7e5", "f1c4", "b8c6", "d1h5", "g8f6", "h5f7"]:
            result = episode.step(uci)
        self.assertTrue(episode.done)
        self.assertEqual(result["winner"], "white")


class InvadersTests(unittest.TestCase):
    def test_actions_are_the_four_exclusive_picks(self):
        self.assertEqual(InvadersGame(seed=1).legal_actions(), ["left", "right", "fire", "stay"])

    def test_fire_while_bullet_flying_is_wasted(self):
        game = InvadersGame(seed=1)
        game.ship_bullet = (game.ship_x, game.ship_y - 3)
        result = game.step("fire")
        self.assertTrue(result["wasted_fire"])
        self.assertEqual(result["wasted_fires"], 1)

    def test_alien_bullet_on_ship_kills_with_greedy_tag(self):
        game = InvadersGame(seed=1)
        game.alien_bullets = [(game.ship_x, game.ship_y - 1)]
        result = game.step("fire")
        self.assertFalse(result["alive"])
        self.assertEqual(result["death_cause"], "shot_while_firing")

    def test_seed_varies_formation(self):
        shapes = set()
        for seed in range(1, 9):
            g = InvadersGame(seed=seed)
            shapes.add((len(g.aliens), g.direction, min(a.x for a in g.aliens),
                        tuple(sorted({a.kind for a in g.aliens}))))
        self.assertGreater(len(shapes), 3)

    def test_same_seed_same_game_for_fixed_policy(self):
        finals = []
        for _ in range(2):
            g = InvadersGame(seed=5)
            while not g.done:
                g.step("stay")
            finals.append(g.final())
        self.assertEqual(finals[0]["ticks"], finals[1]["ticks"])
        self.assertEqual(finals[0]["death_cause"], finals[1]["death_cause"])

    def test_render_and_text_state(self):
        g = InvadersGame(seed=2)
        self.assertEqual(g.render().size, (24 * 28, 18 * 28))
        self.assertIn("H=ship", g.text_state())


if __name__ == "__main__":
    unittest.main()
