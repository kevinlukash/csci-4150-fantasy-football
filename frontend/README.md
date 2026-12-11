# Waiver wire front-end

Two ways to run it.

**With the local server** (any league, the saved models, the injury RAG):

```
uv run --no-project --with scikit-learn==1.6.1 --with requests python frontend/server.py
```

Then open http://127.0.0.1:8150. `scikit-learn==1.6.1` is the version the saved models were trained with.

**As a plain file** (one league, no server, no install):

```
uv run --no-project --with scikit-learn python frontend/build_data.py exports/<folder>
open frontend/index.html
```

`build_data.py` writes `frontend/data.js` from the folder you pass (or the newest
export under `exports/`). An export that holds several seasons is shown for its
latest season.

## Leagues

With the server running, the picker under the title lists every export under
`exports/`, and **Use my league** takes a user's own ESPN league in either of two ways:

- **Upload an export.** Choose the folder `export_football.py` wrote. `league.csv`,
  `settings.csv`, `team.csv`, `roster.csv` and `waiver.csv` are required; `lineup.csv`,
  `weekly_roster.csv`, `activity.csv` and `transaction.csv` fill in history, the model
  tab and league moves.
- **Fetch from ESPN.** Give the league ID and season. A private league also needs the
  `SWID` and `espn_s2` cookies, which are passed to ESPN for that request and never
  written to disk or logged.

Either way the server builds the page for that league and scores it with the saved
models. Leagues a user sends in are kept under `frontend/user_data/` (git-ignored) and
show their real team names; exports in the repo show "Team 1", "Team 2", ...

## Saved models

Every `*.pkl` in the repo root is loaded as it is, not retrained.

- **`score_model.pkl`** (from `fantasy_score_model.ipynb`) is in use. The file carries its
  own input list, so nothing has to be configured. It scores every available player ESPN
  has a projection for this week, at all six positions, and that number is the **Model**
  column on the board. The Model tab checks it against ESPN's projection on the finished
  weeks of whichever league is on screen.
- **`Quarterback.pkl`** and **`Reciever.pkl`** are older files that do not record which
  stats they were trained on. Their input lists would go in `frontend/model_inputs.json`;
  each is used only when its entry matches the number of inputs the model expects **and**
  is marked `"confirmed": true`. Until then the Model tab shows them as loaded and not in
  use. `trained.py` has the format.

## Injury RAG

The team's RAG lives in `rag/` (see `rag/README.md`) and the server imports that folder as
the module `rag`. To connect it:

1. Build an index, from `rag/`. `python scripts/notes_from_export.py ../exports/<folder>` turns
   the ESPN notes inside an export into `rag/data/raw/espn_notes.csv`; injury report files can
   go in `rag/data/raw/` too. Then run `python scripts/build_index.py`. The index is not in the
   repo, so each person builds their own. A different folder can be named in `WAIVER_RAG_INDEX`.
2. Start the server with the two packages the RAG needs:

```
uv run --no-project --with scikit-learn==1.6.1 --with requests --with sentence-transformers --with pandas python frontend/server.py
```

The start-up line then reads `RAG: connected` and the ask panel shows **Injury RAG connected**.
Without an index or the packages, the line says what is missing and the page uses ESPN's
injury designation from the export.

What changes on the page when it is connected:

- **Recommendations.** The page's rule still makes every add and drop call, and the RAG's
  latest injury status now counts in it. A player whose latest report says out, doubtful or
  injured reserve is treated as not expected to play, the same as ESPN's own designation:
  he is left out of pickups, and flagged on your roster. Either source is enough. These
  players carry a tag such as **Out · RAG** on the board and in answers. The status comes
  from reports in the two weeks before the league's current week, the same window the
  `rag_injury_status` feature uses.
- **Ask panel.** Under each answer the RAG adds the latest report on the players that answer
  names, with its sources. An answer that names nobody (a declined question, the help text)
  gets nothing added.
- **Player drawer.** Each player's Injury report is the RAG's: latest status, the report
  text, and earlier statuses.
- Only reports from before the league's current week are used, so an older export never
  shows news from its own future.
- Reports are quoted as they are. Set `WAIVER_RAG_LLM` to the name of a `fantasy_rag`
  generator, such as `OllamaGenerator`, to have it write the summary (see `rag/README.md`).

Any other module can stand in for it (`WAIVER_RAG=<module>`) if it has:

```python
def answer(question: str, context: dict) -> str | dict: ...          # required
def injury_report(player: dict, context: dict) -> str | dict: ...    # optional
def statuses(names: list, context: dict) -> dict: ...                # optional: {name: {"status", "level", "week"}}
def ready() -> tuple[bool, str]: ...                                 # optional: can it answer, and why not
```

A dict reply is `{"text": "...", "sources": ["...", {"title": "...", "url": "https://..."}]}`.
`context` is `{"league", "week", "team", "players", "mentioned"}` for the league on screen;
`mentioned` is the names of the players the page's answer is about.

| Tab | Shows | Comes from |
| --- | --- | --- |
| Players | Every free agent and waiver player with face and team logo: opponent, this week's projection, model points, season average, percent rostered, expert rank trend. Click a row for the full stat lines, injury report, upcoming games, outlook and weeks spent on a league roster. Beside it, the ask panel (below). | `waiver.csv`, `lineup.csv`, `roster.csv`, `activity.csv` |
| League moves | Waiver order, claim results, and the add, drop and trade feed. | `team.csv`, `transaction.csv`, `activity.csv` |
| Model | The saved neural networks and whether each is in use, then both notebook regressions re-run on the export: scores, predicted against actual, and every training row with its inputs. | `roster.csv`, `weekly_roster.csv` |
| Export data | Each CSV with its row count and columns, export notes, roster slots and scoring rules. | the export folder, `settings.csv` |

Links work per tab (`index.html#model`), per player (`index.html#player-<playerId>`)
and per question (`index.html#team=<teamId>&ask=best tight end`).

## Ask the decider

Pick your team, then ask in plain words: a position ("my tight end got injured,
who should I pick up?"), a player ("should I add Tyjae Spears?"), two players to
compare, "who is injured on my team, and who should I swap in?", "who should I add for my team?",
"who should I drop?" or "who's trending?".

Answers come from the export, with no API key. The injury RAG, when connected, adds news under them:

- Available players are ranked on 60% this week's ESPN projection and 40% season
  average. The average counts for at most 1.5x the projection, so one big game
  does not carry a player.
- An add is recommended only when it beats the lowest-rated player you roster at
  that position, who is rated on the better of season average and projection so
  a starter on a bye is not suggested as a drop.
- Players listed out, doubtful or on IR are left off.
- "Who is injured?" checks your roster: each player not expected to play gets the best healthy
  available player at his position as a swap, and questionable players are listed to check.

To replace the built-in answer, define `window.WAIVER_ASK(question, context)` before
`app.js` loads. It gets the question plus `{week, team, available, league}` and
returns text or a promise of text; if it throws, the built-in answer is shown.

Faces and team logos load from ESPN's image host by player id and team
abbreviation, so they need a network connection; initials show without one.

The Model column scores a player only when ESPN projects receiving stats for
them this week, because those are the model's inputs. Without scikit-learn the
build still works and leaves the model numbers out.
