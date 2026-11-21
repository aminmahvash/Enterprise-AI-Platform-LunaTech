from __future__ import annotations

"""Model catalog.

Describes the models the platform can route to. A single OpenAI-compatible
endpoint (e.g. AvalAI) serves ALL cloud models: they differ only by model id
(string), sharing one base URL and one API key. Local models are served by
Ollama. So ``provider`` here is the *transport* used to reach a model:

  - "openai" -> OpenAI-compatible cloud transport (avalai, single key/base)
  - "local"  -> Ollama transport

The catalog is the single source of truth for model capabilities (reasoning,
vision, dashboard, pricing tier) and is read by the model router and the UI
selector.

Adding a cloud model = adding one entry with provider="openai" here.
Adding a local model = adding one entry with provider="local" here.
"""

from dataclasses import dataclass, field

# Tier affects routing priority and estimated cost (rough USD per 1M tokens).
TIER_FAST_CHEAP = "fast_cheap"
TIER_POWERFUL = "powerful"
TIER_LOCAL = "local"
TIER_VISION = "vision"


# Pricing (USD per 1M tokens) used only for *estimated* cost display.
# These are illustrative; real usage/cost always comes from the provider when
# available.
MODEL_PRICES = {
    "gpt-4o-mini": (0.15, 0.6),
    "gpt-5-nano": (0.1, 0.4),
    "gemini-1.5-flash": (0.075, 0.3),
    "gemini-2.5-flash": (0.15, 0.6),
    "gemini-2.0-flash": (0.1, 0.4),
    "gemini-1.5-pro": (1.25, 5.0),
    "claude-3-5-haiku-latest": (0.8, 4.0),
    "qwen2.5:14b": (0.0, 0.0),
}


@dataclass
class ModelSpec:
    id: str
    provider: str                 # openai | gemini | anthropic | local
    tier: str
    reasoning: bool = False
    vision: bool = False
    dashboard: bool = False       # specialized for dashboard / HTML generation
    display: str = ""
    # input_price / output_price per 1M tokens; 0 => free/local
    input_price: float = 0.0
    output_price: float = 0.0

    def __post_init__(self) -> None:
        if not self.display:
            self.display = self.id
        if (self.input_price, self.output_price) == (0.0, 0.0):
            price = MODEL_PRICES.get(self.id)
            if price:
                self.input_price, self.output_price = price

    def capability(self) -> list[str]:
        caps = []
        if self.reasoning:
            caps.append("reasoning")
        if self.vision:
            caps.append("vision")
        if self.dashboard:
            caps.append("dashboard")
        return caps


# Provider name -> available models. UI reads this to build the selector.
# All cloud models share the single OpenAI-compatible transport ("openai"):
# switching a cloud model only changes the model id in the request, never the
# base URL or the API key.
_OPENAI_COMPAT = [
    ModelSpec(id="gpt-5-nano", provider="openai", tier=TIER_FAST_CHEAP, reasoning=True, vision=False),
    ModelSpec(id="gpt-4o-mini", provider="openai", tier=TIER_FAST_CHEAP, reasoning=False, vision=False),
    ModelSpec(id="gpt-4o", provider="openai", tier=TIER_POWERFUL, reasoning=False, vision=True),
    ModelSpec(id="gemini-2.5-flash", provider="openai", tier=TIER_POWERFUL, reasoning=True, vision=True),
    ModelSpec(id="gemini-2.0-flash", provider="openai", tier=TIER_FAST_CHEAP, reasoning=False, vision=True),
    ModelSpec(id="gemini-1.5-pro", provider="openai", tier=TIER_POWERFUL, reasoning=True, vision=True),
    ModelSpec(id="gemini-1.5-flash", provider="openai", tier=TIER_FAST_CHEAP, reasoning=False, vision=True),
    ModelSpec(id="claude-3-5-haiku-latest", provider="openai", tier=TIER_FAST_CHEAP, reasoning=False, vision=False),
]

_LOCAL = [
    ModelSpec(id="qwen2.5:14b", provider="local", tier=TIER_LOCAL, reasoning=False, vision=False),
    ModelSpec(id="qwen2.5vl:7b", provider="local", tier=TIER_VISION, reasoning=False, vision=True),
    ModelSpec(id="MHKetbi/UIGEN-T1-Qwen-14:latest", provider="local", tier=TIER_POWERFUL, reasoning=False, vision=False, dashboard=True),
]

ALL_MODELS: list[ModelSpec] = _OPENAI_COMPAT + _LOCAL

_BY_ID = {model.id: model for model in ALL_MODELS}


class ModelCatalog:
    @staticmethod
    def get(model_id: str) -> ModelSpec | None:
        return _BY_ID.get(model_id)

    @staticmethod
    def require(model_id: str) -> ModelSpec:
        spec = _BY_ID.get(model_id)
        if spec is None:
            raise ValueError(f"مدل ناشناخته: {model_id}")
        return spec

    @staticmethod
    def list() -> list[dict]:
        return [
            {
                "id": m.id,
                "provider": m.provider,
                "tier": m.tier,
                "reasoning": m.reasoning,
                "vision": m.vision,
                "dashboard": m.dashboard,
                "display": m.display,
                "capabilities": m.capability(),
            }
            for m in ALL_MODELS
        ]

    @staticmethod
    def default() -> str:
        return "gpt-5-nano"

    @staticmethod
    def list_specs() -> list["ModelSpec"]:
        return ALL_MODELS
