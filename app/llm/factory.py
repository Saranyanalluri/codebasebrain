from app.llm.base import LLMProvider

PROVIDERS = ("local", "mock", "claude", "openai")


def get_llm_provider(provider: str) -> LLMProvider:
    provider = provider.lower().strip()

    if provider == "claude":
        from app.llm.claude_provider import ClaudeProvider

        return ClaudeProvider()

    if provider == "openai":
        from app.llm.openai_provider import OpenAIProvider

        return OpenAIProvider()

    if provider == "mock":
        from app.llm.mock_provider import MockProvider

        return MockProvider()

    if provider == "local":
        from app.llm.local_provider import LocalProvider

        return LocalProvider()

    raise ValueError(
        f"Unsupported LLM provider: {provider}. "
        "Choose 'claude', 'openai', 'local', or 'mock'."
    )
