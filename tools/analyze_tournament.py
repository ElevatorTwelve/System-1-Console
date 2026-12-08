#!/usr/bin/env python3
"""Aggregate decision-game tournament results into JSON and Markdown."""
from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def median(values: list[float]) -> float | None:
    return round(statistics.median(values), 6) if values else None


def mean(values: list[float]) -> float | None:
    return round(statistics.mean(values), 6) if values else None


def episode_metrics(path: Path) -> dict:
    trace = json.loads(path.read_text())
    latencies = [float(s.get("latency_s") or 0) for s in trace.get("steps", [])
                 if s.get("returned_model") != "seeded-opening"]
    return {
        "median_latency_s": median(latencies),
        "p95_latency_s": round(sorted(latencies)[max(0, int(0.95 * len(latencies)) - 1)], 6) if latencies else None,
        "invalid_steps": sum(1 for s in trace.get("steps", []) if s.get("error")),
        "invalid_picks": sum(1 for s in trace.get("steps", []) if s.get("valid_pick") is False),
        "forced_moves": sum(1 for s in trace.get("steps", []) if s.get("returned_model") == "forced-legal-move"),
        "timeout_steps": sum(1 for s in trace.get("steps", []) if s.get("timeout")),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="results/tournament-v1")
    ap.add_argument("--out-json", default="")
    ap.add_argument("--out-md", default="")
    args = ap.parse_args()
    root = Path(args.root)
    if not root.is_absolute():
        root = ROOT / root
    ledger = root / "tournament.jsonl"
    rows = [json.loads(line) for line in ledger.read_text().splitlines() if line.strip()]
    # If a resumable run appended duplicates, keep the last record per episode.
    deduped = {}
    for row in rows:
        deduped[row.get("episode") or row.get("run_id")] = row
    rows = list(deduped.values())

    for row in rows:
        episode = row.get("episode")
        if episode and Path(episode).is_file():
            row.update(episode_metrics(Path(episode)))

    groups: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    head_to_head: dict[tuple[str, str, str, str], Counter] = defaultdict(Counter)
    for row in rows:
        players = row.get("players") or {}
        if row["game"] in {"snake", "minesweeper", "invaders"}:
            groups[(row["game"], row["mode"], str(players.get("player")))].append(row)
        else:
            for side, model in players.items():
                groups[(row["game"], row["mode"], str(model))].append(row)
            final = row.get("final") or {}
            winner_side = final.get("winner")
            if row["game"] == "chess":
                pair = (str(players.get("white")), str(players.get("black")))
            else:
                pair = (str(players.get("black")), str(players.get("white")))
            key = (row["game"], row["mode"], pair[0], pair[1])
            if winner_side in ("white", "black"):
                winner_model = players.get(winner_side)
                head_to_head[key][str(winner_model)] += 1
            else:
                head_to_head[key]["draw"] += 1

    summary: dict[str, dict] = {}
    for (game, mode, model), part in sorted(groups.items()):
        finals = [r.get("final") or {} for r in part]
        entry = {
            "runs": len(part),
            "errors": sum(r.get("status") == "error" for r in part),
            "provider_error_runs": sum(1 for r in part
                                       if (r.get("final") or {}).get("termination") == "provider_error"
                                       or (r.get("final") or {}).get("death_cause") == "provider_error"),
            "timeout_steps": sum(int(r.get("timeout_steps") or 0) for r in part),
            "invalid_picks": sum(int(r.get("invalid_picks") or 0) for r in part),
            "forced_moves": sum(int(r.get("forced_moves") or 0) for r in part),
            "decision_calls": sum(int(r.get("decision_calls") or 0) for r in part),
            "median_latency_s": median([float(r["median_latency_s"]) for r in part if r.get("median_latency_s") is not None]),
            "input_tokens_total": sum(int(r.get("input_tokens_total") or 0) for r in part),
            "output_tokens_total": sum(int(r.get("output_tokens_total") or 0) for r in part),
            "cost_usd_total": round(sum(float(r.get("cost_usd_total") or 0) for r in part), 8),
            "wall_seconds_total": round(sum(float(r.get("wall_seconds") or 0) for r in part), 3),
        }
        if game in {"snake", "minesweeper"}:
            finals = [f for f in finals
                      if f.get("death_cause") != "provider_error"]
        if game == "snake":
            entry.update({
                "mean_score": mean([float(f.get("score", 0)) for f in finals]),
                "mean_foods": mean([float(f.get("foods", 0)) for f in finals]),
                "mean_length": mean([float(f.get("length", 0)) for f in finals]),
                "mean_steps": mean([float(f.get("steps", 0)) for f in finals]),
                "death_causes": dict(Counter(str(f.get("death_cause")) for f in finals)),
            })
        elif game == "invaders":
            alive_runs = [f for f in finals if f.get("death_cause") != "provider_error"]
            entry.update({
                "mean_score": mean([float(f.get("score", 0)) for f in alive_runs]),
                "mean_kills": mean([float(f.get("kills", 0)) for f in alive_runs]),
                "mean_accuracy": mean([float(f.get("accuracy", 0)) for f in alive_runs]),
                "mean_ticks": mean([float(f.get("ticks", 0)) for f in alive_runs]),
                "mean_wasted_fires": mean([float(f.get("wasted_fires", 0)) for f in alive_runs]),
                "waves_reached_max": max([int(f.get("wave", 0)) for f in alive_runs], default=0),
                "death_causes": dict(Counter(str(f.get("death_cause")) for f in alive_runs)),
            })
        elif game == "minesweeper":
            entry.update({
                "wins": sum(bool(f.get("won")) for f in finals),
                "mean_revealed": mean([float(f.get("revealed", 0)) for f in finals]),
                "mean_steps": mean([float(f.get("steps", 0)) for f in finals]),
                "mean_score": mean([float(f.get("score", 0)) for f in finals]),
                "mean_forced_safe_picks": mean([float(f.get("forced_safe_picks", 0)) for f in finals]),
                "mean_guess_picks": mean([float(f.get("guess_picks", 0)) for f in finals]),
                "fatal_picks": dict(Counter(str(f.get("fatal_pick")) for f in finals if f.get("fatal_pick"))),
            })
        else:
            wins = draws = losses = 0
            for row, final in zip(part, finals):
                if final.get("termination") == "provider_error":
                    continue
                players = row.get("players") or {}
                winner_side = final.get("winner")
                if winner_side is None:
                    if final.get("termination") and not str(final.get("termination")).startswith("illegal"):
                        draws += 1
                    else:
                        losses += 1
                elif players.get(winner_side) == model:
                    wins += 1
                else:
                    losses += 1
            decided = wins + draws + losses
            entry.update({"wins": wins, "draws": draws, "losses": losses,
                          "win_rate": round(wins / decided, 6) if decided else 0.0,
                          "points_rate": round((wins + 0.5 * draws) / decided, 6) if decided else 0.0})
            if game == "chess":
                def material_for(row, f):
                    bal = float(f.get("material_balance_white", 0))
                    return bal if (row.get("players") or {}).get("white") == model else -bal
                entry["mean_material_for"] = mean([material_for(r, f) for r, f in zip(part, finals)
                                                   if f.get("termination") != "provider_error"])
            if game == "go":
                entry["mean_margin_for"] = mean([
                    (float(f.get("margin", 0)) if (f.get("winner") and (row.get("players") or {}).get(f.get("winner")) == model)
                     else -float(f.get("margin", 0)) if f.get("winner") else 0.0)
                    for row, f in zip(part, finals)])
        summary[f"{game}|{mode}|{model}"] = entry

    report = {
        "episodes": len(rows),
        "groups": summary,
        "head_to_head": {f"{g}|{m}|{a} vs {b}": dict(v) for (g, m, a, b), v in sorted(head_to_head.items())},
    }
    out_json = Path(args.out_json) if args.out_json else root / "analysis.json"
    if not out_json.is_absolute():
        out_json = ROOT / out_json
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, indent=2) + "\n")

    lines = ["# Decision Games Tournament Summary", "",
             "| Game | Mode | Model | Runs | Main score | Errors | Median latency | Cost |",
             "|---|---|---|---:|---|---:|---:|---:|"]
    for key, entry in summary.items():
        game, mode, model = key.split("|", 2)
        main_score = entry.get("mean_score", entry.get("points_rate", entry.get("win_rate", "")))
        if isinstance(main_score, float):
            main_score = round(main_score, 4)
        lines.append(f"| {game} | {mode} | {model} | {entry['runs']} | {main_score} | {entry['errors']} | {entry['median_latency_s']} s | ${entry['cost_usd_total']:.6f} |")
    lines += ["", "See `analysis.json` for per-group detail and head-to-head records.", ""]
    out_md = Path(args.out_md) if args.out_md else root / "SUMMARY.md"
    if not out_md.is_absolute():
        out_md = ROOT / out_md
    out_md.write_text("\n".join(lines))
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
