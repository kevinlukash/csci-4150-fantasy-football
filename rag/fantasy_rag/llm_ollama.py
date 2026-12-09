"""Generation with a local model served by Ollama (e.g. Llama). Free, no API key.

Used exactly like ClaudeGenerator / OpenAIGenerator; they are interchangeable.

Setup (once):
    curl -fsSL https://ollama.com/install.sh | sh
    ollama pull llama3.1:8b
"""
from __future__ import annotations

from types import SimpleNamespace

import ollama

from .llm import SYSTEM_PROMPT


class OllamaGenerator:
    def __init__(
        self,
        model: str = "llama3.1:8b",
        host: str | None = None,       # defaults to http://localhost:11434 (or OLLAMA_HOST)
        temperature: float = 0.2,      # low = more factual and consistent answers
        language: str | None = None,   # e.g. "Chinese"
    ):
        self.client = ollama.Client(host=host)
        self.model = model
        self.temperature = temperature
        self.system = SYSTEM_PROMPT + (f" Answer in {language}." if language else "")
        self.last_usage = None

    def __call__(self, prompt: str) -> str:
        try:
            response = self.client.chat(
                model=self.model,
                messages=[
                    {"role": "system", "content": self.system},
                    {"role": "user", "content": prompt},
                ],
                options={"temperature": self.temperature},
            )
        except ConnectionError as e:
            raise RuntimeError(
                "Cannot reach the Ollama server. Start it with `ollama serve` (or check that Ollama is installed)."
            ) from e
        except ollama.ResponseError as e:
            if e.status_code == 404:
                raise RuntimeError(f"Model '{self.model}' is not downloaded. Run: ollama pull {self.model}") from e
            raise

        # Same attribute names as the Claude/OpenAI generators so demo code works unchanged
        self.last_usage = SimpleNamespace(
            input_tokens=response.prompt_eval_count or 0,
            output_tokens=response.eval_count or 0,
        )
        text = (response.message.content or "").strip()
        if response.done_reason == "length":
            text += "\n[Answer truncated: hit the length limit]"
        return text
