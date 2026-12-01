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

The server looks for a Python module named `rag` in the repo root (or the one named in
the `WAIVER_RAG` environment variable) with:

```python
def answer(question: str, context: dict) -> str | dict: ...          # required
def injury_report(player: dict, context: dict) -> str | dict: ...    # optional
```

A dict reply is `{"text": "...", "sources": ["...", {"title": "...", "url": "https://..."}]}`.
`context` is `{"league", "week", "team", "players"}` for the league on screen. When the
module is there, the ask panel sends questions to `answer`, each player's Injury report
is filled by `injury_report`, and both show their sources. When it is not, the page
says so and uses ESPN's injury designation from the export.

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
compare, "who should I add for my team?", "who should I drop?" or "who's trending?".

Without a RAG connected, answers come from the export only, with no API key:

- Available players are ranked on 60% this week's ESPN projection and 40% season
  average. The average counts for at most 1.5x the projection, so one big game
  does not carry a player.
- An add is recommended only when it beats the lowest-rated player you roster at
  that position, who is rated on the better of season average and projection so
  a starter on a bye is not suggested as a drop.
- Players listed out, doubtful or on IR are left off.

A page-side alternative to the server RAG: define `window.WAIVER_ASK(question, context)` before
`app.js` loads. It gets the question plus `{week, team, available, league}` and
returns text or a promise of text; if it throws, the built-in answer is shown.

Faces and team logos load from ESPN's image host by player id and team
abbreviation, so they need a network connection; initials show without one.

The Model column scores a player only when ESPN projects receiving stats for
them this week, because those are the model's inputs. Without scikit-learn the
build still works and leaves the model numbers out.
