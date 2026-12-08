"""Deterministic Snake and Minesweeper engines with PNG rendering."""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


DIRS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
OPPOSITE = {"up": "down", "down": "up", "left": "right", "right": "left"}


@dataclass
class SnakeGame:
    width: int = 12
    height: int = 12
    seed: int = 1
    max_steps: int = 300
    max_no_food_steps: int = 60

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)
        mid = (self.width // 2, self.height // 2)
        self.snake: list[tuple[int, int]] = [mid, (mid[0] - 1, mid[1]), (mid[0] - 2, mid[1])]
        self.direction = "right"
        self.steps = 0
        self.foods = 0
        self.alive = True
        self.death_cause = ""
        self.fatal_head: tuple[int, int] | None = None
        self.steps_since_food = 0
        self.food = self._new_food()
        self.state_history = {self._state_key()}

    def _state_key(self):
        return (tuple(self.snake), self.direction, self.food)

    def _new_food(self) -> tuple[int, int]:
        empty = [(x, y) for y in range(self.height) for x in range(self.width)
                 if (x, y) not in self.snake]
        return self.rng.choice(empty)

    def legal_actions(self) -> list[str]:
        return [name for name in DIRS if name != OPPOSITE[self.direction]]

    def step(self, action: str) -> dict:
        if not self.alive:
            return self.result("already_terminal")
        if action not in DIRS or action == OPPOSITE[self.direction]:
            self.alive = False
            self.death_cause = "illegal_reverse" if action in DIRS else "invalid_action"
            return self.result(self.death_cause)
        self.direction = action
        dx, dy = DIRS[action]
        head = (self.snake[0][0] + dx, self.snake[0][1] + dy)
        self.steps += 1
        if not (0 <= head[0] < self.width and 0 <= head[1] < self.height):
            self.alive = False
            self.death_cause = "wall"
            self.fatal_head = head
            return self.result("wall")
        will_eat = head == self.food
        body = self.snake if will_eat else self.snake[:-1]
        if head in body:
            self.alive = False
            self.death_cause = "self"
            self.fatal_head = head
            return self.result("self")
        self.snake.insert(0, head)
        if will_eat:
            self.foods += 1
            self.steps_since_food = 0
            if len(self.snake) == self.width * self.height:
                self.alive = False
                self.death_cause = "won"
            else:
                self.food = self._new_food()
        else:
            self.snake.pop()
            self.steps_since_food += 1
        state_key = self._state_key()
        if self.alive and state_key in self.state_history:
            self.alive = False
            self.death_cause = "loop_detected"
        elif self.alive and self.steps_since_food >= self.max_no_food_steps:
            self.alive = False
            self.death_cause = "no_progress"
        elif self.alive and self.steps >= self.max_steps:
            self.alive = False
            self.death_cause = "step_limit"
        self.state_history.add(state_key)
        return self.result("food" if will_eat else "move")

    def result(self, event: str) -> dict:
        return {
            "event": event, "alive": self.alive, "steps": self.steps,
            "foods": self.foods, "length": len(self.snake),
            "death_cause": self.death_cause,
            "fatal_head": list(self.fatal_head) if self.fatal_head else None,
            "steps_since_food": self.steps_since_food,
            "score": self.foods * 100 + min(self.steps, 50),
        }

    def render(self, cell: int = 42) -> Image.Image:
        img = Image.new("RGB", (self.width * cell, self.height * cell), (246, 246, 240))
        d = ImageDraw.Draw(img)
        d.rectangle((1, 1, self.width * cell - 2, self.height * cell - 2), outline=(55, 60, 55), width=4)
        for y in range(self.height):
            for x in range(self.width):
                box = (x * cell, y * cell, (x + 1) * cell, (y + 1) * cell)
                d.rectangle(box, fill=(238, 240, 232) if (x + y) % 2 else (248, 248, 244),
                            outline=(205, 208, 198))
        fx, fy = self.food
        d.ellipse((fx * cell + 8, fy * cell + 8, (fx + 1) * cell - 8, (fy + 1) * cell - 8), fill=(220, 45, 45))
        for i, (x, y) in enumerate(reversed(self.snake)):
            color = (20, 110, 50) if i == len(self.snake) - 1 else (55, 170, 85)
            d.rounded_rectangle((x * cell + 4, y * cell + 4, (x + 1) * cell - 4, (y + 1) * cell - 4),
                                radius=10, fill=color, outline=(15, 80, 38), width=2)
        hx, hy = self.snake[0]
        for ex, ey in [(hx * cell + 13, hy * cell + 13), (hx * cell + cell - 17, hy * cell + 13)]:
            d.ellipse((ex, ey, ex + 5, ey + 5), fill=(255, 255, 255))
        if self.fatal_head:
            fx = min(max(self.fatal_head[0], 0), self.width - 1)
            fy = min(max(self.fatal_head[1], 0), self.height - 1)
            x0, y0 = fx * cell + 7, fy * cell + 7
            x1, y1 = (fx + 1) * cell - 7, (fy + 1) * cell - 7
            d.line((x0, y0, x1, y1), fill=(225, 35, 25), width=6)
            d.line((x0, y1, x1, y0), fill=(225, 35, 25), width=6)
        return img

    def text_state(self) -> str:
        rows = []
        snake = set(self.snake)
        for y in range(self.height):
            chars = []
            for x in range(self.width):
                pos = (x, y)
                chars.append("H" if pos == self.snake[0] else "F" if pos == self.food else "B" if pos in snake else ".")
            rows.append("".join(chars))
        return (f"Snake board {self.width}x{self.height}. H=head, B=body, F=food. "
                f"Head={self.snake[0]}, food={self.food}, direction={self.direction}, length={len(self.snake)}.\n"
                + "\n".join(rows))


def col_label(x: int) -> str:
    label = ""
    x += 1
    while x:
        x, rem = divmod(x - 1, 26)
        label = chr(65 + rem) + label
    return label


def col_index(label: str) -> int:
    index = 0
    for ch in label:
        index = index * 26 + (ord(ch) - 64)
    return index - 1


@dataclass
class MinesweeperGame:
    width: int = 30
    height: int = 16
    mines: int = 75
    seed: int = 1

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)
        self.mine_set: set[tuple[int, int]] = set()
        self.revealed: set[tuple[int, int]] = set()
        self.alive = True
        self.won = False
        self.steps = 0
        self.death_cause = ""
        self._placed = False

    def _place(self, safe: tuple[int, int]) -> None:
        candidates = [(x, y) for y in range(self.height) for x in range(self.width)
                      if abs(x - safe[0]) > 1 or abs(y - safe[1]) > 1]
        self.mine_set = set(self.rng.sample(candidates, self.mines))
        self._placed = True

    def _adjacent(self, pos: tuple[int, int]):
        x, y = pos
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == dy == 0:
                    continue
                nxt = (x + dx, y + dy)
                if 0 <= nxt[0] < self.width and 0 <= nxt[1] < self.height:
                    yield nxt

    def count(self, pos: tuple[int, int]) -> int:
        return sum(nxt in self.mine_set for nxt in self._adjacent(pos))

    def legal_actions(self) -> list[str]:
        return [f"{col_label(x)}{y + 1}" for y in range(self.height)
                for x in range(self.width) if (x, y) not in self.revealed]

    @staticmethod
    def parse(action: str) -> tuple[int, int] | None:
        action = action.strip().upper()
        split = 0
        while split < len(action) and action[split].isalpha():
            split += 1
        if not split or split == len(action) or not action[split:].isdigit():
            return None
        return col_index(action[:split]), int(action[split:]) - 1

    def step(self, action: str) -> dict:
        if not self.alive or self.won:
            return self.result("already_terminal")
        pos = self.parse(action)
        if pos is None or not (0 <= pos[0] < self.width and 0 <= pos[1] < self.height) or pos in self.revealed:
            self.alive = False
            self.death_cause = "invalid_action"
            return self.result("invalid_action")
        if not self._placed:
            self._place(pos)
        self.steps += 1
        if pos in self.mine_set:
            self.revealed.add(pos)
            self.alive = False
            self.death_cause = "mine"
            return self.result("mine")
        queue = [pos]
        while queue:
            current = queue.pop()
            if current in self.revealed:
                continue
            self.revealed.add(current)
            if self.count(current) == 0:
                queue.extend(nxt for nxt in self._adjacent(current) if nxt not in self.revealed)
        if len(self.revealed) == self.width * self.height - self.mines:
            self.won = True
        return self.result("win" if self.won else "reveal")

    def result(self, event: str) -> dict:
        return {
            "event": event, "alive": self.alive, "won": self.won,
            "steps": self.steps, "revealed": len(self.revealed),
            "safe_total": self.width * self.height - self.mines,
            "death_cause": self.death_cause,
            "score": len(self.revealed) * 10 + (500 if self.won else 0),
        }

    def render(self, cell: int = 40, reveal_mines: bool = False) -> Image.Image:
        # Default 40 keeps the 30x16 frame at 1234x674, inside every
        # provider image limit (Microsoft rejects the old 1594x866).
        scale = cell / 52
        def px(v: float) -> int:
            return max(1, int(round(v * scale)))
        left = 34
        img = Image.new("RGB", (self.width * cell + left, self.height * cell + 34), (245, 245, 242))
        d = ImageDraw.Draw(img)
        number_colors = [(80, 80, 80), (35, 90, 190), (35, 140, 70), (205, 55, 45),
                         (95, 55, 160), (180, 110, 20), (20, 140, 150), (160, 40, 120), (80, 80, 80)]
        for x in range(self.width):
            d.text((left + x * cell + px(10), 6), col_label(x), fill=(30, 30, 30), font=_font(px(23)))
        for y in range(self.height):
            d.text((7, 34 + y * cell + px(14)), str(y + 1), fill=(30, 30, 30), font=_font(px(22)))
            for x in range(self.width):
                pos = (x, y)
                box = (left + x * cell, 34 + y * cell, left + (x + 1) * cell, 34 + (y + 1) * cell)
                if pos in self.revealed:
                    is_mine = pos in self.mine_set
                    d.rectangle(box, fill=(245, 90, 80) if is_mine else (232, 232, 225), outline=(180, 180, 170))
                    if is_mine:
                        d.ellipse((box[0] + px(13), box[1] + px(13), box[2] - px(13), box[3] - px(13)), fill=(25, 25, 25))
                    elif self.count(pos):
                        d.text((box[0] + px(18), box[1] + px(13)), str(self.count(pos)), fill=number_colors[self.count(pos)], font=_font(px(28)))
                else:
                    d.rectangle(box, fill=(175, 182, 190), outline=(240, 240, 240), width=2)
                    if reveal_mines and pos in self.mine_set:
                        d.ellipse((box[0] + px(16), box[1] + px(16), box[2] - px(16), box[3] - px(16)), fill=(70, 70, 70))
        return img

    def text_state(self) -> str:
        rows = ["  " + " ".join(col_label(x) for x in range(self.width))]
        for y in range(self.height):
            cells = []
            for x in range(self.width):
                pos = (x, y)
                if pos not in self.revealed:
                    cells.append("#")
                elif pos in self.mine_set:
                    cells.append("*")
                else:
                    count = self.count(pos)
                    cells.append(str(count) if count else ".")
            rows.append(f"{y + 1} " + " ".join(cells))
        return (f"Minesweeper {self.width}x{self.height}, {self.mines} mines. "
                f"Revealed {len(self.revealed)} safe cells. Coordinates use column letter then row number.\n"
                + "\n".join(rows))
