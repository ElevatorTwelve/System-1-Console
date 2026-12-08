#!/usr/bin/env python3
"""Space Invaders episode engine for decision-model play.

One exclusive action per tick: left, right, fire, or stay. The ship
cannot move and fire on the same tick. One ship bullet in flight at a
time. The seed varies the formation offset, size, and row types.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

from grid_games import _font

ACTIONS = ["left", "right", "fire", "stay"]
ROW_TYPES = ["plain", "shooter", "plain", "armored"]


@dataclass
class Alien:
    x: int
    y: int
    hp: int
    kind: str


@dataclass
class InvadersGame:
    width: int = 24
    height: int = 18
    seed: int = 1
    max_ticks: int = 600
    move_every: int = 4          # ticks between alien block moves
    ship_bullet_speed: int = 2   # rows per tick
    alien_fire_p: float = 0.01   # per alien column per tick

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)
        self.ship_x = self.width // 2
        self.ship_y = self.height - 1
        self.ticks = 0
        self.alive = True
        self.death_cause = ""
        self.ship_bullet: tuple[int, int] | None = None
        self.alien_bullets: list[tuple[int, int]] = []
        self.direction = 1
        self.move_counter = 0
        self.wave = 0
        self.kills = 0
        self.shots = 0
        self.hits = 0
        self.wasted_fires = 0
        self.aliens: list[Alien] = []
        self._spawn_wave()

    # -- setup ------------------------------------------------------
    def _spawn_wave(self) -> None:
        self.wave += 1
        rows = self.rng.randint(3, 5)
        cols = self.rng.randint(6, 9)
        offset_x = self.rng.randint(0, max(0, self.width - cols * 2))
        self.direction = self.rng.choice([-1, 1])
        self.aliens = []
        for r in range(rows):
            kind = ROW_TYPES[(r + self.rng.randint(0, 2)) % len(ROW_TYPES)] if r else "armored"
            hp = 2 if kind == "armored" else 1
            for c in range(cols):
                self.aliens.append(Alien(offset_x + c * 2, 1 + r, hp, kind))
        self.ship_bullet = None
        self.alien_bullets = []
        self.move_counter = 0

    @property
    def done(self) -> bool:
        return not self.alive or self.ticks >= self.max_ticks

    def legal_actions(self) -> list[str]:
        return list(ACTIONS)

    # -- helpers ------------------------------------------------------
    def _alien_at(self, x: int, y: int) -> Alien | None:
        for a in self.aliens:
            if a.x == x and a.y == y:
                return a
        return None

    def lowest_alien_y(self) -> int:
        return max((a.y for a in self.aliens), default=-1)

    # -- core ------------------------------------------------------
    def step(self, action: str) -> dict:
        if self.done:
            return self.result("already_terminal", action)
        action = (action or "").strip().lower()
        self.ticks += 1
        wasted = False
        if action == "left":
            self.ship_x = max(0, self.ship_x - 1)
        elif action == "right":
            self.ship_x = min(self.width - 1, self.ship_x + 1)
        elif action == "fire":
            self.shots += 1
            if self.ship_bullet is not None:
                wasted = True
                self.wasted_fires += 1
            else:
                self.ship_bullet = (self.ship_x, self.ship_y - 1)
                if not any(a.x == self.ship_x for a in self.aliens):
                    wasted = True
                    self.wasted_fires += 1
        elif action != "stay":
            return self.result("invalid_action", action)

        # Ship bullet travels.
        if self.ship_bullet is not None:
            bx, by = self.ship_bullet
            hit = False
            for _ in range(self.ship_bullet_speed):
                by -= 1
                alien = self._alien_at(bx, by) if by >= 0 else None
                if alien is not None:
                    alien.hp -= 1
                    self.hits += 1
                    hit = True
                    if alien.hp <= 0:
                        self.aliens.remove(alien)
                        self.kills += 1
                    break
                if by < 0:
                    break
            self.ship_bullet = None if (hit or by < 0) else (bx, by)

        # Alien bullets travel.
        moved = []
        for bx, by in self.alien_bullets:
            by += 1
            if by < self.height:
                moved.append((bx, by))
        self.alien_bullets = moved

        # Alien block movement.
        self.move_counter += 1
        if self.aliens and self.move_counter >= self.move_every:
            self.move_counter = 0
            xs = [a.x for a in self.aliens]
            step_down = (self.direction > 0 and max(xs) + 1 >= self.width) or \
                        (self.direction < 0 and min(xs) - 1 < 0)
            if step_down:
                self.direction *= -1
                for a in self.aliens:
                    a.y += 1
            else:
                for a in self.aliens:
                    a.x += self.direction

        # Aliens fire from the lowest alien in each column.
        bottom: dict[int, Alien] = {}
        for a in self.aliens:
            if a.x not in bottom or a.y > bottom[a.x].y:
                bottom[a.x] = a
        for a in bottom.values():
            p = self.alien_fire_p * (2 if a.kind == "shooter" else 1)
            if self.rng.random() < p and len(self.alien_bullets) < 6:
                self.alien_bullets.append((a.x, a.y + 1))

        # Death checks.
        if any(bx == self.ship_x and by == self.ship_y for bx, by in self.alien_bullets):
            self.alive = False
            self.death_cause = {"fire": "shot_while_firing", "left": "shot_while_moving",
                                "right": "shot_while_moving"}.get(action, "shot_while_staying")
            return self.result("ship_hit", action, wasted)
        if self.lowest_alien_y() >= self.ship_y:
            self.alive = False
            self.death_cause = "aliens_landed"
            return self.result("aliens_landed", action, wasted)
        if not self.aliens:
            self._spawn_wave()
            return self.result("wave_cleared", action, wasted)
        if self.ticks >= self.max_ticks:
            self.death_cause = "tick_limit"
            return self.result("tick_limit", action, wasted)
        return self.result("tick", action, wasted)

    def result(self, event: str, action: str = "", wasted: bool = False) -> dict:
        return {
            "event": event, "action": action, "wasted_fire": wasted,
            "alive": self.alive, "done": self.done,
            "ticks": self.ticks, "wave": self.wave,
            "kills": self.kills, "shots": self.shots, "hits": self.hits,
            "wasted_fires": self.wasted_fires,
            "accuracy": round(self.hits / self.shots, 6) if self.shots else 0.0,
            "aliens_left": len(self.aliens),
            "death_cause": self.death_cause,
            "score": self.kills * 100 + self.ticks,
        }

    def final(self) -> dict:
        out = self.result("terminal")
        if not out["death_cause"]:
            out["death_cause"] = "tick_limit" if self.ticks >= self.max_ticks else ""
        return out

    # -- views ------------------------------------------------------
    def text_state(self) -> str:
        grid = [["."] * self.width for _ in range(self.height)]
        for a in self.aliens:
            if a.kind == "armored":
                grid[a.y][a.x] = "@" if a.hp > 1 else "a"
            elif a.kind == "shooter":
                grid[a.y][a.x] = "S"
            else:
                grid[a.y][a.x] = "A"
        if self.ship_bullet:
            grid[self.ship_bullet[1]][self.ship_bullet[0]] = "^"
        for bx, by in self.alien_bullets:
            if 0 <= by < self.height:
                grid[by][bx] = "v"
        grid[self.ship_y][self.ship_x] = "H"
        rows = [" ".join(r) for r in grid]
        return (f"Space Invaders {self.width}x{self.height}. Tick {self.ticks}, wave {self.wave}, "
                f"aliens left {len(self.aliens)}, kills {self.kills}. "
                f"Alien block moves {'right' if self.direction > 0 else 'left'} one column every "
                f"{self.move_every} ticks (next move in {self.move_every - self.move_counter} ticks) and steps down at the edge. "
                f"Your bullet rises {self.ship_bullet_speed} rows per tick; alien bullets fall 1 row per tick. "
                f"Ship column {self.ship_x + 1} of {self.width}. "
                f"H=ship, A=alien, S=shooter alien (fires twice as often), @=armored alien (2 hits), a=damaged armored, ^=your bullet, v=alien bullet.\n"
                + "\n".join(rows))

    def render(self, cell: int = 28) -> Image.Image:
        img = Image.new("RGB", (self.width * cell, self.height * cell), (8, 10, 18))
        d = ImageDraw.Draw(img)
        for x in range(self.width):
            d.line((x * cell, 0, x * cell, self.height * cell), fill=(24, 30, 44))
        colors = {"plain": (90, 220, 120), "shooter": (240, 170, 60), "armored": (210, 90, 200)}
        for a in self.aliens:
            box = (a.x * cell + 3, a.y * cell + 5, (a.x + 1) * cell - 3, (a.y + 1) * cell - 5)
            color = colors[a.kind] if a.hp > 1 or a.kind != "armored" else (140, 70, 130)
            d.rectangle(box, fill=color)
            d.rectangle((box[0] + 5, box[1] + 5, box[0] + 9, box[1] + 9), fill=(8, 10, 18))
            d.rectangle((box[2] - 9, box[1] + 5, box[2] - 5, box[1] + 9), fill=(8, 10, 18))
        if self.ship_bullet:
            bx, by = self.ship_bullet
            d.rectangle((bx * cell + cell // 2 - 2, by * cell + 3, bx * cell + cell // 2 + 2, (by + 1) * cell - 3), fill=(240, 240, 120))
        for bx, by in self.alien_bullets:
            d.rectangle((bx * cell + cell // 2 - 2, by * cell + 3, bx * cell + cell // 2 + 2, (by + 1) * cell - 3), fill=(240, 90, 80))
        sx, sy = self.ship_x * cell, self.ship_y * cell
        d.polygon([(sx + cell // 2, sy + 3), (sx + 3, sy + cell - 4), (sx + cell - 3, sy + cell - 4)], fill=(110, 180, 245))
        d.text((6, 4), f"wave {self.wave}  kills {self.kills}  tick {self.ticks}", fill=(220, 228, 240), font=_font(15))
        return img
