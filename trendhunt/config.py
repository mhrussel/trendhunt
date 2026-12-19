"""Settings, read from environment variables (see .env.example)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


# Approximate exchange rates to USD, used only when TRENDHUNT_FX_RATES is not set.
# They are rough defaults so the price comparison works out of the box. Set your own
# rates in TRENDHUNT_FX_RATES before relying on landed-cost numbers.
DEFAULT_FX_TO_USD = {
    "USD": 1.0,
    "BDT": 0.0082,
    "CNY": 0.14,
    "INR": 0.012,
    "EUR": 1.08,
    "GBP": 1.27,
    "CAD": 0.73,
    "AUD": 0.66,
    "PKR": 0.0036,
}


@dataclass
class Settings:
    # Browser backend: "obscura" (CDP server), "chromium" (Playwright's bundled browser) or "http" (no JavaScript).
    browser: str = field(default_factory=lambda: _env("TRENDHUNT_BROWSER", "obscura"))
    obscura_cdp_url: str = field(default_factory=lambda: _env("OBSCURA_CDP_URL", "ws://127.0.0.1:9222"))
    obscura_cdp_token: str = field(default_factory=lambda: _env("OBSCURA_CDP_TOKEN"))

    # Politeness defaults. Keep robots.txt on unless you have the site's permission.
    respect_robots: bool = field(default_factory=lambda: _env("TRENDHUNT_RESPECT_ROBOTS", "true").lower() != "false")
    min_delay_seconds: float = field(default_factory=lambda: _env_float("TRENDHUNT_MIN_DELAY", 3.0))
    timeout_seconds: float = field(default_factory=lambda: _env_float("TRENDHUNT_TIMEOUT", 30.0))
    user_agent: str = field(
        default_factory=lambda: _env(
            "TRENDHUNT_USER_AGENT",
            "TrendHuntBot/0.1 (open-source product research tool; respects robots.txt)",
        )
    )
    robots_agent: str = field(default_factory=lambda: _env("TRENDHUNT_ROBOTS_AGENT", "TrendHuntBot"))

    # AI provider: "claude" (Anthropic API) or "ollama" (a local or self-hosted Ollama server).
    llm_provider: str = field(default_factory=lambda: _env("TRENDHUNT_LLM", "claude"))
    claude_model: str = field(default_factory=lambda: _env("TRENDHUNT_CLAUDE_MODEL", "claude-opus-5-5"))
    claude_effort: str = field(default_factory=lambda: _env("TRENDHUNT_CLAUDE_EFFORT", "medium"))
    claude_web_search: bool = field(default_factory=lambda: _env("TRENDHUNT_CLAUDE_WEB_SEARCH", "true").lower() != "false")
    ollama_url: str = field(default_factory=lambda: _env("OLLAMA_URL", "http://127.0.0.1:11434"))
    ollama_model: str = field(default_factory=lambda: _env("TRENDHUNT_OLLAMA_MODEL", "qwen3:8b"))
    max_agent_steps: int = field(default_factory=lambda: int(_env_float("TRENDHUNT_MAX_STEPS", 12)))

    # Web app
    api_token: str = field(default_factory=lambda: _env("TRENDHUNT_API_TOKEN"))
    home_currency: str = field(default_factory=lambda: _env("TRENDHUNT_HOME_CURRENCY", "BDT").upper())
    sources_file: str = field(default_factory=lambda: _env("TRENDHUNT_SOURCES_FILE"))

    fx_to_usd: dict = field(default_factory=lambda: _load_fx())


def _load_fx() -> dict:
    raw = _env("TRENDHUNT_FX_RATES")
    rates = dict(DEFAULT_FX_TO_USD)
    if raw:
        try:
            rates.update({k.upper(): float(v) for k, v in json.loads(raw).items()})
        except (ValueError, AttributeError):
            pass
    return rates


def get_settings() -> Settings:
    return Settings()
