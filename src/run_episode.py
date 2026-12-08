#!/usr/bin/env python3
"""Run closed-loop Snake, Minesweeper, and Chess decision episodes."""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import deque
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT
sys.path.insert(0, str(PROJECT / "src"))
sys.path.insert(0, str(PROJECT / "vendor"))

import chess  # noqa: E402
from PIL import Image  # noqa: E402
from local_config import load_dotenv  # noqa: E402
from chess_game import ChessEpisode  # noqa: E402
from go_game import BLACK, WHITE, GoGame  # noqa: E402
from grid_games import DIRS, MinesweeperGame, SnakeGame, col_label  # noqa: E402
from invaders_game import InvadersGame  # noqa: E402
from players import Decision, make_player  # noqa: E402


def save_frame(image: Image.Image, out: Path, step: int) -> str:
    name = f"frame_{step:04d}.png"
    image.save(out / name, format="PNG", optimize=True)
    return name


def write_outputs(out: Path, frames: list[Image.Image], trace: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    frame_names = [save_frame(frame, out, i) for i, frame in enumerate(frames)]
    if frames:
        frames[0].save(out / "episode.gif", save_all=True, append_images=frames[1:],
                       duration=550, loop=0, optimize=True)
        try:
            import cv2
            import numpy as np
            width, height = frames[0].size
            writer = cv2.VideoWriter(str(out / "episode.mp4"),
                                     cv2.VideoWriter_fourcc(*"mp4v"), 2, (width, height))
            if writer.isOpened():
                for frame in frames:
                    writer.write(cv2.cvtColor(np.asarray(frame.convert("RGB")), cv2.COLOR_RGB2BGR))
            writer.release()
        except Exception:
            pass
    (out / "episode.json").write_text(json.dumps(trace, indent=2) + "\n")
    replay = REPLAY_HTML.replace("__FRAMES__", json.dumps(frame_names))
    replay = replay.replace("__TRACE__", json.dumps(trace))
    replay = replay.replace("__TITLE__", f"{trace['game']} episode")
    (out / "replay.html").write_text(replay)


def heuristic_snake(game: SnakeGame) -> str:
    start = game.snake[0]
    blocked = set(game.snake[:-1])
    queue = deque([(start, None)])
    seen = {start}
    while queue:
        pos, first = queue.popleft()
        if pos == game.food:
            return first or game.direction
        for name in game.legal_actions() if pos == start else DIRS:
            dx, dy = DIRS[name]
            nxt = (pos[0] + dx, pos[1] + dy)
            if not (0 <= nxt[0] < game.width and 0 <= nxt[1] < game.height) or nxt in blocked or nxt in seen:
                continue
            seen.add(nxt)
            queue.append((nxt, first or name))
    for name in game.legal_actions():
        dx, dy = DIRS[name]
        nxt = (start[0] + dx, start[1] + dy)
        if 0 <= nxt[0] < game.width and 0 <= nxt[1] < game.height and nxt not in game.snake[:-1]:
            return name
    return game.direction


def mines_constraint_sets(game: MinesweeperGame):
    """Cells the revealed numbers prove safe or mined, using only public info."""
    safe: set[tuple[int, int]] = set()
    known_mines: set[tuple[int, int]] = set()
    frontier: set[tuple[int, int]] = set()
    numbered = []
    for y in range(game.height):
        for x in range(game.width):
            if (x, y) not in game.revealed:
                continue
            hidden = [p for p in game._adjacent((x, y)) if p not in game.revealed]
            frontier.update(hidden)
            if hidden:
                numbered.append(((x, y), game.count((x, y)), hidden))
    changed = True
    while changed:
        changed = False
        for _pos, count, hidden in numbered:
            unknown = [p for p in hidden if p not in safe and p not in known_mines]
            remaining = count - sum(p in known_mines for p in hidden)
            if not unknown:
                continue
            if remaining == 0:
                safe.update(unknown)
                changed = True
            elif remaining == len(unknown):
                known_mines.update(unknown)
                changed = True
    return safe, known_mines, frontier


def mines_pick_kind(game: MinesweeperGame, action: str) -> str:
    """Label a pick for reporting only. This never changes the pick."""
    pos = MinesweeperGame.parse(action)
    if pos is None or not (0 <= pos[0] < game.width and 0 <= pos[1] < game.height) or pos in game.revealed:
        return "invalid_pick"
    if not game.revealed:
        return "opening"
    safe, known_mines, frontier = mines_constraint_sets(game)
    if pos in known_mines:
        return "known_mine_pick"
    if pos in safe:
        return "forced_safe"
    if pos in frontier:
        return "frontier_guess"
    return "blind_guess"


def heuristic_mines(game: MinesweeperGame) -> str:
    if not game.revealed:
        return f"{col_label(game.width // 2)}{game.height // 2 + 1}"
    safe, _known, _frontier = mines_constraint_sets(game)
    risk: dict[tuple[int, int], float] = {}
    for y in range(game.height):
        for x in range(game.width):
            if (x, y) not in game.revealed:
                continue
            hidden = [p for p in game._adjacent((x, y)) if p not in game.revealed]
            if not hidden:
                continue
            count = game.count((x, y))
            if count:
                value = count / len(hidden)
                for pos in hidden:
                    risk[pos] = max(risk.get(pos, 0.0), value)
    legal = game.legal_actions()
    safe_actions = [a for a in legal if MinesweeperGame.parse(a) in safe]
    if safe_actions:
        return safe_actions[0]
    def key(action: str):
        pos = MinesweeperGame.parse(action)
        return (risk.get(pos, 0.25), action)
    return min(legal, key=key)


def heuristic_chess(episode: ChessEpisode) -> str:
    best = None
    best_score = -10**9
    side = 1 if episode.board.turn == chess.WHITE else -1
    for move in episode.legal_moves():
        board = episode.board.copy(stack=False)
        board.push(move)
        score = 0
        values = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
        for piece_type, value in values.items():
            score += value * len(board.pieces(piece_type, chess.WHITE))
            score -= value * len(board.pieces(piece_type, chess.BLACK))
        score *= side
        if board.is_checkmate():
            score += 1000
        elif board.is_check():
            score += 2
        if score > best_score:
            best, best_score = move, score
    return best.uci() if best else ""


GAME_RULES = {
    "snake": (
        "GAME: Snake. GOAL: eat as much food as possible and survive as long as possible. "
        "HOW TO PLAY: choose exactly one legal direction each turn. The snake moves one cell in that direction. "
        "Eating food grows the snake by one and spawns new food. BOUNDARIES: the board edge is a wall; reversing into "
        "the neck is illegal and not offered. Moving into a wall or your own body ends the game. In the board text and "
        "image, H is the head, B is body, and F is food. Score increases with food and survival steps."
    ),
    "minesweeper": (
        "GAME: Minesweeper on a board 30 columns wide and 16 rows high, with 75 hidden mines. GOAL: reveal every safe cell without revealing a mine. "
        "HOW TO PLAY: each turn has two picks. First pick the column that holds the cell you want, then pick the exact cell in that column. A revealed number tells exactly how many mines "
        "touch that cell among its eight neighbours (horizontal, vertical, and diagonal). A revealed dot/zero has no "
        "touching mines and may reveal neighbouring safe cells automatically. BOUNDARIES: # means hidden; the first "
        "click is guaranteed safe; choosing a mine ends the game immediately. Use all numbered constraints together: "
        "if a number's remaining hidden neighbours must all be mines, avoid them; if a number is already satisfied by "
        "known mines, its other hidden neighbours are safe. Coordinates are column letters A to AD (left to right: A-Z, then AA, AB, AC, AD), then row number 1-16."
    ),
    "chess": (
        "GAME: Chess. GOAL: checkmate the opposing king; if no mate is available, improve material and position while "
        "keeping your king safe. HOW TO PLAY: choose exactly one legal UCI move from the supplied list for the side to move. "
        "Pieces move and capture by normal chess rules; the engine list is authoritative for legality, including check, "
        "castling, en passant, and promotion. BOUNDARIES: only listed UCI moves are legal. Checkmate wins immediately; "
        "stalemate, repetition, the 75-move rule, and insufficient material draw. Board rows run from rank 8 at the top "
        "to rank 1 at the bottom; uppercase pieces are White."
    ),
    "invaders": (
        "GAME: Space Invaders on a 24 column by 18 row field. GOAL: destroy as many aliens as possible, clear waves, and "
        "survive. HOW TO PLAY: each tick choose exactly ONE action: left, right, fire, or stay. You cannot move and fire on "
        "the same tick. Only one of your bullets can be in flight; firing again while it flies wastes the tick. Your bullet "
        "rises 2 rows per tick, so aim where the alien will be when the bullet arrives, not where it is now. The alien block "
        "moves one column every 4 ticks and steps down at the edge. Alien bullets fall 1 row per tick; leave a column before "
        "a bullet arrives. BOUNDARIES: if an alien bullet reaches your ship you die; if the lowest alien reaches your row you "
        "die. Clearing every alien starts the next wave. Armored aliens (@) need 2 hits; shooter aliens (S) fire twice as often."
    ),
    "go": (
        "GAME: Go. GOAL: finish with more area (your stones plus territory you surround) than the opponent; White receives "
        "6.5 komi. HOW TO PLAY: on your turn place one stone on an empty listed intersection or pass. Adjacent stones of "
        "one colour form a group; empty adjacent points are liberties. A group with no liberties is captured and removed. "
        "BOUNDARIES: suicide is illegal, repeating an earlier whole-board position is illegal, and two consecutive passes "
        "end the game. Coordinates use letters A onward, skipping I, with rank numbers increasing upward from the bottom."
    ),
}


OPTIMIZED_GAME_NOTES = {
    "snake": "First avoid reverse, walls, and body. Preserve an escape route, then reduce distance to food.",
    "minesweeper": "Apply every numbered constraint. Prefer logically forced safe cells before any guess.",
    "chess": "Check checkmate, captures, checks, and hanging pieces before quiet development or material moves.",
    "go": "Count liberties first. Capture when possible, save groups in atari, then secure territory and influence.",
    "invaders": "Dodge first when a bullet is falling in your column. Otherwise line up under the lowest alien, lead the block movement, and fire only when no bullet is in flight.",
}


def effective_spec(spec: str, mode: str) -> str:
    if spec == "thx":
        return "thx-auto" if mode == "optimized" else "thx-direct"
    return spec


# V3 optimized profiles, chosen per model x game from V1/V2 evidence.
# "keep" cells use the V2 optimized treatment; "base" cells revert to
# baseline presentation (plain state, rules only) where V2 optimized
# materially hurt. Format json = structured board JSON (Microsoft).
_MODEL_NOTES = {
    "microsoft": "Be decisive when the evidence separates the options.",
    "clef-flash": "Focus on the visible capture and safety cues in the snapshot.",
    "clef-large": "Focus on the visible capture and safety cues in the snapshot.",
    "google": "Compare every legal action against the visible constraints before choosing.",
    "jev": "Use the state evidence before the option descriptions.",
}
_BASE = {"format": "plain", "strategy": False, "note": ""}
def _keep(spec: str, fmt: str = "plain") -> dict:
    return {"format": fmt, "strategy": True, "note": _MODEL_NOTES.get(spec, "")}
OPTIMIZED_PROFILES = {
    ("jev", "snake"): _keep("jev"), ("jev", "minesweeper"): _BASE,
    ("jev", "chess"): _keep("jev"), ("jev", "go"): _keep("jev"),
    ("jev", "invaders"): _BASE,
    ("microsoft", "snake"): _BASE, ("microsoft", "minesweeper"): _keep("microsoft", "json"),
    ("microsoft", "chess"): _BASE, ("microsoft", "go"): _keep("microsoft", "json"),
    ("microsoft", "invaders"): _BASE,
    ("google", "snake"): _keep("google"), ("google", "minesweeper"): _keep("google"),
    ("google", "chess"): _keep("google"), ("google", "go"): _keep("google"),
    ("google", "invaders"): _keep("google"),
    ("clef-flash", "snake"): _keep("clef-flash"), ("clef-flash", "minesweeper"): _keep("clef-flash"),
    ("clef-flash", "chess"): _keep("clef-flash"), ("clef-flash", "go"): _BASE,
    ("clef-flash", "invaders"): _keep("clef-flash"),
    ("clef-large", "snake"): _BASE, ("clef-large", "minesweeper"): _keep("clef-large"),
    ("clef-large", "chess"): _keep("clef-large"), ("clef-large", "go"): _keep("clef-large"),
    ("clef-large", "invaders"): _BASE,
}

def optimized_profile(spec: str, game: str) -> dict:
    if (spec, game) in OPTIMIZED_PROFILES:
        return OPTIMIZED_PROFILES[(spec, game)]
    fmt = "json" if spec in {"microsoft", "thx", "thx-direct", "thx-auto", "thx-tta4"} else "plain"
    return {"format": fmt, "strategy": True, "note": _MODEL_NOTES.get(spec, "")}


def presented_state(spec: str, mode: str, state: str, actions: list[str], game: str = "") -> str:
    if mode != "optimized" or optimized_profile(spec, game)["format"] != "json":
        return state
    return json.dumps({"board_text": state, "legal_actions": actions}, ensure_ascii=False)


def presented_instruction(spec: str, mode: str, game: str, instruction: str) -> str:
    rules = GAME_RULES[game]
    if mode != "optimized":
        return f"{rules}\nCURRENT DECISION: {instruction}"
    profile = optimized_profile(spec, game)
    if not profile["strategy"] and not profile["note"]:
        return f"{rules}\nCURRENT DECISION: {instruction}"
    strategy = f" STRATEGY: {OPTIMIZED_GAME_NOTES[game]}" if profile["strategy"] else ""
    return f"{rules}\nCURRENT DECISION: {instruction}{strategy} {profile['note']}".strip()


def decide(player, spec: str, state: str, image, actions: list[str], descriptions: dict[str, str], instruction: str, heuristic: str) -> Decision:
    if spec == "heuristic":
        return Decision(heuristic, {a: 1.0 if a == heuristic else 0.0 for a in actions}, 1.0, 0.0, returned_model="heuristic")
    return player.decide(state, image, actions, descriptions, instruction)


def error_cause(error: str) -> str:
    """Score cause for a failed decision call. Timeout is its own cause."""
    return "timeout" if error.startswith("TIMEOUT") else "provider_error"


def is_timeout(decision) -> bool:
    return bool(decision.error) and error_cause(decision.error) == "timeout"


def count_timeouts(steps: list[dict]) -> int:
    return sum(1 for s in steps if s.get("timeout"))


def run_snake(player, spec: str, seed: int, max_steps: int, out: Path, mode: str = "baseline", on_frame=None, on_step=None) -> dict:
    game = SnakeGame(seed=seed, max_steps=max_steps)
    frames, steps = [], []
    provider_error = ""
    while game.alive:
        frame = game.render()
        frames.append(frame.copy())
        if on_frame:
            on_frame(frame)
        actions = game.legal_actions()
        descriptions = {a: f"Move {a}" for a in actions}
        decision = decide(player, spec, presented_state(spec, mode, game.text_state(), actions, "snake"), frame, actions, descriptions,
                           presented_instruction(spec, mode, "snake", "Choose the safest first move toward food."), heuristic_snake(game))
        if decision.error and not is_timeout(decision):
            provider_error = decision.error
            record = step_record(decision, {"event": "provider_error"}, actions)
            steps.append(record)
            if on_step:
                on_step(record)
            break
        # Timeout: lose the turn. The snake keeps its current direction.
        result = game.step(game.direction if is_timeout(decision) else decision.action)
        record = step_record(decision, result, actions)
        record["timeout"] = is_timeout(decision)
        steps.append(record)
        if on_step:
            on_step(record)
    frames.append(game.render())
    if on_frame:
        on_frame(frames[-1])
    final = game.result("terminal")
    final["timeouts"] = count_timeouts(steps)
    if provider_error:
        final["death_cause"] = "provider_error"
        final["provider_error"] = provider_error
    trace = episode_trace("snake", spec, seed, steps, final, mode)
    write_outputs(out, frames, trace)
    return trace


def mines_two_stage_decide(player, spec: str, game: MinesweeperGame, frame, mode: str):
    """Column pick, then exact-cell pick. Both picks are the model's.

    Returns (decision, column_record). The returned action is executed
    exactly as the model returned it, even when invalid.
    """
    actions = game.legal_actions()
    if spec == "heuristic":
        pick = heuristic_mines(game)
        return Decision(pick, {a: 1.0 if a == pick else 0.0 for a in actions}, 1.0, 0.0,
                        returned_model="heuristic"), None
    state = game.text_state()
    hidden_cols = sorted({MinesweeperGame.parse(a)[0] for a in actions})
    col_actions = [col_label(x) for x in hidden_cols]
    col_descs = {label: f"Column {label} ({sum(1 for a in actions if MinesweeperGame.parse(a)[0] == x)} hidden cells)"
                 for label, x in zip(col_actions, hidden_cols)}
    col_decision = forced_decision(col_actions) or decide(
        player, spec, presented_state(spec, mode, state, col_actions, "minesweeper"), frame, col_actions, col_descs,
        presented_instruction(spec, mode, "minesweeper",
                              "First pick: choose the column that holds the cell you want to reveal. "
                              "You will then pick the exact cell in that column."), "")
    col_record = step_record(col_decision, {"event": "column_pick"}, col_actions)
    if col_decision.error or col_decision.action not in col_actions:
        return col_decision, col_record
    col_x = MinesweeperGame.parse(col_decision.action + "1")[0]
    cell_actions = [a for a in actions if MinesweeperGame.parse(a)[0] == col_x]
    cell_descs = {a: f"Reveal {a}" for a in cell_actions}
    cell_decision = forced_decision(cell_actions) or decide(
        player, spec, presented_state(spec, mode, state, cell_actions, "minesweeper"), frame, cell_actions, cell_descs,
        presented_instruction(spec, mode, "minesweeper",
                              f"Final pick: choose the exact cell to reveal in column {col_decision.action}."), "")
    merged = Decision(
        action=cell_decision.action,
        probabilities=cell_decision.probabilities,
        confidence=cell_decision.confidence,
        latency_s=round(col_decision.latency_s + cell_decision.latency_s, 6),
        input_tokens=(col_decision.input_tokens or 0) + (cell_decision.input_tokens or 0) or None,
        output_tokens=(col_decision.output_tokens or 0) + (cell_decision.output_tokens or 0) or None,
        cost_usd=round((col_decision.cost_usd or 0.0) + (cell_decision.cost_usd or 0.0), 8)
        if (col_decision.cost_usd is not None or cell_decision.cost_usd is not None) else None,
        returned_model=cell_decision.returned_model,
        error=cell_decision.error,
    )
    return merged, col_record


def heuristic_invaders(game: InvadersGame) -> str:
    threat = min((game.ship_y - by for bx, by in game.alien_bullets if bx == game.ship_x), default=99)
    if threat <= 4:
        left_safe = game.ship_x > 0 and not any(bx == game.ship_x - 1 and game.ship_y - by <= 4 for bx, by in game.alien_bullets)
        return "left" if left_safe else "right" if game.ship_x < game.width - 1 else "stay"
    if not game.aliens:
        return "stay"
    target = max(game.aliens, key=lambda a: (a.y, -abs(a.x - game.ship_x)))
    flight = max(1, (game.ship_y - target.y) // game.ship_bullet_speed)
    lead_x = target.x + game.direction * (flight // game.move_every)
    if game.ship_bullet is None and game.ship_x == lead_x:
        return "fire"
    if game.ship_x < lead_x:
        return "right"
    if game.ship_x > lead_x:
        return "left"
    return "stay"


def run_invaders(player, spec: str, seed: int, max_ticks: int, out: Path, mode: str = "baseline", on_frame=None, on_step=None) -> dict:
    game = InvadersGame(seed=seed, max_ticks=max_ticks)
    frames, steps = [], []
    provider_error = ""
    while not game.done:
        frame = game.render()
        frames.append(frame.copy())
        if on_frame:
            on_frame(frame)
        actions = game.legal_actions()
        descriptions = {"left": "Move one column left", "right": "Move one column right",
                        "fire": "Fire one bullet upward", "stay": "Stay in place this tick"}
        decision = decide(player, spec, presented_state(spec, mode, game.text_state(), actions, "invaders"), frame, actions, descriptions,
                          presented_instruction(spec, mode, "invaders", "Choose exactly one action for this tick: left, right, fire, or stay."),
                          heuristic_invaders(game))
        if decision.error and not is_timeout(decision):
            provider_error = decision.error
            record = step_record(decision, {"event": "provider_error"}, actions)
            steps.append(record)
            if on_step:
                on_step(record)
            break
        # Timeout: lose the turn. The world advances one tick; the ship idles.
        result = game.step("stay" if is_timeout(decision) else decision.action)
        record = step_record(decision, result, actions)
        record["timeout"] = is_timeout(decision)
        steps.append(record)
        if on_step:
            on_step(record)
    frames.append(game.render())
    if on_frame:
        on_frame(frames[-1])
    final = game.final()
    final["timeouts"] = count_timeouts(steps)
    if provider_error:
        final["death_cause"] = "provider_error"
        final["provider_error"] = provider_error
    trace = episode_trace("invaders", spec, seed, steps, final, mode)
    write_outputs(out, frames, trace)
    return trace


def run_mines(player, spec: str, seed: int, max_steps: int, out: Path, mode: str = "baseline", on_frame=None, on_step=None) -> dict:
    game = MinesweeperGame(seed=seed)
    frames, steps = [], []
    provider_error = ""
    while game.alive and not game.won and game.steps < max_steps and len(steps) < max_steps:
        frame = game.render()
        frames.append(frame.copy())
        if on_frame:
            on_frame(frame)
        actions = game.legal_actions()
        decision, col_record = mines_two_stage_decide(player, spec, game, frame, mode)
        if decision.error and not is_timeout(decision):
            provider_error = decision.error
            record = step_record(decision, {"event": "provider_error"}, actions)
            record["pick_kind"] = "provider_error"
            record["column_decision"] = col_record
            record["calls"] = 2 if col_record else 1
            steps.append(record)
            if on_step:
                on_step(record)
            break
        if is_timeout(decision):
            # Timeout: lose the turn. No cell is revealed.
            record = step_record(decision, {"event": "timeout"}, actions)
            record["pick_kind"] = "timeout"
            record["column_decision"] = col_record
            record["calls"] = 2 if col_record else 1
            record["timeout"] = True
            steps.append(record)
            if on_step:
                on_step(record)
            continue
        pick_kind = mines_pick_kind(game, decision.action)
        result = game.step(decision.action)
        record = step_record(decision, result, actions)
        record["pick_kind"] = pick_kind
        record["timeout"] = False
        record["column_decision"] = col_record
        record["calls"] = 2 if col_record else 1
        steps.append(record)
        if on_step:
            on_step(record)
    frames.append(game.render(reveal_mines=True))
    if on_frame:
        on_frame(frames[-1])
    final = game.result("terminal")
    kinds = [s.get("pick_kind") for s in steps]
    final["forced_safe_picks"] = sum(k == "forced_safe" for k in kinds)
    final["guess_picks"] = sum(k in ("frontier_guess", "blind_guess") for k in kinds)
    if final.get("death_cause") == "mine" and kinds:
        final["fatal_pick"] = kinds[-1]
    final["timeouts"] = count_timeouts(steps)
    if provider_error:
        final["death_cause"] = "provider_error"
        final["provider_error"] = provider_error
    trace = episode_trace("minesweeper", spec, seed, steps, final, mode)
    write_outputs(out, frames, trace)
    return trace


def heuristic_go(game: GoGame) -> str:
    best_action = "pass"
    best_score = -10**9
    for action in game.legal_actions():
        if action == "pass":
            continue
        pos = GoGame.parse(action, game.size)
        if pos is None:
            continue
        board, captured = game._try_board(pos)
        if board is None:
            continue
        own_group, own_liberties = game._group(board, pos)
        center_bonus = -abs(pos[0] - game.size // 2) - abs(pos[1] - game.size // 2)
        score = captured * 100 + len(own_liberties) * 3 + len(own_group) + center_bonus
        if score > best_score:
            best_score, best_action = score, action
    return best_action


def forced_decision(actions: list[str]) -> Decision | None:
    if len(actions) != 1:
        return None
    return Decision(actions[0], {actions[0]: 1.0}, 1.0, 0.0, returned_model="forced-legal-move")


def _opening_record(action: str, result: dict, actions: list[str], side: str) -> dict:
    rec = step_record(Decision(action, {}, 1.0, 0.0, returned_model="seeded-opening"), result, actions)
    rec["side"] = side
    rec["player"] = "seeded-opening"
    rec["calls"] = 0
    return rec


def run_go(players: dict[str, object], specs: dict[str, str], seed: int, board_size: int, max_moves: int, out: Path, mode: str = "baseline", on_frame=None, on_step=None, opening_moves: int = 0) -> dict:
    game = GoGame(size=board_size, max_moves=max_moves)
    frames, steps = [], []
    provider_error = ""
    rng = random.Random(seed)
    played_openings = 0
    for _ in range(opening_moves):
        if game.done:
            break
        frame = game.render()
        frames.append(frame.copy())
        if on_frame:
            on_frame(frame)
        actions = [a for a in game.legal_actions() if a != "pass"] or game.legal_actions()
        action = rng.choice(actions)
        side = game.side()
        record = _opening_record(action, game.step(action), actions, side)
        steps.append(record)
        played_openings += 1
        if on_step:
            on_step(record)
    while not game.done:
        frame = game.render()
        frames.append(frame.copy())
        if on_frame:
            on_frame(frame)
        side = game.side()
        actions = game.legal_actions()
        descriptions = {a: "Pass" if a == "pass" else f"Play at {a}" for a in actions}
        decision = forced_decision(actions) or decide(players[side], specs[side], presented_state(specs[side], mode, game.text_state(), actions, "go"), frame, actions, descriptions,
                          presented_instruction(specs[side], mode, "go", f"Choose the best legal Go move for {side}."), heuristic_go(game))
        if decision.error and not is_timeout(decision):
            provider_error = decision.error
            record = step_record(decision, {"event": "provider_error"}, actions)
            record["side"] = side
            record["player"] = specs[side]
            steps.append(record)
            if on_step:
                on_step(record)
            break
        # Timeout: lose the turn. In Go that is a pass.
        result = game.step("pass" if is_timeout(decision) else decision.action)
        record = step_record(decision, result, actions)
        record["timeout"] = is_timeout(decision)
        record["side"] = side
        record["player"] = specs[side]
        steps.append(record)
        if on_step:
            on_step(record)
    frames.append(game.render())
    if on_frame:
        on_frame(frames[-1])
    final = game.result("terminal")
    final["opening_moves"] = played_openings
    final["timeouts"] = count_timeouts(steps)
    if provider_error:
        final["termination"] = "provider_error"
        final["winner"] = None
        final["provider_error"] = provider_error
    trace = episode_trace("go", f"black={specs['black']},white={specs['white']}", seed, steps, final, mode)
    write_outputs(out, frames, trace)
    return trace


def run_chess(players: dict[str, object], specs: dict[str, str], seed: int, max_plies: int, out: Path, mode: str = "baseline", on_frame=None, on_step=None, opening_plies: int = 0) -> dict:
    episode = ChessEpisode(max_plies=max_plies)
    frames, steps = [], []
    provider_error = ""
    rng = random.Random(seed)
    played_openings = 0
    for _ in range(opening_plies):
        if episode.done:
            break
        frame = episode.render()
        frames.append(frame.copy())
        if on_frame:
            on_frame(frame)
        actions = episode.legal_actions()
        action = rng.choice(actions)
        side = episode.side()
        record = _opening_record(action, episode.step(action), actions, side)
        steps.append(record)
        played_openings += 1
        if on_step:
            on_step(record)
    while not episode.done:
        frame = episode.render()
        frames.append(frame.copy())
        if on_frame:
            on_frame(frame)
        side = episode.side()
        actions = episode.legal_actions()
        descriptions = episode.move_descriptions()
        decision = forced_decision(actions) or decide(players[side], specs[side], presented_state(specs[side], mode, episode.text_state(), actions, "chess"), frame, actions, descriptions,
                           presented_instruction(specs[side], mode, "chess", f"Choose the best legal move for {side}."), heuristic_chess(episode))
        if decision.error and not is_timeout(decision):
            provider_error = decision.error
            record = step_record(decision, {"event": "provider_error"}, actions)
            record["side"] = side
            record["player"] = specs[side]
            steps.append(record)
            if on_step:
                on_step(record)
            break
        # Timeout: lose the turn. The opponent moves again (pass_turn
        # forfeits only when the timed-out side is in check).
        result = episode.pass_turn() if is_timeout(decision) else episode.step(decision.action)
        record = step_record(decision, result, actions)
        record["timeout"] = is_timeout(decision)
        record["side"] = side
        record["player"] = specs[side]
        steps.append(record)
        if on_step:
            on_step(record)
    frames.append(episode.render())
    if on_frame:
        on_frame(frames[-1])
    final = episode.result("terminal")
    final["opening_plies"] = played_openings
    final["timeouts"] = count_timeouts(steps)
    if provider_error:
        final["termination"] = "provider_error"
        final["winner"] = None
        final["provider_error"] = provider_error
    trace = episode_trace("chess", f"white={specs['white']},black={specs['black']}", seed, steps, final, mode)
    write_outputs(out, frames, trace)
    return trace


def step_record(decision: Decision, result: dict, actions: list[str] | None = None) -> dict:
    return {
        "action": decision.action, "probabilities": decision.probabilities,
        "confidence": decision.confidence, "latency_s": decision.latency_s,
        "input_tokens": decision.input_tokens, "output_tokens": decision.output_tokens,
        "cost_usd": decision.cost_usd, "returned_model": decision.returned_model,
        "error": decision.error, "result": result,
        # Reporting only. The pick is executed exactly as returned.
        "valid_pick": (decision.action in actions) if actions is not None else None,
    }


def episode_trace(game: str, player: str, seed: int, steps: list[dict], final: dict, mode: str = "baseline") -> dict:
    return {
        "game": game, "player": player, "seed": seed, "mode": mode, "steps": steps,
        "final": final,
        "decision_calls": sum(int(s.get("calls", 1)) for s in steps
                               if s.get("returned_model") != "seeded-opening"),
        "decision_latency_s_total": round(sum(float(s["latency_s"]) for s in steps), 6),
        "input_tokens_total": sum(int(s["input_tokens"] or 0) for s in steps),
        "output_tokens_total": sum(int(s["output_tokens"] or 0) for s in steps),
        "cost_usd_total": round(sum(float(s["cost_usd"] or 0.0) for s in steps), 8),
    }


REPLAY_HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>__TITLE__</title>
<style>body{background:#101418;color:#eef2e8;font-family:system-ui,sans-serif;margin:24px}img{max-width:min(92vw,760px);height:auto;border:1px solid #46505c}button,select{font-size:16px;padding:8px 12px;margin-right:8px}input[type=range]{width:min(760px,92vw)}pre{white-space:pre-wrap;color:#bfd0c2;max-width:900px}.summary{font-size:18px;line-height:1.5}</style></head>
<body><h1>__TITLE__</h1><p class="summary" id="summary"></p><img id="frame" alt="episode frame">
<p><button id="first">First</button><button id="prev">Previous</button><button id="play">Play</button><button id="next">Next</button><button id="last">Last</button><label>Speed <select id="speed"><option value="0.5">0.5x</option><option value="1" selected>1x</option><option value="2">2x</option><option value="4">4x</option></select></label> <span id="label"></span></p>
<input id="scrub" type="range" min="0" value="0" step="1"><pre id="step"></pre>
<script>const frames=__FRAMES__;const trace=__TRACE__;const steps=trace.steps;let i=0,timer=null;const img=document.getElementById('frame'),label=document.getElementById('label'),step=document.getElementById('step'),scrub=document.getElementById('scrub'),speed=document.getElementById('speed');scrub.max=frames.length-1;
const lat=steps.map(s=>s.latency_s).sort((a,b)=>a-b);const med=lat.length?lat[Math.floor(lat.length/2)]:0;
document.getElementById('summary').textContent=`Player: ${trace.player} · Seed: ${trace.seed} · Final: ${JSON.stringify(trace.final)} · Median decision latency: ${med.toFixed(3)}s`;
function topProbs(step){return Object.entries(step.probabilities||{}).sort((a,b)=>b[1]-a[1]).slice(0,3).map(([k,v])=>`${k} ${(v*100).toFixed(1)}%`).join(', ')}
function resultLine(r){return Object.entries(r||{}).filter(([k])=>k!=='fen').map(([k,v])=>`${k}=${v}`).join(' · ')}
function pause(){if(timer){clearInterval(timer);timer=null;document.getElementById('play').textContent='Play'}}
function show(){img.src=frames[i];scrub.value=i;label.textContent=(i+1)+' / '+frames.length;if(i<steps.length){const s=steps[i];step.textContent=`State before decision ${i+1}\nPlayer: ${s.player||trace.player}\nAction: ${s.action||'(none)'} · Confidence: ${s.confidence}\nTop probabilities: ${topProbs(s)}\nLatency: ${Number(s.latency_s).toFixed(3)}s\nResult after action: ${resultLine(s.result)}${s.error?'\nError: '+s.error:''}`}else{step.textContent='Final frame\n'+resultLine(trace.final)}}
function go(n){pause();i=Math.max(0,Math.min(frames.length-1,n));show()}
document.getElementById('first').onclick=()=>go(0);document.getElementById('last').onclick=()=>go(frames.length-1);document.getElementById('prev').onclick=()=>go(i-1);document.getElementById('next').onclick=()=>go(i+1);scrub.oninput=()=>go(Number(scrub.value));
document.addEventListener('keydown',e=>{if(e.key==='ArrowLeft')go(i-1);if(e.key==='ArrowRight')go(i+1);if(e.key==='Home')go(0);if(e.key==='End')go(frames.length-1)});
document.getElementById('play').onclick=(e)=>{if(timer){pause();return}timer=setInterval(()=>{if(i>=frames.length-1){pause();return}i++;show()},650/Number(speed.value));e.target.textContent='Pause'};speed.onchange=()=>{if(timer){pause();document.getElementById('play').click()}};show();</script></body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", choices=["snake", "minesweeper", "chess", "go", "invaders"], required=True)
    ap.add_argument("--player", default="heuristic")
    ap.add_argument("--white", default="heuristic")
    ap.add_argument("--black", default="heuristic")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--max-steps", type=int, default=300)
    ap.add_argument("--max-plies", type=int, default=80)
    ap.add_argument("--board-size", type=int, default=9, choices=[9, 13, 19])
    ap.add_argument("--mode", choices=["baseline", "optimized"], default="baseline")
    ap.add_argument("--env-file", default=str(ROOT / ".env"))
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    load_dotenv(args.env_file)
    out = Path(args.out)
    player_spec = effective_spec(args.player, args.mode)
    white_spec = effective_spec(args.white, args.mode)
    black_spec = effective_spec(args.black, args.mode)
    if args.game == "snake":
        trace = run_snake(make_player(player_spec), player_spec, args.seed, args.max_steps, out, args.mode)
    elif args.game == "invaders":
        trace = run_invaders(make_player(player_spec), player_spec, args.seed,
                             args.max_steps if args.max_steps != 300 else 600, out, args.mode)
    elif args.game == "minesweeper":
        trace = run_mines(make_player(player_spec), player_spec, args.seed, args.max_steps, out, args.mode)
    elif args.game == "go":
        players = {"black": make_player(black_spec), "white": make_player(white_spec)}
        trace = run_go(players, {"black": black_spec, "white": white_spec}, args.seed,
                       args.board_size, args.max_steps, out, args.mode)
    else:
        players = {"white": make_player(white_spec), "black": make_player(black_spec)}
        trace = run_chess(players, {"white": white_spec, "black": black_spec}, args.seed, args.max_plies, out, args.mode)
    print(json.dumps(trace["final"], indent=2))
    print(f"episode: {out / 'episode.json'}")
    print(f"replay: {out / 'replay.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
