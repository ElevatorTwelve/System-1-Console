#!/usr/bin/env python3
"""Run the four-game model tournament with paired seeds and resumable output."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import sys
import threading
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))
sys.path.insert(0, str(PROJECT / "vendor"))

from local_config import load_dotenv  # noqa: E402
from players import make_player  # noqa: E402
from run_episode import effective_spec, run_chess, run_go, run_invaders, run_mines, run_snake  # noqa: E402

DEFAULT_MODELS = ["jev", "microsoft", "google", "clef-flash", "clef-large", "thx"]
SINGLE_GAMES = ("snake", "minesweeper", "invaders")
ADVERSARIAL_GAMES = ("chess", "go")


def outcome_text(game: str, final: dict) -> str:
    if game == "snake":
        return (f"score {final['score']} · foods {final['foods']} · length {final['length']} · "
                f"steps {final['steps']} · {final['death_cause']}")
    if game == "minesweeper":
        return (f"score {final['score']} · revealed {final['revealed']}/{final['safe_total']} · "
                f"steps {final['steps']} · {'won' if final['won'] else final['death_cause']}")
    if game == "invaders":
        return (f"score {final['score']} · kills {final['kills']} · acc {final['accuracy']} · "
                f"wave {final['wave']} · ticks {final['ticks']} · {final['death_cause']}")
    if game == "chess":
        return (f"winner {final.get('winner') or 'draw'} · {final['termination']} · plies {final['plies']} · "
                f"material {final['material_balance_white']}")
    return (f"winner {final.get('winner')} · margin {final['margin']} · "
            f"B {final['black_score']} / W {final['white_score']}")


def build_jobs(models: list[str], modes: list[str], games: list[str], seeds: list[int],
               pair_repeats: int = 1) -> list[dict]:
    jobs: list[dict] = []
    for mode in modes:
        for game in games:
            if game in SINGLE_GAMES:
                for model in models:
                    for seed in seeds:
                        jobs.append({
                            "game": game, "mode": mode, "seed": seed,
                            "players": {"player": model},
                            "slug": f"{game}-{model}-seed{seed}",
                        })
            else:
                pair_index = 0
                first_key = "black" if game == "go" else "white"
                second_key = "white" if game == "go" else "black"
                for first in models:
                    for second in models:
                        if first == second:
                            continue
                        pair_index += 1
                        for repeat in range(1, pair_repeats + 1):
                            jobs.append({
                                "game": game, "mode": mode,
                                "seed": 2000 + pair_index * 100 + repeat,
                                "players": {first_key: first, second_key: second},
                                "slug": f"{game}-{first}-vs-{second}-r{repeat}",
                                "opening": 6 if game == "chess" else 4,
                            })
    return jobs


def run_job(job: dict, root: Path, force: bool) -> dict:
    out = root / job["mode"] / job["game"] / job["slug"]
    summary_path = out / "tournament-summary.json"
    if summary_path.is_file() and not force:
        return json.loads(summary_path.read_text())
    out.mkdir(parents=True, exist_ok=True)
    mode, seed = job["mode"], int(job["seed"])
    started = time.time()
    try:
        if job["game"] in SINGLE_GAMES:
            requested = job["players"]["player"]
            spec = effective_spec(requested, mode)
            player = make_player(spec)
            if job["game"] == "snake":
                trace = run_snake(player, spec, seed, 300, out, mode)
            elif job["game"] == "invaders":
                trace = run_invaders(player, spec, seed, 600, out, mode)
            else:
                trace = run_mines(player, spec, seed, 300, out, mode)
        elif job["game"] == "go":
            specs = {side: effective_spec(spec, mode) for side, spec in job["players"].items()}
            players = {side: make_player(spec) for side, spec in specs.items()}
            trace = run_go(players, specs, seed, 9, 200, out, mode,
                           opening_moves=int(job.get("opening", 0)))
        else:
            specs = {side: effective_spec(spec, mode) for side, spec in job["players"].items()}
            players = {side: make_player(spec) for side, spec in specs.items()}
            trace = run_chess(players, specs, seed, 120, out, mode,
                              opening_plies=int(job.get("opening", 0)))
        record = {
            "status": "done", "game": job["game"], "mode": mode, "seed": seed,
            "players": dict(job["players"]), "outcome": outcome_text(job["game"], trace["final"]),
            "final": trace["final"], "decision_calls": trace["decision_calls"],
            "decision_latency_s_total": trace["decision_latency_s_total"],
            "input_tokens_total": trace["input_tokens_total"],
            "output_tokens_total": trace["output_tokens_total"],
            "cost_usd_total": trace["cost_usd_total"],
            "wall_seconds": round(time.time() - started, 3),
            "replay": str(out / "replay.html"),
            "episode": str(out / "episode.json"),
        }
    except Exception as exc:  # noqa: BLE001
        record = {
            "status": "error", "game": job["game"], "mode": mode, "seed": seed,
            "players": dict(job["players"]), "outcome": f"ERROR {type(exc).__name__}: {exc}",
            "final": None, "wall_seconds": round(time.time() - started, 3),
            "replay": None, "episode": None,
        }
    summary_path.write_text(json.dumps(record, indent=2) + "\n")
    return record


def acquire_lock(root: Path) -> Path:
    lock = root / ".tournament.lock"
    if lock.is_file():
        try:
            pid = int(lock.read_text().strip() or 0)
        except ValueError:
            pid = 0
        alive = False
        if pid > 0:
            try:
                os.kill(pid, 0)
                alive = True
            except OSError:
                alive = False
        if alive:
            raise SystemExit(f"another tournament runner (pid {pid}) already holds {lock}")
    lock.write_text(f"{os.getpid()}\n")
    return lock


def preflight(models: list[str], modes: list[str], games: list[str] | None = None) -> None:
    """One real-payload call per spec per game (real frame, real choice
    count). Catches image-size and choice-count limits before game one."""
    from chess_game import ChessEpisode
    from go_game import GoGame
    from grid_games import MinesweeperGame, SnakeGame, col_label
    from invaders_game import InvadersGame
    probes = {}
    wanted = games or ["snake", "minesweeper", "chess", "go", "invaders"]
    if "snake" in wanted:
        g = SnakeGame(seed=1); probes["snake"] = (g.text_state(), g.render(), g.legal_actions())
    if "minesweeper" in wanted:
        g = MinesweeperGame(seed=1); probes["minesweeper"] = (g.text_state(), g.render(), [col_label(x) for x in range(g.width)])
    if "chess" in wanted:
        e = ChessEpisode(); probes["chess"] = (e.text_state(), e.render(), e.legal_actions())
    if "go" in wanted:
        g = GoGame(size=9); probes["go"] = (g.text_state(), g.render(), g.legal_actions())
    if "invaders" in wanted:
        g = InvadersGame(seed=1); probes["invaders"] = (g.text_state(), g.render(), g.legal_actions())
    specs = {effective_spec(model, mode) for model in models for mode in modes}
    for spec in sorted(specs):
        player = make_player(spec)
        for game, (state, frame, actions) in probes.items():
            decision = player.decide(state, frame, actions,
                                     {a: f"Option {a}" for a in actions},
                                     "Preflight: choose one legal option.")
            status = "ok" if not decision.error else f"FAILED: {decision.error[:200]}"
            print(f"preflight {spec} {game}: {status}", flush=True)
            if decision.error:
                raise SystemExit(f"preflight failed for {spec} on {game}; fix the backend before starting")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default=",".join(DEFAULT_MODELS))
    ap.add_argument("--modes", default="baseline,optimized")
    ap.add_argument("--games", default="snake,minesweeper,chess,go,invaders")
    ap.add_argument("--seeds", default="1001,1002,1003,1004,1005,1006,1007,1008,1009,1010")
    ap.add_argument("--pair-repeats", type=int, default=1)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default="results/tournament-v1")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-preflight", action="store_true")
    args = ap.parse_args()
    load_dotenv(str(PROJECT / ".env"))
    models = [m.strip() for m in args.models.split(",") if m.strip()]
    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    games = [g.strip() for g in args.games.split(",") if g.strip()]
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    jobs = build_jobs(models, modes, games, seeds, pair_repeats=args.pair_repeats)
    root = Path(args.out)
    if not root.is_absolute():
        root = PROJECT / root
    root.mkdir(parents=True, exist_ok=True)
    print(f"jobs={len(jobs)} models={models} modes={modes} games={games} seeds={seeds}")
    if args.dry_run:
        for job in jobs[:12]:
            print(job)
        return 0
    lock_path = acquire_lock(root)
    try:
        if not args.skip_preflight:
            preflight(models, modes, games)
        return _run(args, jobs, root)
    finally:
        lock_path.unlink(missing_ok=True)


def _run(args, jobs, root) -> int:
    ledger = root / "tournament.jsonl"
    done_keys = set()
    if ledger.is_file() and not args.force:
        for line in ledger.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                done_keys.add((row.get("game"), row.get("mode"), row.get("seed"), json.dumps(row.get("players"), sort_keys=True)))
    pending = []
    for job in jobs:
        key = (job["game"], job["mode"], job["seed"], json.dumps(job["players"], sort_keys=True))
        summary_exists = (root / job["mode"] / job["game"] / job["slug"] / "tournament-summary.json").is_file()
        if args.force or (key not in done_keys and not summary_exists):
            pending.append(job)
    print(f"pending={len(pending)} skipped={len(jobs) - len(pending)}", flush=True)
    lock = threading.Lock()
    completed = 0
    pe_counts: dict[str, int] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {executor.submit(run_job, job, root, args.force): job for job in pending}
        for future in concurrent.futures.as_completed(futures):
            record = future.result()
            completed += 1
            with lock:
                with ledger.open("a") as f:
                    f.write(json.dumps(record) + "\n")
            print(f"[{completed}/{len(pending)}] {record['status']} {record['game']} {record['mode']} "
                  f"{record['players']} seed={record['seed']} {record['outcome']}", flush=True)
            final = record.get("final") or {}
            if final.get("death_cause") == "provider_error" or final.get("termination") == "provider_error":
                for model_name in (record.get("players") or {}).values():
                    pe_counts[model_name] = pe_counts.get(model_name, 0) + 1
                    if pe_counts[model_name] >= 3:
                        raise SystemExit(
                            f"ALARM: {model_name} hit {pe_counts[model_name]} provider_error episodes "
                            "(billing/backend?). Stopping; finished episodes are saved and resumable.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
