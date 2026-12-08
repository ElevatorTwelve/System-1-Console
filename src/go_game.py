"""Deterministic Go engine for decision-model episodes.

Rules implemented: alternating play, captures, suicide prohibition,
positional superko, passing, two-pass end, and area scoring with komi.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

EMPTY = 0
BLACK = 1
WHITE = 2
LETTERS = "ABCDEFGHJKLMNOPQRSTUVWXYZ"  # Go coordinates skip I.


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


@dataclass
class GoGame:
    size: int = 9
    komi: float = 6.5
    max_moves: int = 200

    def __post_init__(self) -> None:
        if self.size not in (9, 13, 19):
            raise ValueError("Go size must be 9, 13, or 19")
        self.board: list[list[int]] = [[EMPTY] * self.size for _ in range(self.size)]
        self.turn = BLACK
        self.captures = {BLACK: 0, WHITE: 0}
        self.moves = 0
        self.passes = 0
        self.invalid = 0
        self.done = False
        self.termination = ""
        self.history: set[tuple[tuple[int, ...], ...]] = {self._key(self.board)}

    @staticmethod
    def _key(board: list[list[int]]) -> tuple[tuple[int, ...], ...]:
        return tuple(tuple(row) for row in board)

    @staticmethod
    def coord(pos: tuple[int, int], size: int) -> str:
        x, y = pos
        return f"{LETTERS[x]}{size - y}"

    @staticmethod
    def _neighbors(pos: tuple[int, int], size: int):
        x, y = pos
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nxt = (x + dx, y + dy)
            if 0 <= nxt[0] < size and 0 <= nxt[1] < size:
                yield nxt

    def _group(self, board, start):
        color = board[start[1]][start[0]]
        seen, liberties, stack = set(), set(), [start]
        while stack:
            pos = stack.pop()
            if pos in seen:
                continue
            seen.add(pos)
            for nxt in self._neighbors(pos, self.size):
                value = board[nxt[1]][nxt[0]]
                if value == EMPTY:
                    liberties.add(nxt)
                elif value == color and nxt not in seen:
                    stack.append(nxt)
        return seen, liberties

    def _try_board(self, pos: tuple[int, int]):
        if self.board[pos[1]][pos[0]] != EMPTY:
            return None, 0
        board = [row[:] for row in self.board]
        board[pos[1]][pos[0]] = self.turn
        opponent = WHITE if self.turn == BLACK else BLACK
        captured = 0
        seen_groups: set[tuple[int, int]] = set()
        for nxt in self._neighbors(pos, self.size):
            if board[nxt[1]][nxt[0]] != opponent or nxt in seen_groups:
                continue
            group, liberties = self._group(board, nxt)
            seen_groups.update(group)
            if not liberties:
                captured += len(group)
                for x, y in group:
                    board[y][x] = EMPTY
        _group, own_liberties = self._group(board, pos)
        if not own_liberties:
            return None, 0
        if self._key(board) in self.history:
            return None, 0
        return board, captured

    def legal_actions(self) -> list[str]:
        actions = []
        for y in range(self.size):
            for x in range(self.size):
                if self.board[y][x] == EMPTY and self._try_board((x, y))[0] is not None:
                    actions.append(self.coord((x, y), self.size))
        actions.append("pass")
        return actions

    @staticmethod
    def parse(action: str, size: int) -> tuple[int, int] | None:
        action = action.strip().upper()
        if len(action) < 2 or action[0] not in LETTERS[:size] or not action[1:].isdigit():
            return None
        rank = int(action[1:])
        if not 1 <= rank <= size:
            return None
        return LETTERS.index(action[0]), size - rank

    def step(self, action: str) -> dict:
        if self.done:
            return self.result("already_terminal", action)
        normalized = action.strip().lower()
        self.moves += 1
        if normalized == "pass":
            self.passes += 1
            self.turn = WHITE if self.turn == BLACK else BLACK
            if self.passes >= 2:
                self.done = True
                self.termination = "two_passes"
            elif self.moves >= self.max_moves:
                self.done = True
                self.termination = "move_limit"
            return self.result("pass", action)
        pos = self.parse(action, self.size)
        board_captured = self._try_board(pos) if pos is not None else (None, 0)
        board, captured = board_captured
        if board is None:
            self.invalid += 1
            self.done = True
            self.termination = f"illegal_move:{self.side()}"
            return self.result("illegal_move", action)
        self.board = board
        self.captures[self.turn] += captured
        self.passes = 0
        self.history.add(self._key(board))
        self.turn = WHITE if self.turn == BLACK else BLACK
        if self.moves >= self.max_moves:
            self.done = True
            self.termination = "move_limit"
        return self.result("capture" if captured else "place", action)

    def side(self) -> str:
        return "black" if self.turn == BLACK else "white"

    def score(self) -> dict:
        visited: set[tuple[int, int]] = set()
        territory = {BLACK: 0, WHITE: 0}
        for y in range(self.size):
            for x in range(self.size):
                pos = (x, y)
                if self.board[y][x] != EMPTY or pos in visited:
                    continue
                region, borders, stack = set(), set(), [pos]
                while stack:
                    current = stack.pop()
                    if current in region:
                        continue
                    region.add(current)
                    visited.add(current)
                    for nxt in self._neighbors(current, self.size):
                        value = self.board[nxt[1]][nxt[0]]
                        if value == EMPTY and nxt not in region:
                            stack.append(nxt)
                        elif value != EMPTY:
                            borders.add(value)
                if len(borders) == 1:
                    territory[next(iter(borders))] += len(region)
        stones = {
            BLACK: sum(row.count(BLACK) for row in self.board),
            WHITE: sum(row.count(WHITE) for row in self.board),
        }
        black_score = stones[BLACK] + territory[BLACK]
        white_score = stones[WHITE] + territory[WHITE] + self.komi
        winner = "black" if black_score > white_score else "white" if white_score > black_score else None
        if self.termination.startswith("illegal_move"):
            winner = "white" if self.termination.endswith("black") else "black"
        return {
            "black_score": black_score, "white_score": white_score,
            "black_territory": territory[BLACK], "white_territory": territory[WHITE],
            "black_stones": stones[BLACK], "white_stones": stones[WHITE],
            "komi": self.komi, "winner": winner,
            "margin": abs(black_score - white_score),
        }

    def result(self, event: str, action: str = "") -> dict:
        score = self.score()
        return {
            "event": event, "action": action, "done": self.done,
            "moves": self.moves, "passes": self.passes,
            "captures_black": self.captures[BLACK],
            "captures_white": self.captures[WHITE],
            "invalid": self.invalid, "termination": self.termination,
            **score,
        }

    def render(self, cell: int = 42) -> Image.Image:
        margin = 38
        footer = 36
        width = margin * 2 + cell * (self.size - 1)
        img = Image.new("RGB", (width, width + footer), (238, 235, 226))
        d = ImageDraw.Draw(img)
        board_box = (margin, margin, margin + cell * (self.size - 1), margin + cell * (self.size - 1))
        d.rectangle((margin - 18, margin - 18, board_box[2] + 18, board_box[3] + 18), fill=(220, 180, 110), outline=(90, 65, 35), width=3)
        for i in range(self.size):
            p = margin + i * cell
            d.line((p, margin, p, board_box[3]), fill=(55, 45, 35), width=2)
            d.line((margin, p, board_box[2], p), fill=(55, 45, 35), width=2)
            d.text((p - 6, 8), LETTERS[i], fill=(25, 25, 25), font=_font(20))
            d.text((8, p - 10), str(self.size - i), fill=(25, 25, 25), font=_font(20))
        star = {9: [2, 4, 6], 13: [3, 6, 9], 19: [3, 9, 15]}.get(self.size, [])
        for x in star:
            for y in star:
                cx, cy = margin + x * cell, margin + y * cell
                d.ellipse((cx - 5, cy - 5, cx + 5, cy + 5), fill=(55, 45, 35))
        for y in range(self.size):
            for x in range(self.size):
                value = self.board[y][x]
                if value == EMPTY:
                    continue
                cx, cy = margin + x * cell, margin + y * cell
                fill = (25, 25, 28) if value == BLACK else (252, 252, 252)
                edge = (245, 245, 245) if value == BLACK else (25, 25, 25)
                d.ellipse((cx - cell // 2 + 3, cy - cell // 2 + 3, cx + cell // 2 - 3, cy + cell // 2 - 3),
                          fill=fill, outline=edge, width=2)
        score = self.score()
        if self.done:
            status = f"GAME OVER - {str(score['winner']).upper()} BY {score['margin']}"
        else:
            status = f"{self.side().upper()} TO MOVE · captures B {self.captures[BLACK]} / W {self.captures[WHITE]}"
        d.text((margin, width + 5), status, fill=(25, 25, 25), font=_font(21))
        return img

    def text_state(self) -> str:
        rows = []
        for y in range(self.size):
            chars = []
            for x in range(self.size):
                chars.append("B" if self.board[y][x] == BLACK else "W" if self.board[y][x] == WHITE else ".")
            rows.append(f"{self.size - y:>2} " + " ".join(chars))
        header = "   " + " ".join(LETTERS[:self.size])
        return (f"Go {self.size}x{self.size}. Side to move: {self.side()}. Komi {self.komi}. "
                f"Captures by Black {self.captures[BLACK]}, by White {self.captures[WHITE]}. "
                f"Consecutive passes {self.passes}.\n" + header + "\n" + "\n".join(rows))
