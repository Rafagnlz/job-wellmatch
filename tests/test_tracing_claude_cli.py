"""A ``claude -p`` call must show up in Opik with its real model and tokens (no account needed to test)."""

from __future__ import annotations

import json
import subprocess

import pytest
from langchain_core.tracers.base import BaseTracer

from job_scout import claude_cli
from job_scout.claude_cli import ChatClaudeCLI
from job_scout.tracing import CLAUDE_CLI_PROVIDER, ClaudeCLIUsageExtractor, register_claude_cli_usage

_PAYLOAD = {
    "result": "ok",
    "usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 5},
    "modelUsage": {"claude-haiku-5-5": {"inputTokens": 10}},
    "duration_api_ms": 700,
}


class _Collect(BaseTracer):
    """The same Run objects Opik's tracer receives, kept in memory."""

    def __init__(self) -> None:
        super().__init__()
        self.runs = []

    def _persist_run(self, run) -> None:
        self.runs.append(run)


@pytest.fixture
def traced_run(monkeypatch):
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: "C:/fake/claude.exe")
    monkeypatch.setattr(
        claude_cli.subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(_PAYLOAD), stderr=""),
    )
    collector = _Collect()
    ChatClaudeCLI(model="haiku").invoke("hola", config={"callbacks": [collector]})
    return collector.runs[0].dict()


def test_claude_cli_run_carries_provider_model_and_tokens(traced_run):
    assert traced_run["extra"]["metadata"]["ls_provider"] == CLAUDE_CLI_PROVIDER
    assert traced_run["outputs"]["llm_output"]["model_name"] == "claude-haiku-5-5"  # the model that answered, not the alias


def test_extractor_reads_the_run_like_opik_does(traced_run):
    extractor = ClaudeCLIUsageExtractor()
    assert extractor.is_provider_run(traced_run)
    info = extractor.get_llm_usage_info(traced_run)
    assert info.provider == CLAUDE_CLI_PROVIDER
    assert info.model == "claude-haiku-5-5"
    assert info.usage == {"prompt_tokens": 100, "completion_tokens": 5, "total_tokens": 105}


def test_opik_dispatch_finds_our_extractor_once(traced_run):
    from opik.integrations.langchain.provider_usage_extractors import usage_extractor

    assert register_claude_cli_usage() and register_claude_cli_usage()  # idempotent
    assert sum(isinstance(e, ClaudeCLIUsageExtractor) for e in usage_extractor._REGISTERED_PROVIDER_USAGE_EXTRACTORS) == 1
    info = usage_extractor.try_extract_provider_usage_data(traced_run)
    assert info is not None and info.model == "claude-haiku-5-5"


def test_bad_opik_key_never_breaks_a_run(monkeypatch, capsys):
    """Observability must not take the product down: a wrong key warns once and the run goes on untraced."""
    import opik

    from job_scout import tracing

    monkeypatch.setenv("OPIK_ENABLED", "true")
    monkeypatch.setenv("OPIK_API_KEY", "llave-mal-escrita")
    monkeypatch.setattr(tracing, "_CONFIGURED", False)
    monkeypatch.setattr(tracing, "_FAILED", False)

    def boom(self, *args, **kwargs):
        raise opik.exceptions.ConfigurationError("API key is incorrect.")

    monkeypatch.setattr(opik.Opik, "auth_check", boom)
    assert tracing.get_tracer("hilo", ["t"]) is None
    assert tracing.get_tracer("hilo", ["t"]) is None  # second call: no retry, no second warning
    assert capsys.readouterr().err.count("Opik no se pudo configurar") == 1


def test_other_providers_are_left_alone():
    assert not ClaudeCLIUsageExtractor().is_provider_run({"extra": {"metadata": {"ls_provider": "openai"}}})


def test_configuring_opik_never_writes_the_users_config_file(monkeypatch, tmp_path):
    """The key and project go to this process's environment only: no ~/.opik.config is created or changed."""
    import opik

    from job_scout import tracing

    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("OPIK_ENABLED", "true")
    monkeypatch.setenv("OPIK_API_KEY", "una-llave")
    monkeypatch.setenv("OPIK_PROJECT_NAME", "wellmatch-ana")
    monkeypatch.setattr(tracing, "_CONFIGURED", False)
    monkeypatch.setattr(tracing, "_FAILED", False)
    monkeypatch.setattr(opik.Opik, "auth_check", lambda self: None)
    monkeypatch.setattr(tracing, "register_claude_cli_usage", lambda: None)

    assert tracing.configure_opik() is True
    assert not (tmp_path / ".opik.config").exists()
