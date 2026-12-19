"""The Claude Code (``claude -p``) chat model: parsing, error messages and what it hides from the child."""

from __future__ import annotations

import json
import subprocess

import pytest

from job_scout import claude_cli
from job_scout.claude_cli import ChatClaudeCLI, ClaudeCLIError
from job_scout.graph.schemas import Profile
from job_scout.llm import get_chat_model
from job_scout.tools.jobs_api import location_to_country, search_jobs


def _fake_run(payload: dict | str, returncode: int = 0, seen: dict | None = None):
    def run(cmd, **kwargs):
        if seen is not None:
            seen.update(cmd=cmd, **kwargs)
        out = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.CompletedProcess(cmd, returncode, stdout=out, stderr="")

    return run


@pytest.fixture(autouse=True)
def _claude_on_path(monkeypatch):
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: "C:/fake/claude.exe")


def test_factory_returns_cli_model():
    assert isinstance(get_chat_model("claude-cli:haiku"), ChatClaudeCLI)
    assert get_chat_model("claude-cli:sonnet").model == "sonnet"


def test_plain_text_and_usage(monkeypatch):
    payload = {"result": "listo", "usage": {"input_tokens": 2, "cache_creation_input_tokens": 10, "output_tokens": 3}}
    monkeypatch.setattr(claude_cli.subprocess, "run", _fake_run(payload))
    message = ChatClaudeCLI(model="haiku").invoke("di listo")
    assert message.content == "listo"
    assert message.usage_metadata["total_tokens"] == 15


def test_structured_output_validates_into_pydantic(monkeypatch):
    payload = {"result": "{}", "structured_output": {"name": "Laura", "primary_roles": ["ingeniera de petróleos"]}, "usage": {}}
    monkeypatch.setattr(claude_cli.subprocess, "run", _fake_run(payload))
    profile = ChatClaudeCLI().with_structured_output(Profile).invoke("cv")
    assert isinstance(profile, Profile) and profile.name == "Laura"
    assert profile.remote_ok is True  # a CV that never says "remote" must not mean "no remote"


def test_tool_binding_returns_a_tool_call(monkeypatch):
    payload = {"result": "", "structured_output": {"query": "ingeniero de petróleos", "country": "co"}, "usage": {}}
    monkeypatch.setattr(claude_cli.subprocess, "run", _fake_run(payload))
    message = ChatClaudeCLI().bind_tools([search_jobs]).invoke("busca")
    assert message.tool_calls[0]["name"] == "search_jobs"
    assert message.tool_calls[0]["args"]["country"] == "co"


def test_child_gets_no_api_key_no_tools_and_prompt_on_stdin(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-leak")
    seen: dict = {}
    monkeypatch.setattr(claude_cli.subprocess, "run", _fake_run({"result": "ok", "usage": {}}, seen=seen))
    ChatClaudeCLI(model="haiku").invoke("el prompt")
    assert "ANTHROPIC_API_KEY" not in seen["env"]  # we want the person's login, not a billing key
    assert seen["input"] == "el prompt"
    cmd = seen["cmd"]
    assert cmd[cmd.index("--tools") + 1] == ""  # no tools: the model only writes text
    assert "--no-session-persistence" in cmd


@pytest.mark.parametrize(
    ("error_text", "expected"),
    [
        ("Not logged in · Please run /login", "sesión iniciada"),
        ("Claude usage limit reached", "límite de uso"),
        ("API Error: 529 overloaded", "saturado"),
    ],
)
def test_errors_explain_what_to_do(monkeypatch, error_text, expected):
    monkeypatch.setattr(claude_cli.subprocess, "run", _fake_run({"is_error": True, "result": error_text}, returncode=1))
    with pytest.raises(ClaudeCLIError, match=expected):
        ChatClaudeCLI().invoke("x")


def test_claude_not_installed_is_explained(monkeypatch):
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: None)
    with pytest.raises(ClaudeCLIError, match="Instálalo"):
        ChatClaudeCLI().invoke("x")


def test_timeout_is_explained(monkeypatch):
    def boom(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr(claude_cli.subprocess, "run", boom)
    with pytest.raises(ClaudeCLIError, match="tardó"):
        ChatClaudeCLI(timeout_s=1).invoke("x")


@pytest.mark.parametrize(
    ("location", "code"),
    [("Bogotá, Colombia", "co"), ("Medellín", "co"), ("Mexico City, Mexico", "mx"), ("New Mexico, USA", "us"), ("Berlin", "de")],
)
def test_latin_american_locations_map_to_their_country(location, code):
    assert location_to_country(location) == code


def test_llm_provider_claude_cli_routes_every_node_to_the_cli(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "claude_cli")
    monkeypatch.setenv("CLAUDE_CLI_MODEL", "sonnet")
    model = get_chat_model("anthropic:claude-sonnet-5-5")
    assert isinstance(model, ChatClaudeCLI) and model.model == "sonnet"


def test_llm_provider_anthropic_api_keeps_the_api_path(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic_api")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    model = get_chat_model("anthropic:claude-haiku-5-5")
    assert not isinstance(model, ChatClaudeCLI)  # path C untouched


def test_default_provider_is_the_claude_login(monkeypatch):
    from job_scout.config import Settings

    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    assert Settings(_env_file=None).llm_provider == "claude_cli"  # camino B: no API key needed
