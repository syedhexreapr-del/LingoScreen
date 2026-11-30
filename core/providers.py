"""Provider metadata and best-effort provider detection from endpoint hosts."""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class ProviderDefinition:
    id: str
    label: str
    base_url: str
    transport: str


PROVIDERS = {
    "openai": ProviderDefinition("openai", "OpenAI", "https://api.openai.com/v1", "openai-compatible"),
    "gemini": ProviderDefinition("gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta", "gemini-native"),
    "groq": ProviderDefinition("groq", "Groq", "https://api.groq.com/openai/v1", "openai-compatible"),
    "openrouter": ProviderDefinition("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "openai-compatible"),
    "custom": ProviderDefinition("custom", "Custom compatible endpoint", "", "openai-compatible"),
}
DEFAULT_PROVIDER = "openai"


def normalize_provider(provider: str | None) -> str:
    return provider if provider in PROVIDERS else DEFAULT_PROVIDER


def detect_provider(base_url: str) -> str:
    """Recognize common provider hosts; unknown hosts use the compatible transport."""
    try:
        host = (urlsplit(base_url.strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return "custom"
    if host == "generativelanguage.googleapis.com":
        return "gemini"
    if host == "api.groq.com" or host.endswith(".groq.com"):
        return "groq"
    if host == "openrouter.ai" or host.endswith(".openrouter.ai"):
        return "openrouter"
    if host == "api.openai.com" or host.endswith(".openai.com"):
        return "openai"
    return "custom"


def detect_provider_from_api_key(api_key: str) -> str | None:
    """Recognize provider key formats without sending credentials to probe hosts.

    API key strings are opaque for most providers, so unknown formats return None
    and must be paired with an explicitly configured custom endpoint.
    """
    key = api_key.strip()
    if key.startswith("sk-or-"):
        return "openrouter"
    if key.startswith("gsk_"):
        return "groq"
    if key.startswith("AIza"):
        return "gemini"
    if key.startswith("sk-"):
        return "openai"
    return None


def default_endpoint(provider: str) -> str:
    return PROVIDERS[normalize_provider(provider)].base_url
