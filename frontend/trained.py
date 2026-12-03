"""The saved neural networks (*.pkl in the repo root) and how the page uses them.

Two kinds of file are understood.

A bundle, as fantasy_score_model.ipynb saves it (score_model.pkl): a dictionary
holding the fitted pipeline together with its own input list ("feature_cols")
and positions. It describes itself, so it is used as soon as it is in the repo.
One row is one player in one week, built only from ESPN's projection for that
week, so it can score any player the export has a projection for.

A bare model (Quarterback.pkl, Reciever.pkl): only numbers in, number out. It
does not record which stats it was trained on or in what order. That list lives
in model_inputs.json next to this file. Until a model's entry there is filled in
and marked "confirmed", the page shows the model as loaded but does not show
predictions from it, because a wrong input order would produce confident nonsense.

model_inputs.json, one entry per file:

    "Reciever.pkl": {
      "label": "Receiver model",
      "positions": ["WR", "TE"],        which players it scores
      "weeks": 4,                        how many weeks one row covers
      "inputs": ["projected_points"],    stats read for each week, in training order
      "pastPoints": true,                actual points of the earlier weeks are inputs too
      "confirmed": false                 set true once checked against the training notebook
    }

A row is built the way the multi-week notebook builds it: for each earlier week
the week's inputs then that week's actual points, and for the week being
predicted the inputs alone.
"""

from __future__ import annotations

import json
import re
import warnings
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SPEC = HERE / "model_inputs.json"


def _spec() -> dict:
    try:
        return json.loads(SPEC.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _width(entry: dict) -> int:
    weeks, inputs = int(entry.get("weeks") or 0), entry.get("inputs") or []
    return weeks * len(inputs) + (weeks - 1 if entry.get("pastPoints") else 0)


def load() -> list[dict]:
    """Every saved model with what can be read off the file itself."""
    spec = _spec()
    found = []
    for path in sorted(ROOT.glob("*.pkl")):
        entry = spec.get(path.name, {})
        info = {
            "file": path.name,
            "label": entry.get("label") or path.stem,
            "bytes": path.stat().st_size,
            "positions": entry.get("positions") or [],
            "weeks": entry.get("weeks"),
            "inputs": entry.get("inputs") or [],
            "pastPoints": bool(entry.get("pastPoints")),
            "note": entry.get("note"),
            "ready": False,
            "scored": 0,
            "pool": 0,
            "model": None,
        }
        try:
            import joblib

            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                model = joblib.load(path)
            version = next((m.group(1) for w in caught for m in [re.search(r"from version ([\d.]+)", str(w.message))] if m), None)
            if version is None:
                import sklearn

                version = sklearn.__version__
            if isinstance(model, dict) and "model" in model and "feature_cols" in model:
                bundle, net = model, model["model"]
                net = net.steps[-1][1] if hasattr(net, "steps") else net
                kind = bundle.get("player_type", "ALL")
                info.update(
                    label=entry.get("label") or "Score model",
                    kind="pipeline (scaler + MLPRegressor)",
                    expects=len(bundle["feature_cols"]),
                    hidden=[int(n) for n in net.hidden_layer_sizes],
                    passes=int(net.n_iter_),
                    trainedWith=version,
                    positions=list(bundle.get("positions") or []) if kind == "ALL" else [kind],
                    weeks=1,
                    inputs=list(bundle["feature_cols"]),
                    note=entry.get("note") or "Saved by fantasy_score_model.ipynb with its own input list. Trained on seasons 2022 to 2024 "
                                              "of the 2022 to 2026 export; one row is one player in one week, from ESPN's pre-game projection.",
                    bundle=True,
                    ready=True,
                    status="Ready.",
                    model=bundle,
                )
                found.append(info)
                continue
            info.update(
                kind=type(model).__name__,
                expects=int(model.n_features_in_),
                hidden=[int(n) for n in model.hidden_layer_sizes],
                passes=int(model.n_iter_),
                loss=round(float(model.loss_), 1),
                trainedWith=version,
                model=model,
            )
        except ImportError:
            info["status"] = "Found, but scikit-learn is not installed here, so it could not be opened."
            found.append(info)
            continue
        except Exception as exc:  # a file that is not a model, or one saved by an incompatible version
            info["status"] = f"Could not be opened ({type(exc).__name__})."
            info["model"] = None
            found.append(info)
            continue

        if not entry.get("inputs"):
            info["status"] = f"Loaded. It expects {info['expects']} inputs, and the list of what they are has not been filled in yet."
        elif _width(entry) != info["expects"]:
            info["status"] = f"Loaded. The input list describes {_width(entry)} inputs but the model expects {info['expects']}, so it is not used."
        elif not entry.get("confirmed"):
            info["status"] = (f"Loaded. The input list matches the {info['expects']} inputs it expects but has not been "
                              "confirmed against the training notebook, so predictions are held back.")
        else:
            info["ready"] = True
            info["status"] = "Ready."
        found.append(info)
    return found


def _week_inputs(stats: dict, names: list[str]):
    values = []
    for name in names:
        node = stats
        if name.startswith("projected_breakdown_"):
            node, name = stats.get("projected_breakdown") or {}, name[len("projected_breakdown_"):]
        elif name.startswith("breakdown_"):
            node, name = stats.get("breakdown") or {}, name[len("breakdown_"):]
        if node.get(name) is None:
            return None
        values.append(float(node[name]))
    return values


def bundle_row(stats: dict, week: int, position: str, bundle: dict) -> list[float]:
    """One input row, the way predict_game in fantasy_score_model.ipynb builds it."""
    feats = {"week": int(week), "projected_points": stats.get("projected_points")}
    for name, value in (stats.get("projected_breakdown") or {}).items():
        feats["projected_breakdown_" + name] = value
    for p in bundle.get("positions") or []:
        feats["pos_" + p] = 1.0 if position == p else 0.0
    return [float(feats.get(c) or 0.0) for c in bundle["feature_cols"]]


def bundle_predict(bundle: dict, rows: list[list[float]]) -> list[float]:
    if not rows:
        return []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # the pipeline was fitted on named columns; the order here is the same
        return [float(v) for v in bundle["model"].predict(rows)]


def _check(bundle, positions, folder, week, read, loads) -> dict | None:
    """The model against ESPN on this league's finished weeks: every rostered player-week with a result."""
    rows, kept = [], []
    for r in read(folder, "lineup.csv"):
        if not int(r["week"]) < week or r["position"] not in positions:
            continue
        stats = loads(r["stats"], {}).get(r["week"]) or {}
        if stats.get("points") is None or stats.get("projected_points") is None:
            continue
        rows.append(bundle_row(stats, int(r["week"]), r["position"], bundle))
        kept.append({"name": r["name"], "pos": r["position"], "week": int(r["week"]),
                     "proj": float(stats["projected_points"]), "y": float(stats["points"])})
    if len(kept) < 20:
        return None
    for k, pred in zip(kept, bundle_predict(bundle, rows)):
        k["pred"] = round(pred, 2)
    n = len(kept)
    mean = sum(k["y"] for k in kept) / n
    spread = sum((k["y"] - mean) ** 2 for k in kept) or 1.0

    def r2(key):
        return round(1 - sum((k["y"] - k[key]) ** 2 for k in kept) / spread, 3)

    def miss(key, subset=kept):
        return round(sum(abs(k["y"] - k[key]) for k in subset) / len(subset), 2)

    return {
        "rows": n,
        "weeks": [min(k["week"] for k in kept), max(k["week"] for k in kept)],
        "missModel": miss("pred"), "missEspn": miss("proj"), "r2Model": r2("pred"), "r2Espn": r2("proj"),
        "byPos": [{"pos": p, "rows": len(sub), "missModel": miss("pred", sub), "missEspn": miss("proj", sub)}
                  for p in positions for sub in [[k for k in kept if k["pos"] == p]] if sub],
        "sample": kept if n <= 1200 else kept[:: n // 1200 + 1],
    }


def score(folder, players, week, read, loads) -> list[dict]:
    """Describe each saved model and, for the ready ones, put a prediction on every player it can score.

    `players` are the page's available players; a prediction lands in p["nn"] with the model's label in p["nnBy"].
    A bundle scores from this week's projection alone. A bare multi-week model also needs earlier weeks, which
    come from lineup.csv and exist only for weeks a player spent on a roster in this league.
    """
    models = load()
    for p in players:
        p.setdefault("nn", None)
        p.setdefault("nnBy", None)
    current = {}
    if any(m["ready"] for m in models):
        current = {r["playerId"]: loads(r["stats"], {}).get(str(week)) for r in read(folder, "waiver.csv")}
    if any(m["ready"] and not m.get("bundle") for m in models):
        history = defaultdict(dict)
        for row in read(folder, "lineup.csv"):
            stats = loads(row["stats"], {}).get(row["week"])
            if stats:
                history[row["playerId"]][int(row["week"])] = stats

    # Bare models first, so a bundle's prediction is the one shown when both can score a player.
    for m in sorted(models, key=lambda m: bool(m.get("bundle"))):
        model = m.pop("model")
        if not m["ready"]:
            continue
        pool = [p for p in players if p["pos"] in m["positions"]]
        m["pool"] = len(pool)
        if m.get("bundle"):
            targets = [p for p in pool if (current.get(p["id"]) or {}).get("projected_points") is not None]
            rows = [bundle_row(current[p["id"]], week, p["pos"], model) for p in targets]
            for p, value in zip(targets, bundle_predict(model, rows)):
                p["nn"], p["nnBy"] = round(value, 2), m["label"]
            m["scored"] = len(rows)
            m["status"] = (f"In use. Scores {len(rows)} of {len(pool)} available players, every one ESPN has a week {week} "
                           "projection for, at all positions.")
            m["check"] = _check(model, m["positions"], folder, week, read, loads)
            continue
        rows, targets = [], []
        for p in pool:
            row, ok = [], True
            for wk in range(week - m["weeks"] + 1, week):
                stats = history[p["id"]].get(wk)
                inputs = _week_inputs(stats, m["inputs"]) if stats else None
                if inputs is None or (m["pastPoints"] and stats.get("points") is None):
                    ok = False
                    break
                row += inputs + ([float(stats["points"])] if m["pastPoints"] else [])
            now = _week_inputs(current.get(p["id"]) or {}, m["inputs"]) if ok else None
            if now is None:
                continue
            rows.append(row + now)
            targets.append(p)
        if rows:
            for p, value in zip(targets, model.predict(rows)):
                p["nn"], p["nnBy"] = round(float(value), 2), m["label"]
        m["scored"] = len(rows)
        m["status"] = f"Ready. Scores {len(rows)} of {len(pool)} available players at {', '.join(m['positions'])}."
        if m["weeks"] > 1 and len(rows) < len(pool):
            m["status"] += (f" The rest have no weekly history in the export: each row needs the {m['weeks'] - 1} weeks before "
                            "this one, and the export keeps weekly numbers only for weeks a player spent on a roster.")
    return sorted(models, key=lambda m: not m["ready"])
