# System-1-Console — task runner. Install `just`: https://github.com/casey/just
# `just` with no arguments shows this list.

py := ".venv/bin/python"

# Show the recipes
default:
    @just --list --unsorted

# Create .venv, install dependencies, and make a local .env from the example
install:
    python3 -m venv .venv
    {{py}} -m pip install --quiet --upgrade pip
    {{py}} -m pip install --quiet -r requirements.txt
    @test -f .env || (cp .env.example .env && echo "Made .env from .env.example. Add your keys there. Never commit it.")
    @echo "Done. Try: just run snake heuristic"

# game: snake | minesweeper | invaders | chess | go     mode: baseline | optimized
# Chess and Go need two players: <model> plays White (chess) or Black (go) against [opponent].
# Run one episode: just run <game> <model> [mode] [seed] [opponent]
run game="snake" model="heuristic" mode="baseline" seed="1" opponent="heuristic":
    #!/usr/bin/env bash
    set -euo pipefail
    out="results/run-{{game}}-{{model}}-{{mode}}-seed{{seed}}"
    case "{{game}}" in
      snake|minesweeper|invaders)
        {{py}} src/run_episode.py --game {{game}} --player {{model}} --mode {{mode}} --seed {{seed}} --out "$out" ;;
      chess)
        {{py}} src/run_episode.py --game chess --white {{model}} --black {{opponent}} --mode {{mode}} --seed {{seed}} --max-plies 120 --out "$out-vs-{{opponent}}" ;;
      go)
        {{py}} src/run_episode.py --game go --black {{model}} --white {{opponent}} --mode {{mode}} --seed {{seed}} --board-size 9 --out "$out-vs-{{opponent}}" ;;
      *) echo "Unknown game '{{game}}'. Use: snake, minesweeper, invaders, chess, go." >&2; exit 2 ;;
    esac

# --- Shortcuts, one per game ---

# Snake with one model
snake model="heuristic" mode="baseline" seed="1": (run "snake" model mode seed)
# Minesweeper with one model
minesweeper model="heuristic" mode="baseline" seed="1": (run "minesweeper" model mode seed)
# Space Invaders with one model
invaders model="heuristic" mode="baseline" seed="1": (run "invaders" model mode seed)
# Chess: White against Black
chess white="heuristic" black="heuristic" mode="baseline" seed="1": (run "chess" white mode seed black)
# Go: Black against White
go black="heuristic" white="heuristic" mode="baseline" seed="1": (run "go" black mode seed white)

# Run every game once with the free scripted player (no keys, no cost)
demo:
    just run snake heuristic
    just run minesweeper heuristic
    just run invaders heuristic
    just run chess heuristic
    just run go heuristic

# List the model names that `just run` accepts
models:
    @echo "heuristic   scripted player, free, no key"
    @echo "jev         needs JEV_API_KEY"
    @echo "microsoft   needs OPENROUTER_API_KEY"
    @echo "google      needs OPENROUTER_API_KEY"
    @echo "clef-flash  needs OPENROUTER_API_KEY"
    @echo "clef-large  needs OPENROUTER_API_KEY"
    @echo "thx-direct  needs THX02_BASE_URL and THX_API_KEY (self-hosted)"
    @echo "qwen        needs QWEN_BASE_URL (self-hosted)"

# Run the tests
test:
    {{py}} -m unittest discover -s tests

# Start the local live viewer (loopback only). Stop it with Ctrl-C.
viewer port="8765":
    DECISION_GAMES_PORT={{port}} {{py}} server.py

# Show the tournament plan without calling any model
tournament-plan models="heuristic" seeds="1,2" out="results/my-tournament":
    {{py}} src/run_tournament.py --dry-run --models {{models}} --modes baseline --seeds {{seeds}} --out {{out}}

# Summarise a finished tournament folder
analyze root:
    {{py}} tools/analyze_tournament.py --root {{root}}
