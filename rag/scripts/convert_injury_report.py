"""Convert a copied injury-report news page (.txt) into the CSV format the loader expects.

Each entry in the .txt looks like:

    Seth McGowan                      <- player
    Indianapolis ColtsColtsRB         <- team full name + nickname + position ("FATE" = free agent TE)
    Out                               <- status
    News Archive
    Mon, Nov 23, 3:02 PM              <- timestamp (no year)

    <news paragraph>
    Spin:<analysis paragraph>

Usage:
    python scripts/convert_injury_report.py data/source/injuryReportTo11-23.txt \
        --season 2026 --week1 2026-09-10 --out data/raw/injury_reports_2026.csv

Week labels (prevents data leakage):
    Week N's games start on Thursday week1 + 7*(N-1). A note dated on or after that Thursday
    gets week = N, so `before_week=N+1` can use it but `before_week=N` cannot.
    Notes from before Week 1 (offseason / preseason) get week = 0.
"""
import argparse
import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd

TEAMS = {
    "Arizona Cardinals": "ARI", "Atlanta Falcons": "ATL", "Baltimore Ravens": "BAL", "Buffalo Bills": "BUF",
    "Carolina Panthers": "CAR", "Chicago Bears": "CHI", "Cincinnati Bengals": "CIN", "Cleveland Browns": "CLE",
    "Dallas Cowboys": "DAL", "Denver Broncos": "DEN", "Detroit Lions": "DET", "Green Bay Packers": "GB",
    "Houston Texans": "HOU", "Indianapolis Colts": "IND", "Jacksonville Jaguars": "JAX", "Kansas City Chiefs": "KC",
    "Las Vegas Raiders": "LV", "Los Angeles Chargers": "LAC", "Los Angeles Rams": "LAR", "Miami Dolphins": "MIA",
    "Minnesota Vikings": "MIN", "New England Patriots": "NE", "New Orleans Saints": "NO", "New York Giants": "NYG",
    "New York Jets": "NYJ", "Philadelphia Eagles": "PHI", "Pittsburgh Steelers": "PIT", "San Francisco 49ers": "SF",
    "Seattle Seahawks": "SEA", "Tampa Bay Buccaneers": "TB", "Tennessee Titans": "TEN", "Washington Commanders": "WAS",
}
POSITIONS = ("QB", "RB", "WR", "TE", "K", "DEF")
DATE_HEADER = re.compile(r"(January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}")
TIMESTAMP = re.compile(r"(\w{3}), (\w{3}) (\d{1,2}), \d{1,2}:\d{2} [AP]M")


def parse_team_line(line: str) -> tuple[str, str]:
    """'Indianapolis ColtsColtsRB' -> ('IND', 'RB');  'FATE' -> ('FA', 'TE')."""
    pos = next((p for p in sorted(POSITIONS, key=len, reverse=True) if line.endswith(p)), "")
    rest = line[: len(line) - len(pos)]
    if rest == "FA":
        return "FA", pos
    for full, abbr in TEAMS.items():
        if rest.startswith(full):
            return abbr, pos
    raise ValueError(f"Unknown team line: {line!r}")


def nfl_week(d: date, week1: date) -> int:
    return 0 if d < week1 else (d - week1).days // 7 + 1


def convert(path: Path, season: int, week1: date) -> pd.DataFrame:
    lines = [l.strip() for l in path.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")]
    anchors = [i for i, l in enumerate(lines) if l == "News Archive"]
    rows = []
    for k, i in enumerate(anchors):
        player, team_line, status, stamp = lines[i - 3], lines[i - 2], lines[i - 1], lines[i + 1]
        m = TIMESTAMP.fullmatch(stamp)
        if not m:
            raise ValueError(f"line {i + 2}: unexpected timestamp {stamp!r}")
        weekday, mon, day = m.groups()
        d = datetime.strptime(f"{mon} {day} {season}", "%b %d %Y").date()
        if d.strftime("%a") != weekday:
            raise ValueError(f"line {i + 2}: {stamp!r} is not a {weekday} in {season}; is --season right?")

        end = anchors[k + 1] - 3 if k + 1 < len(anchors) else len(lines)
        body = [l for l in lines[i + 2:end] if l and not DATE_HEADER.fullmatch(l)]
        news = " ".join(l for l in body if not l.startswith("Spin:"))
        spin = " ".join(l[len("Spin:"):].strip() for l in body if l.startswith("Spin:"))

        team, pos = parse_team_line(team_line)
        text = f"{player} ({pos}, {team}) status: {status}. {news}"
        if spin:
            text += f" Analysis: {spin}"
        rows.append({
            "player": player, "team": team, "position": pos, "status": status,
            "season": season, "week": nfl_week(d, week1), "date": d.isoformat(),
            "source": "injury_report", "text": text,
        })
    return pd.DataFrame(rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("txt")
    ap.add_argument("--season", type=int, default=2026)
    ap.add_argument("--week1", default="2026-09-10", help="Thursday when Week 1 kicks off")
    ap.add_argument("--out", default="data/raw/injury_reports_2026.csv")
    args = ap.parse_args()

    df = convert(Path(args.txt), args.season, date.fromisoformat(args.week1))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(args.out, index=False)
    print(f"{len(df)} entries -> {args.out}")
    print(df.groupby("week").size().to_string())
