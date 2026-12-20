from app.llm.base import LLMProvider
from app.llm.factory import get_llm_provider

__all__ = [
    "LLMProvider",
    "ClaudeProvider",
    "OpenAIProvider",
    "get_llm_provider",
]


def __getattr__(name):
    if name == "ClaudeProvider":
        from app.llm.claude_provider import ClaudeProvider

        return ClaudeProvider
    if name == "OpenAIProvider":
        from app.llm.openai_provider import OpenAIProvider

        return OpenAIProvider
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
