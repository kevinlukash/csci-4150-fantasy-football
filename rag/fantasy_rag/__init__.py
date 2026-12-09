from .config import RAGConfig
from .loader import Document, load_documents
from .rag import FantasyRAG


def __getattr__(name):
    # Lazy import: teammates who don't use an LLM don't need anthropic / openai / ollama installed
    if name == "ClaudeGenerator":
        from .llm import ClaudeGenerator
        return ClaudeGenerator
    if name == "OpenAIGenerator":
        from .llm_openai import OpenAIGenerator
        return OpenAIGenerator
    if name == "OllamaGenerator":
        from .llm_ollama import OllamaGenerator
        return OllamaGenerator
    raise AttributeError(name)


__all__ = ["FantasyRAG", "RAGConfig", "Document", "load_documents", "ClaudeGenerator", "OpenAIGenerator", "OllamaGenerator"]
