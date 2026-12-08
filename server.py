#!/usr/bin/env python3
"""Local live-run server for decision games.

Binds to loopback by default. Model credentials stay in server process
environment and are never sent to the browser.
"""
from __future__ import annotations

import io
import json
import mimetypes
import os
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

PROJECT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT / "src"))
sys.path.insert(0, str(PROJECT / "vendor"))

from local_config import load_dotenv  # noqa: E402
from players import make_player  # noqa: E402
from run_episode import effective_spec, run_chess, run_go, run_invaders, run_mines, run_snake  # noqa: E402


def backend_errors(config: dict) -> list[str]:
    """Fail before creating a scorecard row when a local backend is down."""
    specs: list[str] = []
    if config["game"] in ADVERSARIAL:
        specs = [effective_spec(str(config.get("white", "")), config["mode"]),
                 effective_spec(str(config.get("black", "")), config["mode"])]
    else:
        specs = [effective_spec(str(config.get("player", "")), config["mode"])]
    errors: list[str] = []
    for spec in sorted(set(specs)):
        if spec == "heuristic":
            continue
        try:
            player = make_player(spec)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{spec}: {type(exc).__name__}: {exc}")
            continue
        if player is None:
            continue
        if spec.startswith("thx") or spec == "qwen":
            endpoint = getattr(player, "endpoint", "")
            parsed = urlparse(endpoint)
            health = f"{parsed.scheme}://{parsed.netloc}/health"
            try:
                with urllib.request.urlopen(health, timeout=2) as response:
                    if response.status != 200:
                        raise RuntimeError(f"health HTTP {response.status}")
            except Exception as exc:  # noqa: BLE001
                errors.append(
                    f"{spec} backend unavailable at {endpoint} ({type(exc).__name__}). "
                    "Start the isolated THX/Qwen lab and its SSH tunnel before running.")
            if spec.startswith("thx") and not getattr(player, "key", ""):
                errors.append("thx: THX_API_KEY is not loaded in the game server process.")
        elif not getattr(player, "key", ""):
            errors.append(f"{spec}: API key is not loaded in the game server process.")
    return errors

load_dotenv(str(PROJECT / ".env"))
RESULTS = PROJECT / "results"
LEDGER = RESULTS / "scorecard.jsonl"
STATIC_ROOTS = ("web", "results")
MODELS = ["jev", "microsoft", "google", "clef-flash", "clef-large", "thx", "qwen", "heuristic"]
ADVERSARIAL = {"chess", "go"}


class Job:
    def __init__(self, config: dict) -> None:
        self.id = uuid.uuid4().hex[:10]
        self.config = config
        self.status = "queued"
        self.created_at = datetime.now(timezone.utc).isoformat()
        self.frame_png: bytes | None = None
        self.frame_index = -1
        self.steps: list[dict] = []
        self.final: dict | None = None
        self.error = ""
        self.out_dir: Path | None = None
        self.lock = threading.Lock()

    def on_frame(self, image) -> None:
        buf = io.BytesIO()
        image.save(buf, format="PNG", optimize=True)
        with self.lock:
            self.frame_png = buf.getvalue()
            self.frame_index += 1

    def on_step(self, record: dict) -> None:
        with self.lock:
            self.steps.append(record)

    def snapshot(self) -> dict:
        with self.lock:
            steps = list(self.steps)
            frame_index = self.frame_index
        latencies = sorted(float(s["latency_s"]) for s in steps)
        return {
            "id": self.id,
            "status": self.status,
            "config": self.config,
            "created_at": self.created_at,
            "frame_index": frame_index,
            "frame_url": f"/api/runs/{self.id}/frame.png" if frame_index >= 0 else None,
            "steps": steps,
            "final": self.final,
            "error": self.error,
            "replay_url": f"/results/{self.out_dir.name}/replay.html" if self.out_dir and self.status == "done" else None,
            "median_latency_s": round(statistics.median(latencies), 6) if latencies else None,
            "input_tokens_total": sum(int(s["input_tokens"] or 0) for s in steps),
            "output_tokens_total": sum(int(s["output_tokens"] or 0) for s in steps),
            "cost_usd_total": round(sum(float(s["cost_usd"] or 0.0) for s in steps), 8),
        }


JOBS: dict[str, Job] = {}
JOBS_LOCK = threading.Lock()
ACTIVE_JOB: str | None = None


def run_job(job: Job) -> None:
    global ACTIVE_JOB
    cfg = job.config
    game, mode = cfg["game"], cfg["mode"]
    seed = int(cfg["seed"])
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    label = cfg.get("black", cfg.get("player", "player")) if game in ADVERSARIAL else cfg.get("player", "player")
    out = RESULTS / f"live-{stamp}-{game}-{label}-{job.id[:6]}"
    job.out_dir = out
    job.status = "running"
    try:
        if game == "snake":
            spec = effective_spec(cfg["player"], mode)
            trace = run_snake(make_player(spec), spec, seed, 300, out, mode, job.on_frame, job.on_step)
        elif game == "minesweeper":
            spec = effective_spec(cfg["player"], mode)
            trace = run_mines(make_player(spec), spec, seed, 300, out, mode, job.on_frame, job.on_step)
        elif game == "invaders":
            spec = effective_spec(cfg["player"], mode)
            trace = run_invaders(make_player(spec), spec, seed, 600, out, mode, job.on_frame, job.on_step)
        elif game == "go":
            specs = {side: effective_spec(cfg[side], mode) for side in ("black", "white")}
            players = {side: make_player(spec) for side, spec in specs.items()}
            trace = run_go(players, specs, seed, int(cfg.get("board_size", 9)), 200, out, mode, job.on_frame, job.on_step)
        else:
            specs = {side: effective_spec(cfg[side], mode) for side in ("white", "black")}
            players = {side: make_player(spec) for side, spec in specs.items()}
            trace = run_chess(players, specs, seed, 80, out, mode, job.on_frame, job.on_step)
        job.final = trace["final"]
        job.status = "done"
        append_scorecard(job, trace)
    except Exception as exc:  # noqa: BLE001
        job.status = "error"
        job.error = f"{type(exc).__name__}: {exc}"
    finally:
        with JOBS_LOCK:
            if ACTIVE_JOB == job.id:
                ACTIVE_JOB = None


def outcome_text(trace: dict) -> str:
    final = trace["final"]
    if trace["game"] == "snake":
        return f"score {final['score']} · foods {final['foods']} · length {final['length']} · {final['death_cause']}"
    if trace["game"] == "minesweeper":
        return f"revealed {final['revealed']}/{final['safe_total']} · {'won' if final['won'] else final['death_cause']}"
    if trace["game"] == "invaders":
        return (f"score {final['score']} · kills {final['kills']} · acc {final['accuracy']:.2f} · "
                f"wave {final['wave']} · {final['death_cause']}")
    if trace["game"] == "chess":
        return f"winner {final.get('winner') or 'draw'} · {final['termination']} · material {final['material_balance_white']}"
    return f"winner {final.get('winner')} · margin {final['margin']} · B {final['black_score']} / W {final['white_score']}"


def append_scorecard(job: Job, trace: dict) -> None:
    steps = trace["steps"]
    latencies = sorted(float(s["latency_s"]) for s in steps)
    record = {
        "run_id": job.id,
        "created_at": job.created_at,
        "game": trace["game"],
        "mode": trace.get("mode", job.config.get("mode")),
        "seed": trace["seed"],
        "players": trace["player"],
        "outcome": outcome_text(trace),
        "final": trace["final"],
        "decision_calls": trace["decision_calls"],
        "median_latency_s": round(statistics.median(latencies), 6) if latencies else None,
        "decision_latency_s_total": trace["decision_latency_s_total"],
        "input_tokens_total": trace["input_tokens_total"],
        "output_tokens_total": trace["output_tokens_total"],
        "cost_usd_total": trace["cost_usd_total"],
        "replay": f"results/{job.out_dir.name}/replay.html" if job.out_dir else None,
    }
    RESULTS.mkdir(parents=True, exist_ok=True)
    with LEDGER.open("a") as f:
        f.write(json.dumps(record) + "\n")


def load_scorecard() -> list[dict]:
    rows: list[dict] = []
    seen_runs: set[str] = set()
    if LEDGER.is_file():
        for line in LEDGER.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                rows.append(row)
                seen_runs.add(str(row.get("replay")))
    # Include pre-existing CLI episodes, de-duplicated by replay path.
    for episode in sorted(RESULTS.glob("*/episode.json")):
        replay = f"results/{episode.parent.name}/replay.html"
        if replay in seen_runs:
            continue
        trace = json.loads(episode.read_text())
        steps = trace.get("steps", [])
        latencies = sorted(float(s.get("latency_s", 0)) for s in steps)
        rows.append({
            "run_id": episode.parent.name,
            "created_at": datetime.fromtimestamp(episode.stat().st_mtime, timezone.utc).isoformat(),
            "game": trace.get("game"),
            "mode": trace.get("mode", "baseline"),
            "seed": trace.get("seed"),
            "players": trace.get("player"),
            "outcome": outcome_text(trace),
            "final": trace.get("final"),
            "decision_calls": trace.get("decision_calls", len(steps)),
            "median_latency_s": round(statistics.median(latencies), 6) if latencies else None,
            "decision_latency_s_total": trace.get("decision_latency_s_total"),
            "input_tokens_total": trace.get("input_tokens_total"),
            "output_tokens_total": trace.get("output_tokens_total"),
            "cost_usd_total": trace.get("cost_usd_total"),
            "replay": replay,
        })
    return sorted(rows, key=lambda row: row.get("created_at") or "")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def local_request(self) -> bool:
        """Accept only requests addressed to this loopback server, from its own pages.

        A Host check stops DNS-rebinding pages; an Origin check stops other sites
        from starting runs. Both are needed because runs can call paid providers.
        """
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host", "") not in hosts:
            return False
        origin = self.headers.get("Origin")
        return origin is None or origin in {f"http://{h}" for h in hosts}

    def do_GET(self) -> None:
        if not self.local_request():
            self.send_error(403)
            return
        parsed = urlparse(self.path)
        if parsed.path == "/api/models":
            self.send_json({"models": MODELS})
            return
        if parsed.path == "/api/scorecard":
            self.send_json({"rows": load_scorecard()})
            return
        if parsed.path.startswith("/api/runs/"):
            parts = parsed.path.strip("/").split("/")
            job = JOBS.get(parts[2]) if len(parts) >= 3 else None
            if job is None:
                self.send_json({"error": "run not found"}, 404)
                return
            if len(parts) == 4 and parts[3] == "frame.png":
                with job.lock:
                    frame = job.frame_png
                if frame is None:
                    self.send_json({"error": "no frame yet"}, 404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(frame)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(frame)
                return
            self.send_json(job.snapshot())
            return
        self.serve_static(parsed.path)

    def do_POST(self) -> None:
        global ACTIVE_JOB
        if not self.local_request():
            self.send_json({"error": "forbidden"}, 403)
            return
        if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            self.send_json({"error": "Content-Type must be application/json"}, 415)
            return
        if self.path != "/api/runs":
            self.send_json({"error": "not found"}, 404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 64 * 1024:
            self.send_json({"error": "invalid body"}, 400)
            return
        try:
            config = json.loads(self.rfile.read(length))
        except Exception:
            self.send_json({"error": "invalid JSON"}, 400)
            return
        game = config.get("game")
        mode = config.get("mode")
        if game not in {"snake", "minesweeper", "chess", "go", "invaders"} or mode not in {"baseline", "optimized"}:
            self.send_json({"error": "invalid game or mode"}, 400)
            return
        selected = [config.get("player"), config.get("white"), config.get("black")]
        if any(spec is not None and spec not in MODELS for spec in selected):
            self.send_json({"error": "invalid model"}, 400)
            return
        errors = backend_errors(config)
        if errors:
            self.send_json({"error": "Backend unavailable: " + " ".join(errors)}, 503)
            return
        with JOBS_LOCK:
            if ACTIVE_JOB is not None:
                self.send_json({"error": "another live run is active", "run_id": ACTIVE_JOB}, 409)
                return
            job = Job(config)
            JOBS[job.id] = job
            ACTIVE_JOB = job.id
        threading.Thread(target=run_job, args=(job,), daemon=True).start()
        self.send_json({"id": job.id, "status": job.status}, 202)

    def serve_static(self, raw_path: str) -> None:
        path = unquote(raw_path)
        if path in {"", "/"}:
            path = "/web/"
        parts = [p for p in path.split("/") if p]
        # Only the viewer pages and episode outputs are public. Never serve dotfiles
        # (.env, .git) or source: the project root also holds local secrets.
        if not parts or parts[0] not in STATIC_ROOTS or any(p.startswith(".") for p in parts):
            self.send_error(403)
            return
        target = (PROJECT / "/".join(parts)).resolve()
        if not any((PROJECT / root).resolve() in (target, *target.parents) for root in STATIC_ROOTS):
            self.send_error(403)
            return
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            self.send_error(404)
            return
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(target.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    port = int(os.environ.get("DECISION_GAMES_PORT", "8765"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Decision Games on http://127.0.0.1:{port}/web/", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
