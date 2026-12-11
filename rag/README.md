# FantasyRAG — RAG Module for NFL Fantasy Roster Decisions

This module turns **text** (news, injury reports, expert analysis) into a searchable knowledge base for our neural network and, later, an LLM.

## 1. What is RAG

**RAG (Retrieval-Augmented Generation)**: first **retrieve** the text most relevant to a question from a knowledge base, then hand it to a model.

```
documents → chunk → embed → vector store
                                │
query → embed → cosine search ──┘ → top-k relevant passages
```

## 2. Role in this project

Neural networks only take numbers, but key signals ("he's injured", "he was benched") are text. The module supports two uses:

| Use | API | Description |
|---|---|---|
| **A: features for the NN** | `player_features()` / `batch_features()` | Turns a player's recent text into a fixed-length numeric vector to concatenate with stat features |
| **B: explain predictions** | `explain()` / `build_prompt()` | Retrieves evidence for the NN's prediction (e.g. drop / add); can plug in an LLM later |

## 3. Installation

All commands below run from this `rag/` folder:

```bash
cd rag

# One-time (Ubuntu/WSL doesn't ship venv by default)
sudo apt install -y python3-venv python3-pip

# Keep the venv outside OneDrive so ~2GB of dependencies isn't synced to the cloud
python3 -m venv ~/.venvs/fantasy-rag
source ~/.venvs/fantasy-rag/bin/activate
pip install -r requirements.txt
```

The embedding model (`BAAI/bge-small-en-v1.5`, ~130MB) downloads automatically on first run.

## 4. Quick start

Data is not committed (see section 5). The quickest source is a league export, which already holds
ESPN's weekly note on every available player:

```bash
python scripts/notes_from_export.py ../exports/<an export folder>   # writes data/raw/espn_notes.csv
```

Or put your own files into `data/raw/`. Then:

```bash
python scripts/build_index.py      # reads data/raw/, saves the index to index/
python -c "from fantasy_rag import FantasyRAG; print(FantasyRAG.load('index').explain('Seth McGowan', season=2026, week=12, prediction='drop'))"
```

`scripts/demo.py` uses fictional sample players, so it only shows evidence if your data contains them.

## 5. Data format

`.csv`, `.jsonl`, `.txt`, `.md` files in `data/raw/` are supported. Recommended CSV columns:

| Column | Required | Description |
|---|---|---|
| `text` | ✅ | Body text |
| `player` | recommended | Player name (used for filtering and features) |
| `season`, `week` | recommended | Season and week (**key to preventing data leakage**) |
| `team`, `source` | optional | Team; source (news / injury_report / analysis …) |

If your column names differ, leave the data alone and just edit the `columns` mapping in `fantasy_rag/config.py`.

**Injury-report pages copied as text:** put the `.txt` in `data/source/` (not `data/raw/`, or it is loaded as one big document) and convert it to CSV:

```bash
python scripts/convert_injury_report.py data/source/injuryReportTo11-23.txt --season 2026 --week1 2026-09-10 --out data/raw/injury_reports_2026.csv
python scripts/build_index.py
```

News dated on or after Week N's Thursday kickoff gets `week = N`; offseason news gets `week = 0`. The news text is copyrighted, so `data/source/` and `data/raw/*` are git-ignored: each teammate keeps their own copy.

## 6. API (for teammates)

```python
from fantasy_rag import FantasyRAG

rag = FantasyRAG.load("index")

# Retrieval
hits = rag.retrieve("is he injured?", player="Marcus Hale", season=2025, before_week=12)
for doc, score in hits:
    print(score, doc.text, doc.metadata)

# Use A: NN features
x = rag.player_features("Marcus Hale", season=2025, week=12)        # shape: (391,)
X = rag.batch_features([("Marcus Hale", 2025, 12), ("Leo Ortiz", 2025, 12)])  # shape: (2, 391)
names = rag.feature_names()                                         # name of each dimension

# Use B: explanation
print(rag.explain("Marcus Hale", season=2025, week=12, prediction="drop"))
# To use an LLM later, pass any "prompt -> str" function:
# rag.explain(..., generator=my_llm_function)
```

### LLM generation (local Llama by default — free, no API key)

**One-time setup** (install Ollama and download Llama 3.1 8B, ~4.9 GB):
```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull llama3.1:8b
python scripts/demo_llm.py
```
If you see "Cannot reach the Ollama server", start it with `ollama serve` in another terminal.

```python
from fantasy_rag import FantasyRAG, OllamaGenerator

rag = FantasyRAG.load("index")
llm = OllamaGenerator()   # default model: llama3.1:8b; language="Chinese" for Chinese answers

# Explain an NN prediction
print(rag.explain("Marcus Hale", season=2025, week=12, prediction="drop", generator=llm))

# Free-form Q&A (full RAG: retrieve + generate)
answer, evidence = rag.ask("Who should I pick up at RB?", generator=llm, season=2025, before_week=12)
```

- Other local models: `ollama pull <name>`, then `OllamaGenerator(model="<name>")` (e.g. `llama3.2:3b` is smaller and faster).
- **Cloud APIs (optional)**: `ClaudeGenerator()` (`export ANTHROPIC_API_KEY=...`, `--provider claude`) or `OpenAIGenerator()` (`export OPENAI_API_KEY=...`, `--provider openai`). All three generators are interchangeable; nothing else changes.
- `llm.last_usage` holds the token usage of the last call.
- Teammates who don't use an LLM need nothing extra: without `generator`, `explain()` falls back to a template.

### Feature vector layout (391 dims with the default model)

| Dims | Name | Meaning |
|---|---|---|
| 384 | `rag_emb_*` | Mean embedding of recent text (semantic summary) |
| 5 | `rag_sig_*` | Similarity to injury / role-up / role-down / positive / negative probes |
| 1 | `rag_injury_status` | 0 healthy → 0.4 questionable → 0.9 out → 1.0 IR |
| 1 | `rag_num_docs` | log(number of documents), a proxy for attention |

Players with no text get an all-zero vector. If 384 dims is too many, add a `Linear(384, 16)` layer in the NN, or use only the last 7 dims.

### Connecting to the waiver wire page

`rag/__init__.py` is the bridge to `frontend/server.py`. Once `index/` is built, start the server
from the repo root with the extra packages and the page shows **Injury RAG connected**:

```bash
uv run --no-project --with scikit-learn==1.6.1 --with requests --with sentence-transformers --with pandas python frontend/server.py
```

The page's ranking rule still makes every add and drop call. The bridge feeds it each player's
latest injury status (a player whose report says out, doubtful or IR is not recommended), adds the
latest report on each player an answer names (use B), and fills the Injury report in the player
drawer, always with `before_week` set to the league's current week. See `frontend/README.md`.

## 7. ⚠️ Avoiding data leakage

When predicting week `w`, **use only text from before week `w`**. `player_features(…, week=w)` and `retrieve(…, before_week=w)` already keep only documents with `week < w` (default lookback: 2 weeks, configurable). When generating training rows, pass **each row's own week**.

## 8. Layout

```
__init__.py    bridge to the waiver wire page (frontend/server.py)
fantasy_rag/
  config.py    all tunable parameters (model, chunk size, column mapping…)
  loader.py    read csv/jsonl/txt → Document
  chunker.py   sentence-aware chunking
  store.py     numpy vector store (cosine search, save, load)
  rag.py       FantasyRAG main class (public API)
  llm.py       ClaudeGenerator (Claude API generation)
  llm_openai.py  OpenAIGenerator (ChatGPT API generation)
  llm_ollama.py  OllamaGenerator (local Llama via Ollama)
scripts/
  build_index.py   build the index
  convert_injury_report.py  copied injury-report .txt -> CSV
  notes_from_export.py      ESPN's weekly notes in a league export -> CSV
  demo.py          demo (no LLM)
  demo_llm.py      LLM generation demo (--provider ollama / claude / openai)
data/raw/      your real data
```

## 9. Next steps

- For Chinese text, switch to `BAAI/bge-small-zh-v1.5` in config
- For very large corpora (> 500k chunks), switch to FAISS
- Ablation: NN **with** vs. **without** RAG features, compare accuracy
