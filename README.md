![System One Console — applied game theory to Sys-1 models](media/header.jpg)

# System-1-Console

A test harness that puts **decision models** inside live games.

A decision model gets a question and a list of choices. It returns one choice. That is fast and cheap. But one frozen question does not show whether a model can *operate*: act, see the new state, act again, and live with its last mistake.

Games give us that loop. The harness shows the model the board and the legal moves. The model picks one. The game moves on. Every pick is recorded.

## Watch

| The abstract (4:21) | Game by game (3:10) |
|---|---|
| [![Can decision models operate?](media/01-poster.jpg)](media/01-can-decision-models-operate.mp4) | [![Game by game](media/02-poster.jpg)](media/02-game-by-game.mp4) |
| Why games, the rules, three tournament versions, five takeaways. | What changed in the input, what behavior moved, and the final scores. |

Click a picture to play the video. Every game board in the videos is real recorded play.

## Quick start

You need Python 3.10 or later and [`just`](https://github.com/casey/just).

```bash
git clone https://github.com/ElevatorTwelve/System-1-Console.git
cd System-1-Console
just install          # makes .venv, installs dependencies, creates .env from the example
just demo             # plays all five games with the free scripted player
```

`just demo` needs no key and costs nothing. Each run writes a folder in `results/` with the frames, `episode.json`, `episode.gif`, `episode.mp4`, and a `replay.html` that you can open in a browser.

## Run a game

```bash
just run <game> <model> [mode] [seed] [opponent]
```

| Part | Values |
|---|---|
| `game` | `snake`, `minesweeper`, `invaders`, `chess`, `go` |
| `model` | `heuristic`, `jev`, `microsoft`, `google`, `clef-flash`, `clef-large`, `thx-direct`, `qwen` |
| `mode` | `baseline` (plain rules and board) or `optimized` (adds a strategy line and a model note) |
| `seed` | a number; the same seed gives the same game |
| `opponent` | second player for `chess` and `go`; default `heuristic` |

Examples:

```bash
just run snake heuristic                 # free
just run snake jev optimized 7           # Jev plays Snake, optimized input, seed 7
just run minesweeper microsoft
just run invaders clef-flash optimized
just run chess jev baseline 1 microsoft  # Jev (White) against Microsoft (Black)
just run go microsoft baseline 1 jev     # Microsoft (Black) against Jev (White)
```

There is also one shortcut per game: `just snake jev`, `just minesweeper jev`, `just invaders jev`, `just chess jev microsoft`, `just go jev microsoft`.

Other recipes:

| Command | What it does |
|---|---|
| `just models` | Lists the model names and the key each one needs |
| `just test` | Runs the test suite |
| `just viewer` | Starts the live viewer at `http://127.0.0.1:8765/web/` |
| `just tournament-plan` | Shows a tournament plan and calls no model |
| `just analyze <folder>` | Summarises a finished tournament folder |

## Keys

Only `heuristic` works with no key. A real model needs a key, and each call can cost money.

1. `just install` creates a local `.env` file from `.env.example`.
2. Put your keys in `.env`. Run `just models` to see which key each model needs.
3. Never commit `.env`. The `.gitignore` blocks it.

`thx-direct` and `qwen` are self-hosted models. They need your own endpoint.

## The rules of the test

- **The engine lists the legal moves. The model makes the final pick.** The harness executes the pick exactly as returned. It can flag a bad or slow pick. It never swaps in a better move.
- **A hard time budget.** A decision has 7 seconds (`DECISION_TIMEOUT_S`). A late answer loses that turn, and the game plays on.
- **Provider errors are not model errors.** An API failure ends that episode as `provider_error`. It is never scored as an illegal move.
- **Same goal, same rules, same boundaries** for every model.

## The five games

| Game | What it tests |
|---|---|
| Snake | Survival geometry: do not trap yourself |
| Minesweeper (30 × 16, 75 mines) | Logic under uncertainty |
| Chess | Tactics against an opponent |
| Go (9 × 9) | Territory and group life |
| Space Invaders | Timing: one action per tick, so firing means not dodging |

## What we ran

| Run | Games | Model decisions | What it was for |
|---|---:|---:|---|
| V1 | 360 | — | Shakedown. Its best finding was a bug in our own harness. |
| V2 | 2,367 | 240,628 | Six models, baseline and optimized input. |
| V3 (final) | 1,608 | 164,918 | Four models, a 7-second budget, input tuned per model and per game. |

Models in the series: Jev, Microsoft Decision 1.1, Google Gemini Decision 1, Clef Flash, Clef Large, and THX-02. V3 ran Jev, Microsoft, Clef Flash, and Clef Large.

## Results

### V3 final scores

| Game (measure) | 1st | 2nd | 3rd | 4th |
|---|---|---|---|---|
| Snake (mean score) | Jev 1422 | Clef Large 851 | Clef Flash 699 | Microsoft 540 |
| Minesweeper (mean score) | Clef Large 865 | Jev 575 | Clef Flash 354 | Microsoft 348 |
| Chess (points rate) | Clef Flash .54 | Clef Large .53 | Jev .49 | Microsoft .44 |
| Go (win rate) | Microsoft 59% | Jev 52% | Clef Large 48% | Clef Flash 41% |
| Space Invaders (mean score) | Microsoft 1260 | Jev 1212 | Clef Flash 870 | Clef Large 828 |

About 100 games per model in each game. At that size a win rate is good to about ±10 points, so small gaps are not real gaps.

### What we learned

1. **Speed only counts when it is bounded.** With no budget (V2), THX-02 in thinking mode took a median of 22.8 seconds per decision and scored worse. With a 7-second budget (V3), the whole field lost only 76 turns in 164,918 decisions.
2. **Make boundaries structural.** The engine lists the legal moves, so the model cannot leave them. In 405,546 decisions across V2 and V3 there were zero true illegal picks.
3. **Wording moves confidence more than choices.** In one case the optimized input changed the probabilities on all 50 seeds and changed no action at all.
4. **Behavior profiles are model traits.** Greed, stillness, timing, and balance showed up again in the next run. Pick a model by its trait.
5. **Fix the test before you scale it.** Every version found a fault in our harness before it found a model limit.

Other findings:

- Jev was the fastest model: a median of 0.15 seconds per decision in V2.
- No model won a single Minesweeper game: 0 wins in 600 games (V2) and 0 in 400 (V3). About four in ten fatal picks were cells that the numbers already proved were mines.
- Telling a model to "use every numbered constraint" did not change Minesweeper behavior on average. Instructions do not install logic that the model does not run.

### Limits

- These are game results. They are **not** safety or certification evidence.
- "Clef Flash" and "Clef Large" are the hosted base models.
- The numbers come from our own runs. The raw result folders are several gigabytes and are not in this repository.

## Project layout

| Path | Purpose |
|---|---|
| `src/run_episode.py` | Runs one episode; holds the game rules text and the optimized profiles |
| `src/run_tournament.py` | Runs many episodes with a resumable ledger and a preflight check |
| `src/players.py` | Model clients and the hard timeout |
| `src/grid_games.py`, `chess_game.py`, `go_game.py`, `invaders_game.py` | The game engines |
| `tools/analyze_tournament.py` | Turns a tournament folder into summary tables |
| `server.py`, `web/` | Local live viewer |
| `tests/` | Engine, rules, decision-integrity, timeout, and viewer-security tests |
| `media/` | The two videos, their posters, and the header image |

## Security notes

- The live viewer binds to `127.0.0.1` only. It serves only `web/` and `results/`, refuses dotfiles, and accepts run requests only from its own page.
- Do not expose the viewer port to a network. A run can call a paid model.
- Keys live only in your local `.env`.

## Dependencies

`chess` ([python-chess](https://github.com/niklasf/python-chess), GPL-3.0-or-later), `Pillow`, `imageio`, and `opencv-python-headless`. `just install` gets them from PyPI.

## License

[MIT](LICENSE). The `chess` dependency has its own license (GPL-3.0-or-later); it is installed from PyPI and is not part of this repository.

The header image was made with Google AI.
