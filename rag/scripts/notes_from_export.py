"""Turn the player notes inside a league export into the CSV format the loader expects.

Every available player in an export's waiver.csv carries ESPN's weekly outlook notes. This
writes them to data/raw/ so an index can be built from the exports alone, with no other files:

    python scripts/notes_from_export.py ../exports/league_2052609889_20261013_224258_372479
    python scripts/build_index.py

Several export folders can be given; a note that appears in more than one is written once.

Week labels (prevents data leakage):
    ESPN writes its outlook for week N before week N kicks off, so the note gets week = N - 1,
    the same label convert_injury_report.py gives news from those days. A league in week N
    (`before_week=N`) can use the week N outlook and cannot see any later one.

Status:
    The export has each player's injury designation on the day it was made. That status is
    written on the player's newest note only, as "status: Questionable.", since it is not known
    for the older ones.
"""
import argparse
import csv
import json
from pathlib import Path

import pandas as pd

STATUS = {"ACTIVE": "Active", "NORMAL": "Active", "QUESTIONABLE": "Questionable", "DOUBTFUL": "Doubtful", "OUT": "Out",
          "INJURY_RESERVE": "Injured Reserve", "SUSPENSION": "Suspended", "DAY_TO_DAY": "Day to day"}
csv.field_size_limit(10**9)


def notes(folder: Path) -> list[dict]:
    path = folder / "waiver.csv"
    if not path.exists() or path.stat().st_size < 1000:
        raise SystemExit(f"{path} is missing or is a Git LFS pointer. Run `git lfs pull` first.")
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            info = (json.loads(row.get("player_pool_entry") or "{}").get("player")) or {}
            by_week = (info.get("outlooks") or {}).get("outlooksByWeek") or {}
            if not by_week:
                continue
            newest = max(by_week, key=int)
            for week, note in by_week.items():
                note = " ".join(str(note).split())
                if not note or int(week) < 1:
                    continue
                status = STATUS.get(row["injuryStatus"], row["injuryStatus"].replace("_", " ").capitalize())
                stated = f" status: {status}." if week == newest and int(week) == int(row["week"]) else ""
                rows.append({
                    "player": row["name"], "team": row["proTeam"], "position": row["position"],
                    "season": int(row["season"]), "week": int(week) - 1,
                    "source": f"ESPN outlook for week {week}",
                    "text": f"{row['name']} ({row['position']}, {row['proTeam']}){stated} {note}",
                })
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("exports", nargs="+", help="one or more export folders written by export_football.py")
    ap.add_argument("--out", default="data/raw/espn_notes.csv")
    args = ap.parse_args()

    found = [row for folder in args.exports for row in notes(Path(folder))]
    df = pd.DataFrame(found)
    if df.empty:
        raise SystemExit("No player notes found in those exports.")
    # The same note can be in two exports; keep the copy that states a status.
    df = df.sort_values("text", key=lambda s: s.str.contains(" status: "), ascending=False)
    df = df.drop_duplicates(subset=["player", "season", "week"]).sort_values(["season", "week", "player"])
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(args.out, index=False)
    print(f"{len(df)} notes on {df.player.nunique()} players -> {args.out}")
    print(df.groupby(["season", "week"]).size().to_string())
