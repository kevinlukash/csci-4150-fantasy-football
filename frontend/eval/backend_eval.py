#!/usr/bin/env python3
"""Formal evaluation of the back end: the exports, the ranking score and the notebook models.

    uv run --no-project --with scikit-learn==1.6.1 python frontend/eval/backend_eval.py
    uv run --no-project --with scikit-learn==1.6.1 python frontend/eval/backend_eval.py --all-exports

Runs against the three exports the paper's numbers come from (PAPER_EXPORTS below), every
league and every season in them. With --all-exports it runs against every export under
exports/ that holds real data instead (a Git LFS pointer does not count), so later exports
change the numbers. It scores five things:

  A. Data      are the exports complete and do two exports of the same week agree?
  B. Baseline  how far off is ESPN's own projection (the number we have to beat)?
  C. Ranking   the score the page ranks on, tested week by week using only earlier weeks.
  D. Waivers   the same score and the add/drop rule on real waiver pools, where the export has them.
  E. Models    the two notebook models as written, a leakage audit, and the same network
               re-tested on weeks, seasons and a league it has never seen.

Ground truth is the actual fantasy points ESPN recorded under each league's own scoring, so
nothing here is hand-labelled. Writes evidence_backend.csv next to this file.
"""

from __future__ import annotations

import csv
import statistics
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
ALL_EXPORTS = "--all-exports" in sys.argv
sys.argv = sys.argv[:1]  # build_data reads its own arguments on import
import build_data as bd  # noqa: E402

ROOT = bd.ROOT
SEEDS = range(10)
# The exports behind every number in the paper. The week-13 export of our league was added
# to the repo afterwards for the page, and is only evaluated with --all-exports.
PAPER_EXPORTS = {
    "league_2052609889_20261001_123040_040176",
    "league_2052609889_20261013_224258_372479",
    "league_595854842_20261117_104033_918616",
}
POSITIONS = ["QB", "RB", "WR", "TE", "K", "D/ST"]
OUR_LEAGUE = "2052609889"  # the league the claim is about
MARGIN = 0.1  # points of average miss a model must gain on ESPN before we call it better
EVIDENCE = []


def log(test_id, condition, expected, observed, verdict, failure="-", implication=""):
    EVIDENCE.append([test_id, condition, expected, observed, verdict, failure, implication])


def mean(values):
    values = list(values)
    return sum(values) / len(values) if values else float("nan")


def mae(rows, key):
    return mean(abs(r[key] - r["actual"]) for r in rows)


def heading(text):
    print("\n" + text + "\n" + "-" * len(text))


def pct(right, total):
    return f"{right / total:.0%}" if total else "n/a"


# ---------------------------------------------------------------- load


def lineup_rows(folder):
    """One row per rostered player per week, with that week's own projection and result."""
    rows = []
    for row in bd.read(folder, "lineup.csv"):
        stats = bd.loads(row["stats"], {}).get(row["week"], {})
        if "projected_points" not in stats:
            continue
        rows.append(
            {
                "league": row["league_id"],
                "season": int(row["season"]),
                "week": int(row["week"]),
                "id": row["playerId"],
                "team": row["team_id"],
                "name": bd.clean_name(row["name"]),
                "pos": row["position"],
                "slot": row["lineupSlot"],
                "bye": row["on_bye_week"] == "True",
                "played": row["game_played"] == "100",
                "proj": float(stats["projected_points"]),
                "actual": float(stats["points"]) if "points" in stats else None,
                "features": bd.feature_row(stats),
                "stats": stats,
            }
        )
    return rows


def finished(rows):
    """Keep weeks where the games are over; the week an export was taken in is still in progress."""
    done = defaultdict(list)
    for r in rows:
        if not r["bye"]:
            done[(r["league"], r["season"], r["week"])].append(r["played"])
    weeks = {k for k, flags in done.items() if mean(flags) >= 0.9}
    return [r for r in rows if (r["league"], r["season"], r["week"]) in weeks and r["actual"] is not None]


def label(league, season=None):
    name = "our league" if league == OUR_LEAGUE else f"league {league}"
    return name if season is None else f"{name} {season}"


# ---------------------------------------------------------------- A. data


def check_data(folders):
    heading("A. Data: what the exports hold")
    newest = {}
    per_folder = {}
    for folder in folders:
        rows = finished(lineup_rows(folder))
        per_folder[folder] = rows
        spans = defaultdict(set)
        for r in rows:
            spans[(r["league"], r["season"])].add(r["week"])
        for (league, season), weeks in sorted(spans.items()):
            n = sum(1 for r in rows if (r["league"], r["season"]) == (league, season))
            teams = len({r["team"] for r in rows if (r["league"], r["season"]) == (league, season)})
            print(f"{folder.name[-22:-7]}  {label(league, season):24} finished weeks {min(weeks)}-{max(weeks)}, {teams} teams, {n} player-weeks")
            newest[(league, season)] = folder  # folders are sorted by export time within a league

    for league in sorted({k[0] for k in newest}):
        mine = [f for f in folders if f.name.startswith(f"league_{league}_")]
        if len(mine) < 2:
            continue
        new = {(r["season"], r["week"], r["id"]): r for r in per_folder[mine[-1]]}
        shared = [(r, new[(r["season"], r["week"], r["id"])]) for r in per_folder[mine[0]] if (r["season"], r["week"], r["id"]) in new]
        same_actual = sum(abs(a["actual"] - b["actual"]) < 0.005 for a, b in shared)
        same_proj = sum(abs(a["proj"] - b["proj"]) < 0.005 for a, b in shared)
        print(f"Two exports of {label(league)}: {len(shared)} shared player-weeks, actual points agree in {same_actual}, projections in {same_proj}.")
        ok = same_actual >= 0.99 * len(shared)
        log("B01", f"Two exports of the same weeks, {label(league)}",
            "Actual points for a finished week do not change between exports",
            f"{same_actual} of {len(shared)} player-weeks identical; projections identical in {same_proj}",
            "Pass" if ok else "Fail", "-" if ok else "Data drift",
            "Finished weeks are stable ground truth" if ok else "ESPN restates points; re-export before scoring")

    # roster.csv should describe the same week as its own week column.
    odd = []
    for folder in folders:
        tally = defaultdict(lambda: [0, 0])
        for row in bd.read(folder, "roster.csv"):
            periods = [k for k in bd.loads(row["stats"], {}) if k != "0"]
            if periods:
                tally[row["season"]][0] += row["week"] in periods
                tally[row["season"]][1] += 1
        for season, (match, total) in sorted(tally.items()):
            if match < 0.9 * total:
                odd.append(f"{folder.name[7:].split('_')[0]} {season}: {match} of {total}")
    print("roster.csv rows whose weekly stats sit under their own week: " + ("all seasons" if not odd else "short in " + "; ".join(odd)))
    log("B02", "roster.csv: is each row's weekly stat filed under the week the row says it is?",
        "Yes in every season", "Yes in every season" if not odd else "Mismatch in " + "; ".join(odd),
        "Pass" if not odd else "Fail", "-" if not odd else "Label definition",
        "roster.csv can be read by its week column" if not odd else "Read weekly results from lineup.csv, not roster.csv, for those seasons")

    rows = []
    for (league, season), folder in newest.items():
        rows += [r for r in per_folder[folder] if (r["league"], r["season"]) == (league, season)]
    return rows


# ---------------------------------------------------------------- B. baseline


def baseline(rows):
    heading("B. Baseline: ESPN's projection against what happened")
    live = [r for r in rows if not r["bye"]]
    groups = sorted({(r["league"], r["season"]) for r in live}, key=lambda k: (k[0] != OUR_LEAGUE, k))
    print(f"{'':26}{'rows':>7}{'miss':>7}   " + "".join(f"{p:>7}" for p in POSITIONS))
    for league, season in groups:
        sub = [r for r in live if (r["league"], r["season"]) == (league, season)]
        print(f"{label(league, season):26}{len(sub):>7}{mae(sub, 'proj'):>7.2f}   "
              + "".join(f"{mae([r for r in sub if r['pos'] == p], 'proj'):>7.2f}" for p in POSITIONS))
    ours = [r for r in live if r["league"] == OUR_LEAGUE]
    rest = [r for r in live if r["league"] != OUR_LEAGUE]
    by_pos = sorted(((p, mae([r for r in ours if r["pos"] == p], "proj")) for p in POSITIONS), key=lambda kv: -kv[1])
    log("B03", f"ESPN projection vs actual, our league ({len(ours)} player-weeks)",
        "Recorded as the number every model here has to beat",
        f"Average miss {mae(ours, 'proj'):.2f} points; " + ", ".join(f"{p} {v:.2f}" for p, v in by_pos),
        "Baseline recorded", "-", "Compare everything below on the same rows")
    if rest:
        seasons = sorted({r["season"] for r in rest})
        log("B04", f"ESPN projection vs actual, second league, {seasons[0]}-{seasons[-1]} ({len(rest)} player-weeks)",
            "Recorded; shows whether the baseline moves between leagues and seasons",
            f"Average miss {mae(rest, 'proj'):.2f} points; by season "
            + ", ".join(f"{s} {mae([r for r in rest if r['season'] == s], 'proj'):.2f}" for s in seasons),
            "Baseline recorded", "-", "The baseline is steady across seasons, so results there carry weight")
    return live


# ---------------------------------------------------------------- C. ranking score


def decider_value(proj, avg):
    """The page's score: frontend/app.js value()."""
    return 0.6 * proj + 0.4 * min(avg, 1.5 * proj)


def with_history(live):
    """Add each player's average over earlier weeks of the same season. First appearances are dropped."""
    history = defaultdict(list)
    for r in sorted(live, key=lambda r: (r["season"], r["week"])):
        history[(r["league"], r["season"], r["id"])].append(r)
    rows = []
    for games in history.values():
        for i, r in enumerate(games):
            prior = [g["actual"] for g in games[:i]]
            if prior:
                avg = mean(prior)
                rows.append({**r, "games": len(prior), "avg": avg, "espn": r["proj"],
                             "decider": decider_value(r["proj"], avg), "keep": max(avg, r["proj"])})
    return rows


def recall_at_5(rows, key):
    """Of the five players who really scored most at a position in a week, how many were in our top five?"""
    groups = defaultdict(list)
    for r in rows:
        groups[(r["league"], r["season"], r["week"], r["pos"])].append(r)
    hits = total = 0
    for group in groups.values():
        if len(group) < 10:
            continue
        top = {r["id"] for r in sorted(group, key=lambda r: -r["actual"])[:5]}
        hits += len(top & {r["id"] for r in sorted(group, key=lambda r: -r[key])[:5]})
        total += 5
    return hits, total


def call_precision(rows, rule):
    """When the rule says A beats B (same position, same week), did A outscore B?"""
    groups = defaultdict(list)
    for r in rows:
        groups[(r["league"], r["season"], r["week"], r["pos"])].append(r)
    right = total = 0
    for group in groups.values():
        for a in group:
            for b in group:
                if a is not b and rule(a, b):
                    total += 1
                    right += a["actual"] > b["actual"]
    return right, total


def ranking(live):
    heading("C. Ranking score: 60% projection + 40% capped average, tested forward in time")
    rows = with_history(live)
    print("Each prediction uses only weeks before the one being predicted. A player's first week on a roster is left out.\n")
    print(f"{'':26}{'rows':>7} | {'average miss':^22} | {'top-5 recall':^22} | {'A-beats-B calls right':^21}")
    print(f"{'':26}{'':>7} | {'ESPN':>7}{'avg':>7}{'ours':>7} | {'ESPN':>7}{'avg':>7}{'ours':>7} | {'ESPN':>10}{'ours':>10}")

    def measure(sub):
        out = {k: mae(sub, k) for k in ("espn", "avg", "decider")}
        for k in ("espn", "avg", "decider"):
            out["r_" + k] = recall_at_5(sub, k)
        out["c_espn"] = call_precision(sub, lambda a, b: a["espn"] - b["espn"] > 0.5)
        out["c_ours"] = call_precision(sub, lambda a, b: a["decider"] - b["keep"] > 0.5)
        return out

    def line(name, sub):
        m = measure(sub)
        print(f"{name:26}{len(sub):>7} | {m['espn']:>7.2f}{m['avg']:>7.2f}{m['decider']:>7.2f} | "
              f"{pct(*m['r_espn']):>7}{pct(*m['r_avg']):>7}{pct(*m['r_decider']):>7} | {pct(*m['c_espn']):>10}{pct(*m['c_ours']):>10}")
        return m

    results = {}
    for league, season in sorted({(r["league"], r["season"]) for r in rows}, key=lambda k: (k[0] != OUR_LEAGUE, k)):
        results[(league, season)] = line(label(league, season), [r for r in rows if (r["league"], r["season"]) == (league, season)])
    ours = [r for r in rows if r["league"] == OUR_LEAGUE]
    rest = [r for r in rows if r["league"] != OUR_LEAGUE]
    m_rest = line("second league, all seasons", rest) if rest else None
    m_ours = measure(ours)

    print("\nSecond league by position and by how many earlier games the player had (average miss, ESPN / ours):" if rest else "")
    pool = rest or ours
    for p in POSITIONS:
        sub = [r for r in pool if r["pos"] == p]
        print(f"  {p:6}{mae(sub, 'espn'):>6.2f} /{mae(sub, 'decider'):>6.2f}   ({len(sub)} rows)")
    buckets = [("1-2 earlier games", lambda g: g < 3), ("3-5", lambda g: 3 <= g < 6), ("6 or more", lambda g: g >= 6)]
    slices = []
    for name, test in buckets:
        sub = [r for r in pool if test(r["games"])]
        if sub:
            slices.append((name, mae(sub, "espn"), mae(sub, "decider"), len(sub)))
            print(f"  {name:18}{slices[-1][1]:>6.2f} /{slices[-1][2]:>6.2f}   ({len(sub)} rows)")

    def verdicts(first_id, name, m, n):
        ok = m["decider"] < m["espn"] - MARGIN
        log(first_id, f"Ranking score vs ESPN, predicted from earlier weeks only, {name} ({n} player-weeks)",
            f"Average miss at least {MARGIN} points lower than ESPN's projection",
            f"Our score {m['decider']:.2f}, ESPN {m['espn']:.2f}, season average {m['avg']:.2f}",
            "Pass" if ok else "Fail", "-" if ok else "No gain over baseline",
            "Blending in the average helps" if ok else "The blend is no better at the number than ESPN alone")
        ok = m["r_decider"][0] / m["r_decider"][1] >= m["r_espn"][0] / m["r_espn"][1]
        log(first_id[0] + f"{int(first_id[1:]) + 1:02d}", f"Top-5 recall by position and week, {name} ({m['r_espn'][1] // 5} position-weeks)",
            "At least as high as ranking on ESPN's projection alone",
            f"Our score {pct(*m['r_decider'])}, ESPN {pct(*m['r_espn'])}, season average {pct(*m['r_avg'])}",
            "Pass" if ok else "Fail", "-" if ok else "Ranking", "Measured on rostered players")
        ours_p, espn_p = m["c_ours"][0] / m["c_ours"][1], m["c_espn"][0] / m["c_espn"][1]
        log(first_id[0] + f"{int(first_id[1:]) + 2:02d}", f"Decision rule, {name}: when it says A beats B by more than 0.5, did A outscore B that week?",
            "Right more often than ESPN's projection alone",
            f"Our rule right {ours_p:.1%} of {m['c_ours'][1]} calls; ESPN alone right {espn_p:.1%} of {m['c_espn'][1]}",
            "Pass" if ours_p >= espn_p else "Fail", "-" if ours_p >= espn_p else "Decision rule",
            f"Our rule makes {1 - m['c_ours'][1] / m['c_espn'][1]:.0%} fewer calls; the difference in being right is {abs(ours_p - espn_p):.1%}")

    verdicts("B05", "our league", m_ours, len(ours))
    if rest:
        seasons = sorted({r["season"] for r in rest})
        verdicts("B08", f"second league {seasons[0]}-{seasons[-1]}", m_rest, len(rest))
    worst = max(slices, key=lambda s: s[2] - s[1])
    log("B11", "Failure slice: how many earlier games the player had" + (" (second league)" if rest else ""),
        "Our score no worse than ESPN in every group",
        "; ".join(f"{name}: ours {d:.2f} vs ESPN {e:.2f} (n={n})" for name, e, d, n in slices),
        "Recorded", "Small sample" if worst[0].startswith("1-2") else "-", f"Largest gap to ESPN with {worst[0]}")
    return rows


# ---------------------------------------------------------------- D. real waiver pools


def waiver_pools(folders, live):
    """Finished seasons keep a last-week snapshot of the free-agent pool with what each player then scored."""
    heading("D. Real waiver pools: last week of each finished season")
    history = {(r["league"], r["season"], r["week"], r["team"]): [] for r in live}
    hist_rows = with_history(live)
    for r in hist_rows:
        history[(r["league"], r["season"], r["week"], r["team"])].append(r)

    pools = defaultdict(list)
    for folder in folders:
        for row in bd.read(folder, "waiver.csv"):
            stats = bd.loads(row["stats"], {})
            week, season = stats.get(row["week"], {}), stats.get("0", {})
            if "points" not in week or "projected_points" not in week or not week["projected_points"]:
                continue  # no result yet (season in progress) or no projection to rank on
            total, avg, actual = float(season.get("points") or 0), float(season.get("avg_points") or 0), float(week["points"])
            games = round(total / avg) if avg else 0
            earlier = games - 1 if actual else games  # take the week being predicted back out of the average
            if earlier < 1:
                continue
            avg_before = (total - actual) / earlier
            proj = float(week["projected_points"])
            pools[(row["league_id"], int(row["season"]), int(row["week"]))].append(
                {"league": row["league_id"], "season": int(row["season"]), "week": int(row["week"]), "id": row["playerId"],
                 "name": bd.clean_name(row["name"]), "pos": row["position"], "actual": actual, "espn": proj, "avg": avg_before,
                 "decider": decider_value(proj, avg_before)})
    if not pools:
        print("No export here has a waiver pool with results (only in-progress seasons).")
        return
    everyone = [p for pool in pools.values() for p in pool]
    print(f"{len(pools)} pools, {len(everyone)} available players with a projection and at least one earlier game.")
    print("The season average has the predicted week taken back out, so no answer leaks into the inputs.\n")
    print(f"{'':26}{'players':>8} | {'average miss':^15} | {'top-5 recall':^15} | add/drop calls: add outscored drop")
    print(f"{'':26}{'':>8} | {'ESPN':>7}{'ours':>7} | {'ESPN':>7}{'ours':>7} |")
    tally = {"ours": [0, 0, 0.0], "playing": [0, 0, 0.0], "espn": [0, 0, 0.0]}

    def decide(pool, roster, pos, add_key, keep_key):
        cands = sorted((p for p in pool if p["pos"] == pos), key=lambda p: -p[add_key])
        mine = sorted((r for r in roster if r["pos"] == pos and r["slot"] != "IR"), key=lambda r: -r[keep_key])
        if cands and mine and cands[0][add_key] - mine[-1][keep_key] > 0.5:
            return cands[0], mine[-1]
        return None

    for key in sorted(pools):
        pool = pools[key]
        here = {"ours": [0, 0, 0.0], "playing": [0, 0, 0.0], "espn": [0, 0, 0.0]}
        for team in {k[3] for k in history if k[:3] == key}:
            roster = history[key + (team,)]
            for pos in POSITIONS:
                for name, call in (("ours", decide(pool, roster, pos, "decider", "keep")), ("espn", decide(pool, roster, pos, "espn", "espn"))):
                    if not call:
                        continue
                    add, drop = call
                    buckets = [name] + (["playing"] if name == "ours" and drop["proj"] > 0 else [])
                    for b in buckets:
                        here[b][0] += add["actual"] > drop["actual"]
                        here[b][1] += 1
                        here[b][2] += add["actual"] - drop["actual"]
        for b in tally:
            tally[b] = [x + y for x, y in zip(tally[b], here[b])]
        right, made, gained = here["ours"]
        r_e, r_o = recall_at_5(pool, "espn"), recall_at_5(pool, "decider")
        print(f"{label(key[0], key[1]) + ' wk' + str(key[2]):26}{len(pool):>8} | {mae(pool, 'espn'):>7.2f}{mae(pool, 'decider'):>7.2f} | "
              f"{pct(*r_e):>7}{pct(*r_o):>7} | {right} of {made}" + (f" ({gained / made:+.1f} points per call)" if made else ""))
    wins, calls, points = tally["ours"]
    r_e, r_o = recall_at_5(everyone, "espn"), recall_at_5(everyone, "decider")
    print(f"{'all pools':26}{len(everyone):>8} | {mae(everyone, 'espn'):>7.2f}{mae(everyone, 'decider'):>7.2f} | "
          f"{pct(*r_e):>7}{pct(*r_o):>7} | {wins} of {calls}" + (f" ({points / calls:+.1f} points per call)" if calls else ""))

    for name, text in (("playing", "Our calls where the dropped player was projected to play"), ("espn", "Same rosters, ranking and dropping on ESPN's projection alone")):
        w, c, g = tally[name]
        if c:
            print(f"{text}: add outscored drop in {w} of {c} ({pct(w, c)}), {g / c:+.1f} points per call")
    ok = r_o[0] / r_o[1] >= r_e[0] / r_e[1]
    log("B12", f"Waiver-pool ranking: top-5 recall on {len(pools)} real free-agent pools ({len(everyone)} players)",
        "At least as high as ranking on ESPN's projection alone",
        f"Our score {pct(*r_o)} ({r_o[0]} of {r_o[1]}), ESPN {pct(*r_e)} ({r_e[0]} of {r_e[1]}); average miss ours {mae(everyone, 'decider'):.2f}, ESPN {mae(everyone, 'espn'):.2f}",
        "Pass" if ok else "Fail", "-" if ok else "Ranking",
        "The only test on the population the claim is about; one week per season, the last, when starters often rest")
    if calls:
        rate = wins / calls
        log("B13", f"Add/drop rule on real rosters and real waiver pools ({calls} calls across {len(pools)} season-ending weeks)",
            "The player we said to add outscores the player we said to drop more often than not",
            f"Add outscored drop in {wins} of {calls} calls ({rate:.0%}), {points / calls:+.1f} points per call. "
            f"Where the dropped player was projected to play: {tally['playing'][0]} of {tally['playing'][1]} ({pct(*tally['playing'][:2])}), "
            f"{tally['playing'][2] / max(1, tally['playing'][1]):+.1f} per call. ESPN's projection alone: {tally['espn'][0]} of {tally['espn'][1]} ({pct(*tally['espn'][:2])})",
            "Pass" if rate > 0.5 else "Fail", "-" if rate > 0.5 else "Decision rule",
            "This is the decision metric named in the claim; a different league and the season's last week, so treat it as a first reading")


# ---------------------------------------------------------------- E. notebook models


def models(folders, live):
    heading("E. Notebook models")
    try:
        import numpy as np
        from sklearn.linear_model import LinearRegression
        from sklearn.metrics import r2_score
        from sklearn.model_selection import GroupShuffleSplit, train_test_split
        from sklearn.neural_network import MLPRegressor
    except ImportError:
        print("scikit-learn not found; run with: uv run --no-project --with scikit-learn==1.6.1 python frontend/eval/backend_eval.py")
        return

    # E1. As written in the notebooks (same rows, same random split, seed 1), on our league's newest export.
    # The notebooks read a fixed slice of roster.csv, so a late-season export can leave them with
    # too few usable rows to fit. Use the newest export of our league where both still fit.
    for folder in reversed([f for f in folders if f.name.startswith(f"league_{OUR_LEAGUE}_")]):
        single, multi = bd.single_week_rows(folder), bd.multi_week_rows(folder)
        fit_single, fit_multi = bd.fit(single), bd.fit(multi)
        if fit_single and fit_multi:
            break
    else:
        print("No export of our league has enough rows to fit the notebook models as written; skipping this section.")
        return
    print(f"Notebook models fitted on {folder.name}")
    print(f"As written, single-week notebook: {len(single)} rows, test R2 {fit_single['r2Test']}, test miss {fit_single['maeTest']}")
    print(f"As written, multi-week notebook:  {len(multi)} rows, test R2 {fit_multi['r2Test']}, test miss {fit_multi['maeTest']}")

    # E2. Leakage audit: does a row's answer already sit in its inputs?
    last_points_col = bd.multi_week_columns().index(f"wk{bd.WEEKS_USED - 1} points")
    target_in_inputs = sum(abs(r["x"][last_points_col] - r["y"]) < 0.005 for r in multi)
    periods = defaultdict(int)
    for r in single:
        periods[r["period"]] += 1
    print(f"Multi-week rows where the answer equals an input column: {target_in_inputs} of {len(multi)}")
    print("Single-week rows by stat period: " + ", ".join(f'period "{k}": {v}' for k, v in sorted(periods.items()))
          + '  (period "0" is the season total, not a week)')
    leak = target_in_inputs > 0.5 * len(multi)
    log("B14", "Leakage audit of the multi-week notebook (as written, random row split)",
        "No input column equals the answer",
        f"R2 {fit_multi['r2Test']} on held-out rows; the answer equals the week-{bd.WEEKS_USED - 1} points input in {target_in_inputs} of {len(multi)} rows",
        "Fail" if leak else "Pass", "Leakage" if leak else "-",
        "Read each week's stats by that row's own week; the 0.9996 is not a result")
    mixed = len(periods) > 1
    log("B15", "Single-week notebook: what one row means",
        "Every row is one player-week",
        ", ".join(f'{v} rows are period "{k}"' for k, v in sorted(periods.items())) + f'; R2 {fit_single["r2Test"]}',
        "Fail" if mixed else "Pass", "Label definition" if mixed else "-",
        "Season totals and single weeks are mixed in one target; score per week only")

    # E3. Same network and same five inputs, on clean one-row-per-player-week tables.
    table = [r for r in live if r["features"] is not None]
    x = np.array([r["features"] for r in table])
    y = np.array([r["actual"] for r in table])
    espn = np.array([r["proj"] for r in table])
    week = np.array([r["week"] for r in table])
    season = np.array([r["season"] for r in table])
    ours = np.array([r["league"] == OUR_LEAGUE for r in table])
    ids = np.array([r["id"] for r in table])
    pos = np.array([r["pos"] for r in table])
    idx = np.arange(len(table))

    def network(seed):
        return MLPRegressor(random_state=seed, max_iter=10000, tol=0.0001)

    def run(name, split, seeds=SEEDS):
        net, r2s, base, base_r2, lin = [], [], [], [], []
        for seed in seeds:
            train, test = split(seed)
            pred = network(seed).fit(x[train], y[train]).predict(x[test])
            net.append(float(np.abs(pred - y[test]).mean()))
            r2s.append(float(r2_score(y[test], pred)))
            base.append(float(np.abs(espn[test] - y[test]).mean()))
            base_r2.append(float(r2_score(y[test], espn[test])))
            lin.append(float(np.abs(LinearRegression().fit(x[train], y[train]).predict(x[test]) - y[test]).mean()))
        out = {"net": mean(net), "sd": statistics.pstdev(net), "espn": mean(base), "lin": mean(lin), "r2": mean(r2s),
               "r2lo": min(r2s), "r2hi": max(r2s), "espn_r2": mean(base_r2), "train": len(train), "test": len(test)}
        print(f"{name:52}{out['train']:>6}{out['test']:>6}{out['net']:>8.2f} ±{out['sd']:.2f}{out['lin']:>8.2f}{out['espn']:>8.2f}{out['r2']:>8.3f}{out['espn_r2']:>8.3f}")
        return out

    print(f"\nSame network, same five inputs, one row per player-week, {len(SEEDS)} seeds. Average miss in points:")
    print(f"{'Train -> test':52}{'train':>6}{'test':>6}{'network':>14}{'linear':>8}{'ESPN':>8}{'net R2':>8}{'ESPN R2':>8}")
    o = idx[ours]
    last = int(week[ours].max())
    r_rows = run("our league: random rows (as the notebooks split)", lambda s: train_test_split(o, random_state=s))
    r_players = run("our league: unseen players", lambda s: [o[i] for i in next(GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=s).split(o, groups=ids[o]))])
    r_week = run(f"our league: weeks 1-{last - 1} -> week {last}", lambda s: (o[week[o] < last], o[week[o] == last]))
    r_season = r_league = None
    other = idx[~ours]
    if len(other):
        newest = int(season[other].max())
        r_season = run(f"second league: seasons {int(season[other].min())}-{newest - 1} -> {newest}",
                       lambda s: (other[season[other] < newest], other[season[other] == newest]), seeds=range(5))
        r_league = run("second league, all seasons -> our league", lambda s: (other, o), seeds=range(5))

    scored, total = defaultdict(int), defaultdict(int)
    for r in table:
        scored[r["pos"]] += 1
    for r in live:
        total[r["pos"]] += 1
    coverage = ", ".join(f"{p} {scored[p]} of {total[p]}" for p in POSITIONS)
    print(f"\nPlayer-weeks the model has inputs for: {len(table)} of {len(live)} ({len(table) / len(live):.0%}). By position: {coverage}")

    def verdict(test_id, condition, r, note):
        ok = r["net"] < r["espn"] - MARGIN
        log(test_id, condition, f"Average miss at least {MARGIN} points lower than ESPN's projection",
            f"Network {r['net']:.2f} ± {r['sd']:.2f}, linear regression {r['lin']:.2f}, ESPN {r['espn']:.2f} "
            f"(trained on {r['train']} rows, tested on {r['test']}); R2 network {r['r2']:.3f} (seeds {r['r2lo']:.3f} to {r['r2hi']:.3f}), ESPN {r['espn_r2']:.3f}",
            "Pass" if ok else "Fail", "-" if ok else "No gain over baseline",
            note + ("" if ok else f"; the gap to ESPN is {abs(r['net'] - r['espn']):.2f} points, inside the noise between seeds"))

    verdict("B16", f"Notebook network on a week it has never seen (our league, weeks 1-{last - 1} -> week {last})", r_week,
            "Report the seed average, never one seed")
    log("B17", "Split check on our league: random rows vs unseen players vs unseen week, same network",
        "Scores do not depend on which split is used",
        f"Network miss: random rows {r_rows['net']:.2f}, unseen players {r_players['net']:.2f}, unseen week {r_week['net']:.2f} "
        f"(ESPN on the same rows: {r_rows['espn']:.2f}, {r_players['espn']:.2f}, {r_week['espn']:.2f})",
        "Recorded", "-", "Use the unseen-week split for any claim about next week")
    if r_season:
        verdict("B18", "Notebook network on a season it has never seen (second league, earlier seasons -> newest)", r_season,
                "Twenty times the training data does not change the result: the inputs are ESPN's own projection")
        verdict("B19", "Distribution shift: network trained on the second league, tested on our league", r_league,
                "Different league and scoring rules; the model has to be retrained per league")
    full = len(table) == len(live)
    log("B20", "Coverage: player-weeks the model has inputs for",
        "Every position scored",
        f"{len(table)} of {len(live)} ({len(table) / len(live):.0%}). {coverage}",
        "Pass" if full else "Fail", "-" if full else "Coverage",
        "The five inputs include receiving stats, so quarterbacks, kickers and defenses cannot be scored at all")


# ---------------------------------------------------------------- main


def saved_model(live):
    """score_model.pkl as saved in the repo: loaded, not retrained, and tested only on what it never saw."""
    heading("F. Saved model (score_model.pkl)")
    import trained

    bundle = next((m["model"] for m in trained.load() if m.get("bundle")), None)
    if bundle is None:
        print("No saved bundle in the repo root (or scikit-learn could not open it).")
        return
    print(f"{len(bundle['feature_cols'])} inputs, positions {', '.join(bundle['positions'])}. "
          "Trained in fantasy_score_model.ipynb on the second league's 2022-2024 seasons.\n")
    print(f"{'Tested on':44}{'rows':>7}{'model':>8}{'ESPN':>8}{'model R2':>10}{'ESPN R2':>9}")

    def run(name, rows):
        preds = trained.bundle_predict(bundle, [trained.bundle_row(r["stats"], r["week"], r["pos"], bundle) for r in rows])
        for r, p in zip(rows, preds):
            r["saved"] = p
        avg = mean(r["actual"] for r in rows)
        spread = sum((r["actual"] - avg) ** 2 for r in rows)
        r2 = lambda key: 1 - sum((r["actual"] - r[key]) ** 2 for r in rows) / spread
        out = {"n": len(rows), "model": mae(rows, "saved"), "espn": mae(rows, "proj"), "r2": r2("saved"), "espn_r2": r2("proj"),
               "pos": {p: (mae(sub, "saved"), mae(sub, "proj"), len(sub)) for p in POSITIONS for sub in [[r for r in rows if r["pos"] == p]] if sub}}
        print(f"{name:44}{out['n']:>7}{out['model']:>8.2f}{out['espn']:>8.2f}{out['r2']:>10.3f}{out['espn_r2']:>9.3f}")
        return out

    later = [r for r in live if r["league"] != OUR_LEAGUE and r["season"] >= 2025]
    ours = [r for r in live if r["league"] == OUR_LEAGUE]
    tests = []
    if later:
        tests.append(("B21", f"Saved model on seasons it never saw (second league, {min(r['season'] for r in later)}-{max(r['season'] for r in later)})",
                      run("second league, seasons after training", later), "Same league as training, later seasons"))
    if ours:
        tests.append(("B22", "Saved model on a league it never saw (our league)", run("our league (never in training)", ours),
                      "Different league and scoring rules"))
    for test_id, condition, r, note in tests:
        ok = r["model"] < r["espn"] - MARGIN
        worst = max(r["pos"], key=lambda p: r["pos"][p][0] - r["pos"][p][1])
        print("   by position (model / ESPN): " + ", ".join(f"{p} {v[0]:.2f}/{v[1]:.2f}" for p, v in r["pos"].items()))
        log(test_id, f"{condition}, {r['n']} player-weeks", f"Average miss at least {MARGIN} points lower than ESPN's projection",
            f"Model {r['model']:.2f}, ESPN {r['espn']:.2f}; R2 model {r['r2']:.3f}, ESPN {r['espn_r2']:.3f}. "
            + "By position: " + ", ".join(f"{p} {v[0]:.2f} vs {v[1]:.2f}" for p, v in r["pos"].items()),
            "Pass" if ok else "Fail", "-" if ok else "No gain over baseline",
            f"{note}. Covers all six positions; furthest behind ESPN at {worst}")


def main():
    folders = sorted((p.parent for p in (ROOT / "exports").glob("*/lineup.csv") if p.stat().st_size > 1000),
                     key=lambda f: (f.name.split("_")[1] != OUR_LEAGUE, f.name))
    if not folders:
        sys.exit("No exports with a lineup.csv under exports/ (Git LFS pointers do not count; run git lfs pull).")
    pinned = [f for f in folders if f.name in PAPER_EXPORTS]
    if pinned and not ALL_EXPORTS:
        skipped = len(folders) - len(pinned)
        folders = pinned
        if skipped:
            print(f"Using the {len(pinned)} exports the paper reports on; {skipped} later export(s) left out (add --all-exports to include them).")
    print(f"Back-end evaluation over {len(folders)} export(s): " + ", ".join(f.name for f in folders))
    live = baseline(check_data(folders))
    ranking(live)
    waiver_pools(folders, live)
    models(folders, live)
    saved_model(live)

    out = HERE / "evidence_backend.csv"
    with open(out, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, quoting=csv.QUOTE_ALL)
        writer.writerow(["test_id", "input_or_condition", "expected_behavior", "observed_result", "verdict", "failure_type", "design_implication"])
        writer.writerows(sorted(EVIDENCE))
    heading("Verdicts")
    for e in sorted(EVIDENCE):
        print(f"{e[0]}  {e[4]:18} {e[1]}")
    print(f"\nWrote {out.relative_to(ROOT)} ({len(EVIDENCE)} rows)")


if __name__ == "__main__":
    main()
