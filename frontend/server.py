#!/usr/bin/env python3
"""Local server for the waiver wire page: the page itself plus the parts that need Python.

Run from the repo root, then open http://127.0.0.1:8150

    uv run --no-project --with scikit-learn==1.6.1 --with requests python frontend/server.py

What it adds over opening index.html directly:

  * Any league. Every export under exports/ can be picked on the page, and a user can
    send in their own: upload the CSVs export_football.py wrote, or give a league ID
    and the server runs the export. Each league is built with build_data.py and scored
    by the saved models in the repo root (see trained.py).
  * The injury RAG. The repo's rag/ folder is imported as the module `rag` (or the one
    named in WAIVER_RAG="module"). The page's rule still makes every add and drop call.
    The RAG's latest injury status counts in that rule (a player its reports say is out
    is not recommended), and it adds the news behind each answer and fills each player's
    injury report. It needs
    an index (rag/scripts/build_index.py) and two more packages:

        uv run --no-project --with scikit-learn==1.6.1 --with requests \
            --with sentence-transformers --with pandas python frontend/server.py

    Without them the page says the RAG is not connected and answers from the export alone.
    Contract:

        answer(question: str, context: dict) -> str | {"text": str, "sources": [str | {"title", "url"}]}
        injury_report(player: dict, context: dict) -> same        (optional)
        statuses(names: list[str], context: dict) -> {name: {"status", "level", "week"}}   (optional)
        ready() -> (bool, str)        (optional) whether it can answer, and why not
        warm()                        (optional) called once in the background at start

    context = {"league": {...}, "week": int, "team": {...} | None, "players": [...],
               "mentioned": [names of the players the page's answer is about]}

It listens on this machine only. ESPN cookies sent for a league fetch are passed to
ESPN, kept in memory for that one request, and never written to disk or logged.
"""

from __future__ import annotations

import csv
import importlib
import importlib.util
import json
import os
import re
import shutil
import sys
import threading
from datetime import datetime
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT)]
sys.argv = sys.argv[:1]  # build_data reads its own arguments on import
import build_data  # noqa: E402
import trained  # noqa: E402

PORT = int(os.environ.get("WAIVER_PORT", "8150"))
STORE = HERE / "user_data"          # everything the server writes; git-ignored
LEAGUES = STORE / "leagues"         # leagues users sent in
INCOMING = STORE / "incoming"       # uploads in progress
CACHE = STORE / "cache"             # built page data, one file per league folder
NEEDED = ["league.csv", "settings.csv", "team.csv", "roster.csv", "waiver.csv"]
ACCEPTED = NEEDED + ["lineup.csv", "weekly_roster.csv", "activity.csv", "transaction.csv", "matchup.csv",
                     "schedule.csv", "draft.csv", "member.csv", "export_notes.txt"]
MAX_FILE = 400 * 1024 * 1024
BUILD_LOCK = threading.Lock()
csv.field_size_limit(10**9)


# ---------------------------------------------------------------- leagues


def league_folders() -> dict[str, Path]:
    """Every league the page can show: the repo's exports and the ones users sent in."""
    found = {}
    for base in (ROOT / "exports", LEAGUES):
        if base.exists():
            for waiver in base.glob("*/waiver.csv"):
                if waiver.stat().st_size > 1000:  # skip Git LFS pointers
                    found[waiver.parent.name] = waiver.parent
    return found


def first_rows(folder: Path, name: str) -> list[dict]:
    path = folder / name
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def describe(key: str, folder: Path) -> dict:
    season = build_data.latest_season(folder)
    pick = lambda rows: next((r for r in rows if r.get("season") == season), rows[0] if rows else {})
    league, settings = pick(first_rows(folder, "league.csv")), pick(first_rows(folder, "settings.csv"))
    mine = LEAGUES in folder.parents
    return {
        "key": key,
        "leagueId": league.get("league_id"),
        "name": settings.get("name") if mine else f"League {league.get('league_id')}",
        "season": season,
        "week": league.get("current_week"),
        "teams": settings.get("team_count"),
        "exportedAt": build_data.folder_time(folder),
        "source": "sent in" if mine else "repo export",
    }


def page_data(key: str) -> bytes:
    """The built data for one league as JSON bytes, rebuilt when the export or the model files change."""
    folder = league_folders().get(key)
    if folder is None:
        raise KeyError(key)
    stamp = max(p.stat().st_mtime for p in [*folder.glob("*.csv"), *ROOT.glob("*.pkl"), trained.SPEC, HERE / "build_data.py"] if p.exists())
    cached = CACHE / f"{key}.json"
    with BUILD_LOCK:
        if cached.exists() and cached.stat().st_mtime >= stamp:
            return cached.read_bytes()
        data = build_data.build(folder, real_names=LEAGUES in folder.parents)
        data["key"] = key
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        CACHE.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(body)
        return body


def new_league_folder(league_id) -> Path:
    digits = re.sub(r"\D", "", str(league_id)) or "0"
    return LEAGUES / f"league_{digits}_{datetime.now():%Y%m%d_%H%M%S_%f}"


def finish_upload(token: str) -> str:
    box = INCOMING / token
    missing = [n for n in NEEDED if not (box / n).exists()]
    if missing:
        raise ValueError("These files are needed and were not in the upload: " + ", ".join(missing))
    rows = first_rows(box, "league.csv")
    if not rows or not rows[0].get("league_id"):
        raise ValueError("league.csv does not look like one written by export_football.py.")
    folder = new_league_folder(rows[0]["league_id"])
    folder.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(box), str(folder))
    try:
        page_data(folder.name)
    except Exception as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise ValueError(f"The files could not be read as a league export ({type(exc).__name__}: {exc}).") from exc
    return folder.name


def fetch_from_espn(league_id: int, year: int, swid: str, espn_s2: str) -> str:
    """Run the team's exporter for one season and build the page data from it."""
    try:
        import export_football as exporter
        from espn_api.football import League
    except ImportError as exc:
        raise ValueError(f"The exporter could not be loaded ({exc}). Start the server with --with requests.") from exc
    rows, issues = [], []
    try:
        league = League(league_id=league_id, year=year, swid=swid or None, espn_s2=espn_s2 or None)
        exporter.export_season(league, rows, issues)
    except Exception as exc:
        raise ValueError(f"ESPN did not return that league ({type(exc).__name__}). Check the league ID, the season and, "
                         "for a private league, both cookie values.") from None
    if not any(r["record_type"] == "waiver" for r in rows):
        raise ValueError("ESPN returned the league but no available players, so there is nothing to rank.")
    folder = new_league_folder(league_id)
    folder.mkdir(parents=True)
    for kind in sorted({r["record_type"] for r in rows}):
        exporter.write_csv(folder / f"{kind}.csv", [r for r in rows if r["record_type"] == kind])
    (folder / "export_notes.txt").write_text(
        f"Requested seasons: {year}\nFetched through the waiver wire page.\n" + "\n".join(issues) + "\n", encoding="utf-8")
    page_data(folder.name)
    return folder.name


# ---------------------------------------------------------------- RAG


def find_rag():
    """The RAG module, or None with the reason it cannot be used."""
    name = os.environ.get("WAIVER_RAG", "rag")
    try:
        module = importlib.import_module(name)
    except ImportError as exc:
        return None, f"module {name} could not be imported ({exc})"
    if not callable(getattr(module, "answer", None)):
        return None, f"module {name} has no answer()"
    ready = getattr(module, "ready", None)
    ok, note = ready() if callable(ready) else (True, "")
    return (module if ok else None), note


RAG, RAG_NOTE = find_rag()


def rag_reply(result) -> dict:
    if isinstance(result, dict):
        return {"text": str(result.get("text") or result.get("answer") or ""), "sources": result.get("sources") or []}
    return {"text": str(result or ""), "sources": []}


def rag_context(key: str, team_id, mentioned=()) -> dict:
    data = json.loads(page_data(key))
    team = next((t for t in data["league"]["teams"] if t["id"] == team_id), None)
    return {"league": {k: v for k, v in data["league"].items() if k != "teams"}, "week": data["league"]["week"],
            "team": team, "players": data["players"], "mentioned": [str(name) for name in mentioned][:8]}


def rag_statuses(key: str) -> dict:
    """The RAG's latest injury status for every player in a league: the available pool and the rosters."""
    data = json.loads(page_data(key))
    names = {p["name"] for p in data["players"]} | {r["name"] for t in data["league"]["teams"] for r in t["roster"]}
    context = {"league": {k: v for k, v in data["league"].items() if k != "teams"}, "week": data["league"]["week"]}
    return {"week": data["league"]["week"], "players": RAG.statuses(sorted(names), context)}


def status() -> dict:
    leagues = sorted((describe(k, f) for k, f in league_folders().items()), key=lambda d: d["exportedAt"] or "", reverse=True)
    models = trained.load()
    for m in models:
        m.pop("model", None)
    return {
        "server": True,
        "leagues": leagues,
        "models": models,
        "rag": {"connected": RAG is not None, "module": getattr(RAG, "__name__", None), "note": RAG_NOTE,
                "injuryReports": callable(getattr(RAG, "injury_report", None)),
                "statuses": callable(getattr(RAG, "statuses", None))},
        "canFetch": importlib.util.find_spec("requests") is not None,
    }


# ---------------------------------------------------------------- http


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(HERE), **kwargs)

    def log_message(self, fmt, *args):  # request line only; bodies (and so cookies) are never logged
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    def send_json(self, payload, code=HTTPStatus.OK):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def fail(self, message, code=HTTPStatus.BAD_REQUEST):
        self.send_json({"error": message}, code)

    def body_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 1_000_000:
            raise ValueError("Request too large.")
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self):
        url = urlparse(self.path)
        if url.path.startswith("/user_data"):
            return self.fail("Not found.", HTTPStatus.NOT_FOUND)
        if not url.path.startswith("/api/"):
            return super().do_GET()
        try:
            if url.path == "/api/status":
                return self.send_json(status())
            if url.path == "/api/league":
                return self.send_json(page_data(parse_qs(url.query).get("key", [""])[0]))
            if url.path == "/api/injuries":
                if not callable(getattr(RAG, "statuses", None)):
                    return self.fail("No injury RAG is connected.", HTTPStatus.NOT_IMPLEMENTED)
                return self.send_json(rag_statuses(parse_qs(url.query).get("key", [""])[0]))
            if url.path == "/api/injury":
                query = parse_qs(url.query)
                if RAG is None or not callable(getattr(RAG, "injury_report", None)):
                    return self.fail("No injury RAG is connected.", HTTPStatus.NOT_IMPLEMENTED)
                context = rag_context(query.get("key", [""])[0], None)
                player = next((p for p in context["players"] if p["id"] == query.get("player", [""])[0]), None)
                if player is None:
                    return self.fail("Player not found in this league's export.", HTTPStatus.NOT_FOUND)
                return self.send_json(rag_reply(RAG.injury_report(player, context)))
        except KeyError:
            return self.fail("That league is not on this server.", HTTPStatus.NOT_FOUND)
        except Exception as exc:
            return self.fail(f"{type(exc).__name__}: {exc}", HTTPStatus.INTERNAL_SERVER_ERROR)
        self.fail("Not found.", HTTPStatus.NOT_FOUND)

    def do_PUT(self):
        match = re.fullmatch(r"/api/upload/([a-z0-9]{8,40})/([A-Za-z_]+\.(?:csv|txt))", urlparse(self.path).path)
        length = int(self.headers.get("Content-Length") or 0)
        if not match or match.group(2) not in ACCEPTED:
            return self.fail("Only the CSV files written by export_football.py are accepted.")
        if not 0 < length <= MAX_FILE:
            return self.fail("That file is empty or larger than 400 MB.")
        box = INCOMING / match.group(1)
        box.mkdir(parents=True, exist_ok=True)
        with open(box / match.group(2), "wb") as out:
            left = length
            while left:
                chunk = self.rfile.read(min(left, 1 << 20))
                if not chunk:
                    break
                out.write(chunk)
                left -= len(chunk)
        self.send_json({"saved": match.group(2), "bytes": length - left})

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            finish = re.fullmatch(r"/api/upload/([a-z0-9]{8,40})/finish", path)
            if finish:
                return self.send_json({"key": finish_upload(finish.group(1))})
            body = self.body_json()
            if path == "/api/fetch":
                league_id, year = int(body.get("leagueId") or 0), int(body.get("season") or 0)
                if league_id <= 0 or not 2019 <= year <= 2100:
                    return self.fail("Give a league ID and a season from 2019 on.")
                return self.send_json({"key": fetch_from_espn(league_id, year, str(body.get("swid") or "").strip(),
                                                              str(body.get("espnS2") or "").strip())})
            if path == "/api/ask":
                if RAG is None:
                    return self.fail("No RAG system is connected.", HTTPStatus.NOT_IMPLEMENTED)
                players = body.get("players") if isinstance(body.get("players"), list) else []
                context = rag_context(str(body.get("key") or ""), body.get("team"), players)
                return self.send_json(rag_reply(RAG.answer(str(body.get("question") or ""), context)))
        except KeyError:
            return self.fail("That league is not on this server.", HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            return self.fail(str(exc))
        except Exception as exc:
            return self.fail(f"{type(exc).__name__}: {exc}", HTTPStatus.INTERNAL_SERVER_ERROR)
        self.fail("Not found.", HTTPStatus.NOT_FOUND)


def main():
    STORE.mkdir(exist_ok=True)
    (STORE / ".gitignore").write_text("*\n", encoding="utf-8")
    shutil.rmtree(INCOMING, ignore_errors=True)
    found = status()
    print(f"Waiver wire page: http://127.0.0.1:{PORT}")
    print(f"Leagues: {len(found['leagues'])}  |  saved models: " + (", ".join(m["file"] for m in found["models"]) or "none")
          + "  |  RAG: " + ("connected, " + RAG_NOTE if RAG is not None else "not connected, " + RAG_NOTE))
    if callable(getattr(RAG, "warm", None)):
        threading.Thread(target=RAG.warm, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
