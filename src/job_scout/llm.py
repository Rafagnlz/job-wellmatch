"""Chat-model factory and the per-run LLM call budget.

The call budget is a simple circuit breaker: every node reads the running
``llm_calls`` counter from state, checks it against ``MAX_LLM_CALLS_PER_RUN``
before calling the model, and returns the incremented total. The graph runs
sequentially, so returning the cumulative total (not a delta) keeps the counter
correct.
"""

from __future__ import annotations

import os
from functools import lru_cache

from langchain.chat_models import init_chat_model
from langchain_core.language_models.chat_models import BaseChatModel

from job_scout.config import get_settings


class LLMBudgetExceededError(RuntimeError):
    """Raised when a run would exceed ``MAX_LLM_CALLS_PER_RUN``."""


def _export_openai_key() -> None:
    """Copy the OpenAI key from settings into the environment for LangChain.

    ``pydantic-settings`` reads ``.env`` into the ``Settings`` object but does not
    export to ``os.environ``, which is where the OpenAI client looks for its key.
    """
    if os.environ.get("OPENAI_API_KEY"):
        return
    key = get_settings().openai_api_key.get_secret_value()
    if key:
        os.environ["OPENAI_API_KEY"] = key


def get_chat_model(model: str, temperature: float = 0.0) -> BaseChatModel:
    """Return a cached chat model for a LangChain provider string (e.g. ``openai:gpt-4o-mini``).

    With ``LLM_PROVIDER=claude_cli`` every node is routed to the person's Claude
    Code login instead. The routing happens before the cache, so switching the
    setting never hands back a model built for the other provider.
    """
    settings = get_settings()
    if settings.llm_provider == "claude_cli" and not model.startswith("claude-cli:"):
        model = f"claude-cli:{settings.claude_cli_model}"
    return _build_chat_model(model, temperature)


@lru_cache(maxsize=8)
def _build_chat_model(model: str, temperature: float) -> BaseChatModel:
    if model.startswith("claude-cli:"):
        # The person's own Claude Code login (no API key). Temperature is not
        # settable through Claude Code, so it is ignored here.
        from job_scout.claude_cli import ChatClaudeCLI

        return ChatClaudeCLI(model=model.split(":", 1)[1] or "haiku")
    if model.startswith("openai:"):
        _export_openai_key()
    return init_chat_model(model, temperature=temperature)


def ensure_budget(current_calls: int, planned: int, max_calls: int) -> None:
    """Raise ``LLMBudgetExceededError`` if ``planned`` more calls would exceed ``max_calls``."""
    if current_calls + planned > max_calls:
        raise LLMBudgetExceededError(
            f"Run would make {current_calls + planned} LLM calls, exceeding MAX_LLM_CALLS_PER_RUN={max_calls}."
        )
