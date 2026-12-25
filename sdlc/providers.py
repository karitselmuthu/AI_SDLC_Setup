"""Model transport configuration for the existing Claude CLI agent runner."""
import os


def name():
    provider = os.environ.get("SDLC_MODEL_PROVIDER", "claude").lower()
    if provider not in ("claude", "ollama"):
        raise ValueError(f"Unsupported SDLC_MODEL_PROVIDER: {provider}")
    return provider


def cli_env():
    """Return an isolated environment for a model call; never alter the app process."""
    env = os.environ.copy()
    if name() == "ollama":
        env["ANTHROPIC_BASE_URL"] = os.environ.get("SDLC_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
        env["ANTHROPIC_API_KEY"] = "ollama"
        env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    return env


def model(requested):
    if name() == "ollama" and not requested:
        raise ValueError("Set SDLC_MODEL or SDLC_MODEL_<AGENT> to an installed Ollama model")
    return requested
