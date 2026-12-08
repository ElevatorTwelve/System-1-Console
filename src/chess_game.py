"""Chess episode wrapper around the sourced python-chess rules engine."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vendor"))

import chess  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
LABELS = {chess.PAWN: "P", chess.KNIGHT: "N", chess.BISHOP: "B", chess.ROOK: "R", chess.QUEEN: "Q", chess.KING: "K"}


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


class ChessEpisode:
    def __init__(self, fen: str | None = None, max_plies: int = 80) -> None:
        self.board = chess.Board(fen) if fen else chess.Board()
        self.max_plies = max_plies
        self.plies = 0
        self.captures = 0
        self.checks = 0
        self.invalid = 0
        self.termination = ""

    @property
    def done(self) -> bool:
        return bool(self.termination) or self.board.is_game_over() or self.plies >= self.max_plies

    def side(self) -> str:
        return "white" if self.board.turn == chess.WHITE else "black"

    def legal_moves(self) -> list[chess.Move]:
        return list(self.board.legal_moves)

    def legal_actions(self) -> list[str]:
        return [move.uci() for move in self.legal_moves()]

    def move_descriptions(self) -> dict[str, str]:
        out = {}
        for move in self.legal_moves():
            san = self.board.san(move)
            capture = self.board.is_capture(move)
            board = self.board.copy(stack=False)
            board.push(move)
            note = "capture" if capture else "quiet move"
            if board.is_checkmate():
                note += ", checkmate"
            elif board.is_check():
                note += ", gives check"
            if move.promotion:
                note += f", promotes to {LABELS[move.promotion]}"
            out[move.uci()] = f"{san}: {note}"
        return out

    def material_balance(self) -> int:
        score = 0
        for piece_type, value in VALUES.items():
            score += value * len(self.board.pieces(piece_type, chess.WHITE))
            score -= value * len(self.board.pieces(piece_type, chess.BLACK))
        return score

    def step(self, uci: str) -> dict:
        if self.done:
            return self.result("already_terminal", uci)
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            move = None
        if move is None or move not in self.board.legal_moves:
            self.invalid += 1
            self.termination = f"illegal_move:{self.side()}"
            return self.result("illegal_move", uci)
        if self.board.is_capture(move):
            self.captures += 1
        san = self.board.san(move)
        self.board.push(move)
        self.plies += 1
        if self.board.is_check():
            self.checks += 1
        if self.board.is_checkmate():
            self.termination = f"checkmate:{'white' if self.board.turn == chess.BLACK else 'black'}"
        elif self.board.is_stalemate():
            self.termination = "stalemate"
        elif self.board.is_insufficient_material():
            self.termination = "insufficient_material"
        elif self.board.is_seventyfive_moves() or self.board.is_fivefold_repetition():
            self.termination = "draw_rule"
        elif self.plies >= self.max_plies:
            self.termination = "ply_limit"
        return self.result(san, uci)

    def pass_turn(self) -> dict:
        """Lose the turn without moving (timeout). Opponent moves again.

        There is no legal pass while in check; that one case forfeits.
        """
        if self.done:
            return self.result("already_terminal", "")
        self.plies += 1
        if self.board.is_check():
            self.termination = f"timeout_forfeit:{self.side()}"
            return self.result("timeout_forfeit", "")
        self.board.push(chess.Move.null())
        if self.board.is_seventyfive_moves() or self.board.is_fivefold_repetition():
            self.termination = "draw_rule"
        elif self.plies >= self.max_plies:
            self.termination = "ply_limit"
        return self.result("timeout_pass", "")

    def result(self, event: str, action: str = "") -> dict:
        outcome = self.board.outcome() if self.board.is_game_over() else None
        winner = None
        if outcome and outcome.winner is not None:
            winner = "white" if outcome.winner == chess.WHITE else "black"
        if self.termination.startswith(("illegal_move", "timeout_forfeit")):
            winner = "black" if self.termination.endswith("white") else "white"
        return {
            "event": event, "action": action, "done": self.done,
            "plies": self.plies, "captures": self.captures,
            "checks": self.checks, "invalid": self.invalid,
            "material_balance_white": self.material_balance(),
            "termination": self.termination or (str(outcome.termination) if outcome else ""),
            "winner": winner,
            "fen": self.board.fen(),
        }

    @staticmethod
    def _draw_piece_icon(d: ImageDraw.ImageDraw, box: tuple[int, int, int, int], piece: chess.Piece) -> None:
        x0, y0, x1, y1 = box
        w, h = x1 - x0, y1 - y0
        fill = (250, 248, 240) if piece.color == chess.WHITE else (28, 28, 30)
        edge = (25, 25, 25) if piece.color == chess.WHITE else (245, 245, 245)
        accent = (35, 35, 35) if piece.color == chess.WHITE else (235, 235, 235)
        cx = (x0 + x1) // 2
        base_y = y1 - h * 0.16
        # Shared base
        d.rounded_rectangle((x0 + w * 0.24, base_y - h * 0.08, x1 - w * 0.24, base_y), radius=3, fill=fill, outline=edge, width=2)
        kind = piece.piece_type
        if kind == chess.PAWN:
            d.ellipse((cx - w * 0.15, y0 + h * 0.18, cx + w * 0.15, y0 + h * 0.48), fill=fill, outline=edge, width=2)
            d.polygon([(cx - w * 0.19, base_y - h * 0.08), (cx + w * 0.19, base_y - h * 0.08),
                       (cx + w * 0.10, y0 + h * 0.46), (cx - w * 0.10, y0 + h * 0.46)], fill=fill, outline=edge)
        elif kind == chess.KNIGHT:
            # Horse-head profile facing left, with ear and muzzle.
            pts = [
                (cx - w * 0.20, base_y - h * 0.08), (cx - w * 0.18, y0 + h * 0.42),
                (cx - w * 0.30, y0 + h * 0.34), (cx - w * 0.08, y0 + h * 0.16),
                (cx + w * 0.02, y0 + h * 0.08), (cx + w * 0.10, y0 + h * 0.20),
                (cx + w * 0.24, y0 + h * 0.28), (cx + w * 0.18, y0 + h * 0.42),
                (cx + w * 0.05, y0 + h * 0.40), (cx + w * 0.12, base_y - h * 0.08),
            ]
            d.polygon(pts, fill=fill, outline=edge)
            d.ellipse((cx - w * 0.12, y0 + h * 0.25, cx - w * 0.04, y0 + h * 0.33), fill=accent)
        elif kind == chess.BISHOP:
            d.polygon([(cx, y0 + h * 0.10), (cx + w * 0.20, base_y - h * 0.08),
                       (cx - w * 0.20, base_y - h * 0.08)], fill=fill, outline=edge)
            d.ellipse((cx - w * 0.06, y0 + h * 0.05, cx + w * 0.06, y0 + h * 0.17), fill=fill, outline=edge, width=2)
            d.line((cx - w * 0.08, y0 + h * 0.43, cx + w * 0.08, y0 + h * 0.28), fill=accent, width=3)
        elif kind == chess.ROOK:
            # Castle tower with battlements.
            left, right, top = cx - w * 0.22, cx + w * 0.22, y0 + h * 0.18
            d.rectangle((left, top + h * 0.12, right, base_y - h * 0.08), fill=fill, outline=edge, width=2)
            for i in range(3):
                bx = left + i * (w * 0.44 / 3)
                d.rectangle((bx, top, bx + w * 0.10, top + h * 0.16), fill=fill, outline=edge, width=2)
            d.rectangle((cx - w * 0.05, y0 + h * 0.48, cx + w * 0.05, base_y - h * 0.10), fill=accent)
        elif kind == chess.QUEEN:
            pts = [(cx - w * 0.24, base_y - h * 0.08), (cx - w * 0.24, y0 + h * 0.28),
                   (cx - w * 0.12, y0 + h * 0.44), (cx, y0 + h * 0.18),
                   (cx + w * 0.12, y0 + h * 0.44), (cx + w * 0.24, y0 + h * 0.28),
                   (cx + w * 0.24, base_y - h * 0.08)]
            d.polygon(pts, fill=fill, outline=edge)
            for dx in (-0.24, 0, 0.24):
                d.ellipse((cx + w * dx - 4, y0 + h * 0.12, cx + w * dx + 4, y0 + h * 0.12 + 8), fill=fill, outline=edge, width=1)
            d.ellipse((cx - 4, y0 + h * 0.48, cx + 4, y0 + h * 0.48 + 8), fill=accent)
        elif kind == chess.KING:
            pts = [(cx - w * 0.23, base_y - h * 0.08), (cx - w * 0.20, y0 + h * 0.30),
                   (cx - w * 0.08, y0 + h * 0.42), (cx, y0 + h * 0.26),
                   (cx + w * 0.08, y0 + h * 0.42), (cx + w * 0.20, y0 + h * 0.30),
                   (cx + w * 0.23, base_y - h * 0.08)]
            d.polygon(pts, fill=fill, outline=edge)
            d.line((cx, y0 + h * 0.08, cx, y0 + h * 0.22), fill=edge, width=4)
            d.line((cx - w * 0.07, y0 + h * 0.14, cx + w * 0.07, y0 + h * 0.14), fill=edge, width=4)

    def render(self, cell: int = 64) -> Image.Image:
        margin = 34
        footer = 36
        size = cell * 8 + margin * 2
        img = Image.new("RGB", (size, size + footer), (238, 235, 226))
        d = ImageDraw.Draw(img)
        for rank in range(8):
            for file in range(8):
                square = chess.square(file, 7 - rank)
                color = (240, 217, 181) if (file + rank) % 2 == 0 else (181, 136, 99)
                box = (margin + file * cell, margin + rank * cell,
                       margin + (file + 1) * cell, margin + (rank + 1) * cell)
                d.rectangle(box, fill=color)
                piece = self.board.piece_at(square)
                if piece:
                    self._draw_piece_icon(d, box, piece)
        for i in range(8):
            d.text((margin + i * cell + 24, 5), chr(97 + i), fill=(25, 25, 25), font=_font(22))
            d.text((6, margin + i * cell + 20), str(8 - i), fill=(25, 25, 25), font=_font(22))
        if self.board.is_checkmate():
            status = f"CHECKMATE - {'Black' if self.board.turn == chess.WHITE else 'White'} wins"
        elif self.board.is_game_over():
            status = "GAME OVER - draw"
        else:
            status = f"{self.side().upper()} TO MOVE" + (" - CHECK" if self.board.is_check() else "")
        d.text((margin, size + 7), status, fill=(25, 25, 25), font=_font(22))
        return img

    def text_state(self) -> str:
        return (f"Chess position. Side to move: {self.side()}.\nFEN: {self.board.fen()}\n"
                f"Board rows from rank 8 to rank 1; uppercase is White:\n{self.board}\n"
                f"Legal moves (UCI): {', '.join(self.legal_actions())}")
