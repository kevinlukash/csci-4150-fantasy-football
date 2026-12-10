# AI Waiver Wire Decider

CSCI 4150 final project. A web page that tells a fantasy football manager who to pick up off the
waiver wire and who to drop, for any ESPN points league. It has three parts: a ranking rule that
makes every add and drop call, a neural network shown beside it as a second opinion, and an
injury RAG that supplies the news behind a call. Everything runs on your own computer.

## Run it locally

You need [uv](https://docs.astral.sh/uv/) and [Git LFS](https://git-lfs.com/) (the league exports
are stored with it). Node 18 or newer is needed only to re-run the ask-panel evaluation.

**1. Get the code and the league exports**

```
git clone https://github.com/kevinlukash/csci-4150-fantasy-football
cd csci-4150-fantasy-football
git lfs install
git lfs pull
```

**2. Start the page**

```
uv run --no-project --with scikit-learn==1.6.1 --with requests python frontend/server.py
```

Open http://127.0.0.1:8150. Pick a league under the title, pick your team in the ask panel, and
ask, for example, "who is injured on my team, and who should I swap in?" or "best tight end".
`scikit-learn==1.6.1` is the version the saved model was trained with.

**3. Connect the injury RAG** (optional)

The RAG needs an index of player notes. The exports already contain ESPN's weekly note on every
available player, so one can be built from them alone:

```
cd rag
uv run --no-project --with sentence-transformers --with pandas python scripts/notes_from_export.py ../exports/<an export folder>
uv run --no-project --with sentence-transformers --with pandas python scripts/build_index.py
cd ..
uv run --no-project --with scikit-learn==1.6.1 --with requests --with sentence-transformers --with pandas python frontend/server.py
```

The first run downloads the embedding model (about 130 MB). The ask panel then shows
**Injury RAG connected**: each answer gets the notes on the players it names, a player's injury
report is filled in, and a player whose latest report says out, doubtful or injured reserve is
left out of recommendations. Injury report pages can be added to the same index; see
[rag/README.md](rag/README.md).

**4. Use your own league**

Press **Use my league** on the page and either upload the folder `export_football.py` wrote, or
give your league ID and let the server fetch it. [EXPORT_FOOTBALL.md](EXPORT_FOOTBALL.md) explains
the export. League files and ESPN cookies stay on your computer.

**5. Re-run the evaluation**

```
node frontend/eval/ask_eval.js
uv run --no-project --with scikit-learn==1.6.1 python frontend/eval/backend_eval.py
```

Each prints a report and writes an evidence log. Results and what they mean are in
[frontend/eval/README.md](frontend/eval/README.md) and
[docs/AI_Waiver_Wire_Decider_Formal_Evaluation.pdf](docs/AI_Waiver_Wire_Decider_Formal_Evaluation.pdf).

**If something is off**

| What you see | What to do |
|---|---|
| No leagues under the title, or the page shows only one fixed league | The exports are still Git LFS pointers. Run `git lfs pull`. |
| "Address already in use" | Another copy is running. Stop it, or start on another port: `WAIVER_PORT=8151` before the command (PowerShell: `$env:WAIVER_PORT=8151`). |
| "Rules only · RAG not connected" | Hover the label, or read the server's first lines: they say whether the index or a package is missing. Step 3 fixes both. |
| No install at all | Open `frontend/index.html` as a file. It shows the one league built into `frontend/data.js`, with no server features. |

## What is where

| Path | What it is |
|---|---|
| `frontend/` | The page (`index.html`, `app.js`), the local server (`server.py`) and the evaluation harness (`eval/`). [frontend/README.md](frontend/README.md) |
| `rag/` | The injury RAG: retrieval, features for the network, and the bridge to the page. [rag/README.md](rag/README.md) |
| `fantasy_score_model.ipynb`, `score_model.pkl` | The neural network's training notebook and the saved model the page loads |
| `Initial_Regression_Experiment.ipynb`, `Multi_Week_Regression.ipynb`, `2022_2026_Regression_Model.ipynb` | The earlier regression experiments |
| `export_football.py`, `exports/` | The ESPN league exporter and the exports used in the paper |
| `espn_api/` | The open-source [espn-api](https://github.com/cwendt94/espn-api) library the exporter is built on |
| `docs/` | The formal evaluation write-up |

---

# espn-api

The rest of this file is the README of the library this project is built on.

![](https://github.com/cwendt94/espn-api/workflows/Espn%20API/badge.svg)
![](https://github.com/cwendt94/espn-api/workflows/Espn%20API%20Integration%20Test/badge.svg) [![codecov](https://codecov.io/gh/cwendt94/espn-api/branch/master/graphs/badge.svg)](https://codecov.io/gh/cwendt94/espn-api) [![Join the chat at https://gitter.im/ff-espn-api/community](https://badges.gitter.im/ff-espn-api/community.svg)](https://gitter.im/ff-espn-api/community?utm_source=badge&utm_medium=badge&utm_campaign=pr-badge&utm_content=badge) [![PyPI version](https://badge.fury.io/py/espn-api.svg)](https://badge.fury.io/py/espn-api)<a target="_blank" href="https://www.python.org/downloads/" title="Python version"><img src="https://img.shields.io/badge/python-%3E=_3.10-teal.svg"></a>


## ESPN API
This package uses ESPN's Fantasy API to extract data from any public or private league for **Fantasy Football and Basketball (NHL, MLB, and WNBA are in development)**.  
Please feel free to make suggestions, bug reports, and pull request for features or fixes!

This package was inspired and based off of [rbarton65/espnff](https://github.com/rbarton65/espnff).


## Installing
### Note
For contributors, please refer to the development section.

Latest release with pip:
```
pip install espn_api
```

Clone from source with Git and [uv](https://docs.astral.sh/uv/):
```
git clone https://github.com/cwendt94/espn-api
cd espn-api
uv sync
```


## Development
This project's development tooling uses [uv](https://docs.astral.sh/uv/) as the dependency/environment manager, in order to create an easy, reproducible development workflow. With uv installed, run `uv sync --extra dev` at the root of your clone to setup the dev environment. The formatter needs Python 3.10+.
### Tests
```
uv run pytest tests --ignore-glob='**/integration/**'
```
Omit the `--ignore-glob` option to run all tests(including those that hit live ESPN).
### Format
```
uv run black espn_api tests
```

### Type check
```
uv run mypy espn_api
```


# Exporting a league
```
uv sync
uv run python export_football.py --league-id <your league id>
```
The script asks for your `SWID` and `espn_s2` cookies when the league is private. They are typed
at the prompt and never saved. Do not paste cookie values into this repo: they sign in to your
ESPN account. [EXPORT_FOOTBALL.md](EXPORT_FOOTBALL.md) has the details.

# Unneeded/already done
did most of this below already, but thought it was worth while leaving in.
### From root repo: [For Getting Started and API details head over to the Wiki!](https://github.com/cwendt94/espn-api/wiki)
```python
# Football API
from espn_api.football import League
# Basketball API
from espn_api.basketball import League
# Hockey API
from espn_api.hockey import League
# Baseball API
from espn_api.baseball import League
# Init
league = League(league_id=222, year=2019)
```


## [Discussions](https://github.com/cwendt94/espn-api/discussions) (new)
If you have any questions about the package, ESPN API data, or want to talk about a feature please start a [discussion](https://github.com/cwendt94/espn-api/discussions)! 


## Issue Reporting
If you find a bug follow the steps below for reporting.

1. Open a [new issue](https://github.com/cwendt94/espn-api/issues) with a brief description of the bug for the title. In the title also add which sport (Football or Basketball)

2. Run the application in debug mode to view ESPN API request's and response's
    ```python
    # ... import statement above
    league = League(league_id=1245, year=2019, debug=True)
    ```
    The application will print all requests and the response from ESPN's API in the console. I would suggest piping the console output to a text file as it will be a lot of data.

3. Find the last log before the crash and copy it in the issue descrption with the line number of the crash or possible bug.

4. Submit the new issue!

I will try to comment on the issue as soon as possible with my thoughts and possible fix!
