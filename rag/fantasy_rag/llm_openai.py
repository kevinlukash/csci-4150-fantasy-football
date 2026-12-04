"""Generation with the OpenAI (ChatGPT) API. Used exactly like ClaudeGenerator; the two are interchangeable.

API key: run `export OPENAI_API_KEY=sk-...` in the terminal. Never put it in code or commit it to git.
"""
from __future__ import annotations

from openai import OpenAI

from .llm import SYSTEM_PROMPT


class OpenAIGenerator:
    def __init__(
        self,
        model: str = "gpt-5.5",
        max_output_tokens: int = 16000,
        language: str | None = None,  # e.g. "Chinese"
        client: OpenAI | None = None,
    ):
        self.client = client or OpenAI()  # reads OPENAI_API_KEY automatically
        self.model = model
        self.max_output_tokens = max_output_tokens
        self.instructions = SYSTEM_PROMPT + (f" Answer in {language}." if language else "")
        self.last_usage = None

    def __call__(self, prompt: str) -> str:
        response = self.client.responses.create(
            model=self.model,
            instructions=self.instructions,
            input=prompt,
            max_output_tokens=self.max_output_tokens,
        )
        self.last_usage = response.usage

        text = response.output_text.strip()
        if response.status == "incomplete" and response.incomplete_details:
            reason = response.incomplete_details.reason
            text += f"\n[Answer incomplete: {reason}]"
        return text
