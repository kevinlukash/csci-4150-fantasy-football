"""Connects FantasyRAG to the waiver wire page.

frontend/server.py imports this folder as the module `rag` and calls:

    ready()                         -> (ok, note)            is there an index, and are the packages installed?
    statuses(names, context)        -> {name: {...}}         each player's latest injury status
    injury_report(player, context)  -> {"text", "sources"}   one player's news
    answer(question, context)       -> {"text", "sources"}   news on the players an answer is about

The index is rag/index, or the folder named in WAIVER_RAG_INDEX. Build it with
scripts/build_index.py (see README.md). Reports are quoted as they are. Set WAIVER_RAG_LLM to the
name of a fantasy_rag generator, such as OllamaGenerator, to have it write the summary instead.

Only text from before the league's current week is used, the same rule the features follow,
so a league exported in week 6 never shows news from week 6 or later.
"""
from __future__ import annotations

import importlib.util
import os
import re
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
INDEX = Path(os.environ.get("WAIVER_RAG_INDEX") or HERE / "index")
NEEDS = {"numpy": "numpy", "pandas": "pandas", "sentence_transformers": "sentence-transformers"}
QUERY = "{name} injury status, role, usage, matchup outlook"   # the query FantasyRAG.build_prompt uses
STATUS_WORDS = [(1.0, "On injured reserve"), (0.9, "Out"), (0.75, "Doubtful"), (0.4, "Questionable"),
                (0.25, "Limited"), (0.0, "No designation")]

_lock = threading.Lock()
_rag = None
_names: dict[str, str] = {}     # normalized name -> the spelling used in the index
_docs: dict[str, list] = {}     # normalized name -> that player's passages
_generator = None


def ready() -> tuple[bool, str]:
    missing = [f for f in ("vectors.npy", "docs.jsonl", "config.json") if not (INDEX / f).exists()]
    if missing:
        return False, f"no index in {INDEX} (build one with rag/scripts/build_index.py)"
    lacking = [pip for module, pip in NEEDS.items() if importlib.util.find_spec(module) is None]
    if lacking:
        return False, "start the server with " + " ".join(f"--with {name}" for name in lacking)
    return True, f"index in {INDEX}"


def _norm(name: str) -> str:
    words = re.sub(r"[^a-z0-9 ]", "", str(name).lower().replace("-", " ")).split()
    return " ".join(w for w in words if w not in ("jr", "sr", "ii", "iii", "iv", "v"))


def _load():
    global _rag, _generator
    with _lock:
        if _rag is None:
            from . import fantasy_rag
            rag = fantasy_rag.FantasyRAG.load(INDEX)
            for doc in rag.store.docs:
                player = doc.metadata.get("player")
                if player:
                    _names.setdefault(_norm(player), player)
                    _docs.setdefault(_norm(player), []).append(doc)
            wanted = os.environ.get("WAIVER_RAG_LLM", "").strip()
            try:
                _generator = getattr(fantasy_rag, wanted)() if wanted.endswith("Generator") else None
            except Exception:
                _generator = None   # its package or key is missing: quote the reports instead
            _rag = rag
    return _rag


def warm() -> None:
    """Load the index and the embedding model now, so the first question does not wait for them."""
    _load()._embed(["warm up"])


def _number(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _notes(name: str, context: dict, k: int) -> tuple[str | None, list]:
    """The k passages most relevant to this player's status, newest week first."""
    rag = _load()
    who = _names.get(_norm(name))
    if who is None:
        return None, []
    hits = rag.retrieve(QUERY.format(name=who), k=k, player=who,
                        season=_number((context.get("league") or {}).get("season")),
                        before_week=_number(context.get("week")))
    return who, sorted(hits, key=lambda hit: -(hit[0].metadata.get("week") or 0))


def _status(text: str) -> str:
    stated = re.search(r"\bstatus: ([^.]{2,40})\.", text)      # written by scripts/convert_injury_report.py
    if stated:
        return stated.group(1).strip()
    from .fantasy_rag.rag import _injury_score
    score = _injury_score(text)
    return next(word for level, word in STATUS_WORDS if score >= level)


def statuses(names: list, context: dict) -> dict:
    """Each named player's status in his latest report: {name: {"status", "level", "week"}}.

    level is the same 0 to 1 scale as the rag_injury_status feature (0.4 questionable, 0.75 doubtful,
    0.9 out, 1.0 injured reserve), and the same window applies: reports from the last
    feature_lookback_weeks weeks before the league's current week. Players with no report in
    that window are left out. The page treats 0.75 and up as not expected to play.
    """
    from .fantasy_rag.rag import _injury_score
    rag = _load()
    season, week = _number((context.get("league") or {}).get("season")), _number(context.get("week"))
    earliest = None if week is None else week - rag.cfg.feature_lookback_weeks
    found = {}
    for name in names:
        recent = [doc for doc in _docs.get(_norm(name), [])
                  if doc.metadata.get("season") in (None, season)
                  and (week is None or doc.metadata.get("week") is None or earliest <= doc.metadata["week"] < week)]
        if not recent:
            continue
        latest = max(doc.metadata.get("week") or 0 for doc in recent)
        best = None
        for doc in recent:
            if (doc.metadata.get("week") or 0) != latest:
                continue
            status = _status(doc.text)
            stated = re.search(r"\bstatus: ", doc.text) is not None
            level = _injury_score(status if stated else doc.text)
            if best is None or level > best["level"]:
                best = {"status": status, "level": level, "week": latest}
        found[str(name)] = best
    return found


def _body(text: str, limit: int) -> str:
    """The note without the 'Name (POS, TEAM) status: X.' prefix, cut at a sentence end."""
    text = re.sub(r"^.{0,80}?\bstatus: [^.]{2,40}\.\s*", "", text.strip())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    stop = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[: stop + 1] if stop > limit // 3 else cut.rstrip() + "..."


def _week(doc) -> str:
    week = doc.metadata.get("week")
    return "preseason" if week == 0 else f"week {week}" if week is not None else "undated"


def _sources(hits) -> list[str]:
    seen = []
    for doc, _ in hits:
        kind = str(doc.metadata.get("source") or "note").replace("_", " ")
        line = f"{kind.capitalize()}, {_week(doc)} ({doc.metadata.get('file', 'index')})"
        if line not in seen:
            seen.append(line)
    return seen


def _written(who: str, context: dict, k: int) -> str | None:
    """The configured generator's summary of this player's notes, or None without one."""
    if _generator is None:
        return None
    try:
        text, _ = _rag.ask(f"What is {who}'s injury status, and what does it mean for this week?", _generator, k=k,
                           player=who, season=_number((context.get("league") or {}).get("season")),
                           before_week=_number(context.get("week")))
        return str(text).strip() or None
    except Exception:
        return None     # no key, no local model running, and so on: quote the reports instead


def injury_report(player: dict, context: dict) -> dict:
    name = str(player.get("name") or "")
    who, hits = _notes(name, context, k=4)
    if not hits:
        return {"text": f"No news on {name} in the loaded reports from before week {context.get('week')}.", "sources": []}
    latest = hits[0][0]
    lines = [f"{_status(latest.text)} in the latest report ({_week(latest)})."]
    lines.append(_written(who, context, k=4) or _body(latest.text, 420))
    earlier = [f"{_week(doc)}: {_status(doc.text)}" for doc, _ in hits[1:] if doc.metadata.get("week") != latest.metadata.get("week")]
    if earlier:
        lines.append("Before that: " + "; ".join(dict.fromkeys(earlier)) + ".")
    return {"text": "\n".join(lines), "sources": _sources(hits)}


def answer(question: str, context: dict) -> dict:
    """News on the players the page's answer is about (context["mentioned"]).

    The page's own rule makes the add or drop call. This adds the reports behind it, and
    says nothing when no player is named, so a question the page declines stays declined.
    """
    lines, used = [], []
    for name in list(context.get("mentioned") or [])[:8]:
        who, hits = _notes(str(name), context, k=2)
        if hits:
            latest = hits[0][0]
            lines.append(f"{name}: {_status(latest.text)} ({_week(latest)}). "
                         + (_written(who, context, k=2) or _body(latest.text, 240)))
            used.extend(hits)
    return {"text": "\n".join(lines), "sources": _sources(used)}
