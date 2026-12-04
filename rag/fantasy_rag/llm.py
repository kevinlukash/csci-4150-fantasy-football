"""Step 5 (Generate): turn retrieved evidence into natural language with the Claude API.

ClaudeGenerator is a "prompt -> str" callable; pass it directly to
FantasyRAG.explain(..., generator=...) or FantasyRAG.ask(..., generator=...).

API key: run `export ANTHROPIC_API_KEY=sk-ant-...` in the terminal. Never put it in code or commit it to git.
"""
from __future__ import annotations

import anthropic

SYSTEM_PROMPT = (
    "You are a fantasy football analyst helping a user make NFL fantasy roster decisions. "
    "Base every claim only on the evidence passages provided in the user message, and cite them "
    "by number like [1]. If the evidence does not support an answer, say so plainly instead of "
    "guessing. Keep answers short (2-5 sentences) unless asked for more."
)


class ClaudeGenerator:
    def __init__(
        self,
        model: str = "claude-opus-5-5",
        effort: str = "medium",       # low | medium | high | xhigh | max; higher = more thorough and more expensive
        max_tokens: int = 16000,
        language: str | None = None,  # e.g. "Chinese" to have Claude answer in Chinese
        client: anthropic.Anthropic | None = None,
    ):
        self.client = client or anthropic.Anthropic()  # reads ANTHROPIC_API_KEY automatically
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.system = SYSTEM_PROMPT + (f" Answer in {language}." if language else "")
        self.last_usage = None  # token usage of the last call, for cost estimates

    def __call__(self, prompt: str) -> str:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=self.system,
            output_config={"effort": self.effort},
            # If a safety classifier wrongly declines the request, the server retries on another model
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": prompt}],
        )
        self.last_usage = response.usage

        if response.stop_reason == "refusal":
            return "[Claude declined to answer this request]"
        text = "".join(b.text for b in response.content if b.type == "text").strip()
        if response.stop_reason == "max_tokens":
            text += "\n[Answer truncated: hit the max token limit]"
        return text
