"""Builds the Gemini chat model used by both chains.

Gemini can be overloaded ("503 high demand") or slow. To avoid hanging:
- each call has a timeout and only a couple of retries, and
- `.with_fallbacks()` tries the next model in `gemini_fallback_models` if one fails.
"""

import os
from typing import Callable

from langchain_core.runnables import Runnable
from langchain_google_genai import ChatGoogleGenerativeAI

from .config import require_env


def chat_model(model: str, temperature: float, timeout_s: int) -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(
        model=model, temperature=temperature, timeout=timeout_s, max_retries=2
    )


def with_model_fallbacks(cfg: dict, temperature: float,
                         wrap: Callable[[ChatGoogleGenerativeAI], Runnable] = lambda m: m
                         ) -> Runnable:
    """Main model plus fallbacks. `wrap` adds e.g. structured output to each model."""
    require_env("GOOGLE_API_KEY")
    timeout_s = int(cfg.get("gemini_timeout_s", 90))
    names = [cfg["gemini_model"]] + [
        m for m in cfg.get("gemini_fallback_models", []) if m != cfg["gemini_model"]
    ]
    models = [wrap(chat_model(n, temperature, timeout_s)) for n in names]
    return models[0].with_fallbacks(models[1:]) if len(models) > 1 else models[0]


def setup_tracing(debug: bool = False) -> None:
    """Prints whether LangSmith tracing is on; optionally prints every LangChain step.

    LangSmith is switched on just by these lines in .env (LangChain reads them itself):
        LANGSMITH_TRACING=true
        LANGSMITH_API_KEY=...
        LANGSMITH_PROJECT=delivery-route-organiser
    """
    if os.getenv("LANGSMITH_TRACING", "").lower() == "true" and os.getenv("LANGSMITH_API_KEY"):
        project = os.getenv("LANGSMITH_PROJECT", "default")
        print(f"LangSmith tracing ON -> project '{project}' at https://smith.langchain.com")
    else:
        print("LangSmith tracing off (add LANGSMITH_* settings to .env to turn it on)")
    if debug:
        from langchain_core.globals import set_debug
        set_debug(True)  # prints each chain/prompt/model step with inputs and outputs
