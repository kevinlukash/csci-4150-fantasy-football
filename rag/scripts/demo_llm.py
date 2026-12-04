"""Demo of LLM generation.
Run first: python scripts/build_index.py --data data/sample

    python scripts/demo_llm.py                       # local Llama via Ollama (default, free)
    python scripts/demo_llm.py --provider claude     # needs: export ANTHROPIC_API_KEY=sk-ant-...
    python scripts/demo_llm.py --provider openai     # needs: export OPENAI_API_KEY=sk-...
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fantasy_rag import FantasyRAG  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--provider", choices=["ollama", "claude", "openai"], default="ollama")
parser.add_argument("--model", default=None, help="override the default model")
args = parser.parse_args()

if args.provider == "ollama":
    from fantasy_rag import OllamaGenerator as Gen
elif args.provider == "claude":
    from fantasy_rag import ClaudeGenerator as Gen
else:
    from fantasy_rag import OpenAIGenerator as Gen
llm = Gen(**({"model": args.model} if args.model else {}))
print(f"Using {args.provider}: {llm.model}")

rag = FantasyRAG.load("index")

print("=" * 60, "\n1) explain: explain the neural network's prediction")
print(rag.explain("Marcus Hale", season=2025, week=12, prediction="drop", generator=llm))

print("=" * 60, "\n2) ask: free-form Q&A")
answer, hits = rag.ask("Which running back should I pick up from waivers this week?",
                       generator=llm, season=2025, before_week=12)
print(answer)
print(f"\n({len(hits)} evidence passages used; tokens: input {llm.last_usage.input_tokens}, output {llm.last_usage.output_tokens})")
