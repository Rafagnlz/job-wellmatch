"""An Opik judge model that runs on the person's Claude subscription (``claude -p``).

Opik's LLM-judge metrics (GEval, Hallucination, AnswerRelevance) call a model
to grade an output. By default they go through LiteLLM with an API key (the
original project used ``gpt-4o-mini``). ``ClaudeCLIJudge`` implements Opik's
documented extension point, ``OpikBaseModel``, so the same metrics grade with
``claude -p`` instead: no key, no separate bill, same CLI hardening as the agent
(no tools, no MCP, no memory, empty working directory).

The judge answers with JSON validated against the metric's own Pydantic
``response_format`` through Claude Code's ``--json-schema`` flag.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pydantic
from opik.evaluation.models import OpikBaseModel

from job_scout.claude_cli import DEFAULT_SYSTEM, run_claude, served_model


def _split(messages: list[dict[str, Any]]) -> tuple[str, str]:
    """System text and the rest of the conversation flattened into one prompt."""
    system = "\n\n".join(str(m.get("content", "")) for m in messages if m.get("role") == "system")
    prompt = "\n\n".join(str(m.get("content", "")) for m in messages if m.get("role") != "system")
    return system or DEFAULT_SYSTEM, prompt


class ClaudeCLIJudge(OpikBaseModel):
    """``OpikBaseModel`` backed by ``claude -p``. ``model`` is a Claude Code alias (haiku, sonnet, opus)."""

    def __init__(self, model: str = "haiku"):
        super().__init__(model_name=f"claude-cli:{model}")
        self.model = model
        self.calls: list[dict[str, Any]] = []  # model + tokens of every judge call, for the eval report

    def _ask(self, messages: list[dict[str, Any]], response_format: type[pydantic.BaseModel] | None) -> str:
        system, prompt = _split(messages)
        schema = response_format.model_json_schema() if response_format is not None else None
        data = run_claude(prompt, system=system, model=self.model, json_schema=schema)
        usage = data.get("usage") or {}
        self.calls.append(
            {
                "model": served_model(data, self.model),
                "input_tokens": int(usage.get("input_tokens", 0))
                + int(usage.get("cache_creation_input_tokens", 0))
                + int(usage.get("cache_read_input_tokens", 0)),
                "output_tokens": int(usage.get("output_tokens", 0)),
            }
        )
        structured = data.get("structured_output")
        if schema is not None and structured is not None:
            return json.dumps(structured, ensure_ascii=False)
        return str(data.get("result") or "")

    def generate_string(self, input: str, response_format: type[pydantic.BaseModel] | None = None, **kwargs: Any) -> str:  # noqa: A002 - Opik's signature
        return self._ask([{"role": "user", "content": input}], response_format)

    def generate_provider_response(self, messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        return {"choices": [{"message": {"role": "assistant", "content": self._ask(messages, kwargs.get("response_format"))}}]}

    def generate_chat_completion(
        self, messages: list[dict[str, Any]], response_format: type[pydantic.BaseModel] | None = None, **kwargs: Any
    ) -> dict[str, str]:
        return {"role": "assistant", "content": self._ask(messages, response_format)}

    async def agenerate_string(self, input: str, response_format=None, **kwargs: Any) -> str:  # noqa: A002
        return await asyncio.to_thread(self.generate_string, input, response_format, **kwargs)

    async def agenerate_provider_response(self, messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        return await asyncio.to_thread(self.generate_provider_response, messages, **kwargs)

    async def agenerate_chat_completion(self, messages, response_format=None, **kwargs: Any) -> dict[str, str]:
        return await asyncio.to_thread(self.generate_chat_completion, messages, response_format, **kwargs)
