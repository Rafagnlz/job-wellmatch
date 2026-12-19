"""A LangChain chat model that talks to the user's own signed-in Claude Code.

Why this exists: the agent needs an LLM, and an API key is a billing account the
user would have to create and fund. Claude Code (``claude -p``) can instead use
the person's own Claude login (Pro / Max / Team), so the install needs no key.
The graph code is unchanged because this class looks like any other chat model:
``get_chat_model("claude-cli:haiku")`` returns it.

Per call we start ``claude -p`` as a child process with everything not needed
switched off (no tools, no skills, no MCP servers, no saved session, no user
CLAUDE.md or memory), send the prompt on stdin and read one JSON object back.
Structured output uses Claude Code's own ``--json-schema`` flag, so the answer
is validated against the Pydantic schema by the CLI before we parse it again.

Failure policy (the install must never fail silently): every way this can go
wrong raises ``ClaudeCLIError`` with a message, in Spanish, that says what to do.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess  # noqa: S404 - the whole point of this module
import tempfile
import uuid
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel

DEFAULT_SYSTEM = "You are a precise assistant. Follow the instructions exactly and answer in the requested format."
# One call is a fresh process plus a model call: ~8 s for a small prompt. A CV
# plus cover letter on a bigger model takes longer, so the ceiling is generous.
DEFAULT_TIMEOUT_S = 240


class ClaudeCLIError(RuntimeError):
    """The Claude Code call failed. The message is written for the end user."""


def find_claude() -> str:
    """Absolute path of the ``claude`` executable, or a clear error."""
    path = shutil.which("claude")
    if not path:
        raise ClaudeCLIError(
            "No encuentro Claude Code en este computador. Instálalo desde https://claude.com/product/claude-code "
            "e inicia sesión con tu cuenta (escribe «claude» en una ventana de comandos y sigue los pasos)."
        )
    return path


def _explain_failure(text: str) -> str:
    """Turn Claude Code's English error text into an instruction the user can follow."""
    low = text.lower()
    if "not logged in" in low or "/login" in low or "invalid api key" in low or "authentication" in low:
        return (
            "Claude Code no tiene tu sesión iniciada. Abre una ventana de comandos, escribe «claude» "
            "y entra con tu cuenta; luego vuelve a ejecutar."
        )
    if "usage limit" in low or "rate limit" in low or "limit reached" in low or "quota" in low:
        return (
            "Tu cuenta de Claude llegó a su límite de uso por ahora. Espera a que se reinicie "
            "(Claude te dice la hora) y vuelve a ejecutar; no se perdió nada."
        )
    if "overloaded" in low or "529" in low or "503" in low:
        return "Claude está saturado en este momento. Vuelve a intentar en unos minutos."
    return f"Claude Code devolvió un error: {text.strip()[:300]}"


def _split_messages(messages: list[BaseMessage]) -> tuple[str, str]:
    """System text (CLI ``--system-prompt``) and the rest flattened into one prompt."""
    system_parts: list[str] = []
    turns: list[str] = []
    for message in messages:
        content = message.content if isinstance(message.content, str) else json.dumps(message.content, ensure_ascii=False)
        if isinstance(message, SystemMessage):
            system_parts.append(content)
        else:
            turns.append(content)
    prompt = turns[0] if len(turns) == 1 else "\n\n".join(turns)
    return "\n\n".join(system_parts) or DEFAULT_SYSTEM, prompt


def _child_env() -> dict[str, str]:
    """Environment for the child: never an API key (we want the person's login), no auto-memory."""
    env = {k: v for k, v in os.environ.items() if k not in {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"}}
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    return env


def run_claude(
    prompt: str,
    *,
    system: str = DEFAULT_SYSTEM,
    model: str = "haiku",
    json_schema: dict | None = None,
    timeout_s: int = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """Run one ``claude -p`` call and return Claude Code's parsed JSON result."""
    cmd = [
        find_claude(),
        "-p",
        "--output-format", "json",
        "--tools", "",
        "--system-prompt", system,
        "--disable-slash-commands",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--setting-sources", "project",
        "--model", model,
    ]  # fmt: skip
    if json_schema is not None:
        cmd += ["--json-schema", json.dumps(json_schema, ensure_ascii=False)]

    try:
        # Empty working dir: no project CLAUDE.md or files can leak into the prompt.
        with tempfile.TemporaryDirectory(prefix="job-scout-") as workdir:
            proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
                cmd,
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=timeout_s,
                cwd=workdir,
                env=_child_env(),
                check=False,
            )
    except subprocess.TimeoutExpired as exc:
        raise ClaudeCLIError(
            f"Claude tardó más de {timeout_s} s en responder. Revisa tu internet y vuelve a ejecutar."
        ) from exc

    stdout = (proc.stdout or "").strip()
    try:
        data = json.loads(stdout)
    except ValueError:
        detail = (proc.stderr or stdout or "sin detalle").strip()
        raise ClaudeCLIError(_explain_failure(detail)) from None
    if proc.returncode != 0 or data.get("is_error"):
        raise ClaudeCLIError(_explain_failure(str(data.get("result") or proc.stderr or "error desconocido")))
    return data


def served_model(data: dict[str, Any], fallback: str) -> str:
    """The model that actually answered (e.g. ``claude-haiku-5-5``), from Claude Code's JSON."""
    models = list((data.get("modelUsage") or {}).keys())
    return models[0] if models else fallback


def _usage(data: dict[str, Any]) -> dict[str, int]:
    usage = data.get("usage") or {}
    prompt_tokens = (
        int(usage.get("input_tokens", 0))
        + int(usage.get("cache_creation_input_tokens", 0))
        + int(usage.get("cache_read_input_tokens", 0))
    )
    completion = int(usage.get("output_tokens", 0))
    return {"input_tokens": prompt_tokens, "output_tokens": completion, "total_tokens": prompt_tokens + completion}


class ChatClaudeCLI(BaseChatModel):
    """Chat model backed by ``claude -p`` (the person's own Claude Code login)."""

    model: str = "haiku"
    timeout_s: int = DEFAULT_TIMEOUT_S

    @property
    def _llm_type(self) -> str:
        return "claude-cli"

    @property
    def _identifying_params(self) -> dict[str, Any]:
        return {"model": self.model}

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        system, prompt = _split_messages(messages)
        schema = kwargs.get("json_schema")
        data = run_claude(prompt, system=system, model=self.model, json_schema=schema, timeout_s=self.timeout_s)

        structured = data.get("structured_output")
        if schema is not None and structured is None:
            # The CLI sometimes returns the JSON only as text; accept it if it parses.
            try:
                structured = json.loads(str(data.get("result", "")))
            except ValueError:
                raise ClaudeCLIError(
                    "Claude no devolvió la respuesta en el formato esperado. Vuelve a ejecutar; si se repite, avísale a Rafa."
                ) from None

        text = str(data.get("result") or "")
        usage = _usage(data)
        model_name = served_model(data, self.model)
        # What a trace needs to show (Opik reads it from here): the real model,
        # tokens, and that the bill is the person's subscription, not an API key.
        response_metadata = {
            "model_name": model_name,
            "provider": "claude-cli",
            "billing": "subscription",
            "duration_api_ms": data.get("duration_api_ms"),
        }
        tool_name = kwargs.get("tool_name")
        if tool_name:
            message = AIMessage(
                content="",
                tool_calls=[
                    {"name": tool_name, "args": structured or {}, "id": f"call_{uuid.uuid4().hex[:12]}", "type": "tool_call"}
                ],
                usage_metadata=usage,
                response_metadata=response_metadata,
            )
        else:
            message = AIMessage(
                content=text,
                additional_kwargs={"structured_output": structured} if structured is not None else {},
                usage_metadata=usage,
                response_metadata=response_metadata,
            )
        llm_output = {
            "model_name": model_name,
            "token_usage": {
                "prompt_tokens": usage["input_tokens"],
                "completion_tokens": usage["output_tokens"],
                "total_tokens": usage["total_tokens"],
            },
        }
        return ChatResult(generations=[ChatGeneration(message=message)], llm_output=llm_output)

    def _get_ls_params(self, stop: list[str] | None = None, **kwargs: Any):  # type: ignore[override]
        """Tracing metadata: tools like Opik and LangSmith read the provider and model from here."""
        params = super()._get_ls_params(stop=stop, **kwargs)
        params["ls_provider"] = "claude-cli"
        params["ls_model_name"] = self.model
        return params

    def bind_tools(self, tools: list[Any], **kwargs: Any) -> Runnable:  # type: ignore[override]
        """Single-tool binding: Claude fills the tool's arguments as schema-checked JSON."""
        spec = convert_to_openai_tool(tools[0])["function"]
        return self.bind(json_schema=spec["parameters"], tool_name=spec["name"])

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Runnable:  # type: ignore[override]
        """Return a runnable that yields a validated ``schema`` instance (Pydantic) or a dict."""
        if isinstance(schema, type) and issubclass(schema, BaseModel):
            json_schema = schema.model_json_schema()

            def parse(message: AIMessage) -> BaseModel:
                return schema.model_validate(message.additional_kwargs["structured_output"])

        else:
            json_schema = dict(schema)

            def parse(message: AIMessage) -> dict:
                return message.additional_kwargs["structured_output"]

        return self.bind(json_schema=json_schema) | RunnableLambda(parse)
