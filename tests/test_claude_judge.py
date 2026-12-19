"""Opik's LLM judges running on ``claude -p`` (ClaudeCLIJudge) and the local petroleum eval's inputs."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from opik.evaluation.metrics import Hallucination

from job_scout.evals import claude_judge
from job_scout.evals.claude_judge import ClaudeCLIJudge
from job_scout.evals.metrics import FitExplanationQuality

ROOT = Path(__file__).resolve().parent.parent


def _fake_claude(answers: list[dict], seen: list[dict]):
    def run(prompt, **kwargs):
        seen.append({"prompt": prompt, **kwargs})
        return {**answers.pop(0), "usage": {"input_tokens": 3, "output_tokens": 2}, "modelUsage": {"claude-haiku-5-5": {}}}

    return run


def test_hallucination_judge_runs_on_claude_cli(monkeypatch):
    seen: list[dict] = []
    answers = [{"result": "", "structured_output": {"score": 1.0, "reason": ["the PhD is not in the context"]}}]
    monkeypatch.setattr(claude_judge, "run_claude", _fake_claude(answers, seen))
    judge = ClaudeCLIJudge("haiku")

    result = Hallucination(model=judge, track=False).score(
        input="Job ad", output="I hold a PhD from Stanford.", context=["CV without any PhD"]
    )

    assert result.value == 1.0
    assert seen[0]["model"] == "haiku"
    assert set(seen[0]["json_schema"]["properties"]) == {"score", "reason"}  # the metric's own response format
    assert judge.calls == [{"model": "claude-haiku-5-5", "input_tokens": 3, "output_tokens": 2}]


def test_geval_rubric_runs_on_claude_cli(monkeypatch):
    seen: list[dict] = []
    answers = [
        {"result": "1. Check evidence. 2. Check gaps."},  # chain of thought (plain text)
        {"result": "", "structured_output": {"score": 8, "reason": "cites skills, names the gap"}},
    ]
    monkeypatch.setattr(claude_judge, "run_claude", _fake_claude(answers, seen))

    result = FitExplanationQuality(model=ClaudeCLIJudge("haiku"), track=False).score(input="ctx", output="explanation")

    assert result.value == pytest.approx(0.8)  # GEval rescales 0-10 to 0-1
    assert seen[0]["json_schema"] is None and seen[1]["json_schema"] is not None


def test_fabrication_metric_agrees_with_the_live_validator_on_job_facts():
    """The offline metric must ground job facts in the posting exactly like the live node does."""
    from job_scout.evals.metrics import FabricationRate
    from job_scout.graph.schemas import CVContent, TailoringPack

    cv = "Perfil\nIngeniera basada en Bogotá.\nExperiencia\n- Coordiné 6 técnicos en turnos 14x7."
    letter = "Estimado equipo,\nSu oferta pide turnos 14x7 en Yopal, que encajan con mi disponibilidad.\nAtentamente, Laura"
    pack = TailoringPack(cv=CVContent(headline="h", summary="s"), cover_letter=letter).model_dump()
    metric = FabricationRate(track=False)
    assert metric.score(pack=pack, cv_text=cv).value > 0  # "Yopal" is not in the CV...
    assert metric.score(pack=pack, cv_text=cv, job_description="Turnos 14x7 en Yopal, Casanare.").value == 0  # ...it is in the ad


def _local_eval():
    spec = importlib.util.spec_from_file_location("run_local_eval", ROOT / "scripts" / "run_local_eval.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_petro_label_is_verified_and_matches_the_profile_schema():
    from job_scout.graph.schemas import Profile

    label = _local_eval().load_label()
    assert Profile(**label).name == "Laura Ospina Restrepo"  # fictional CV, no real person's data


def test_eval_postings_have_sane_bands_and_one_tailoring_target():
    module = _local_eval()
    postings = module.load_postings()
    assert sum(1 for p in postings if p.get("tailor")) == 1
    for p in postings:
        low, high = p["expected_band"]
        assert 0 <= low <= high <= 100
    assert module.in_band(70, [70, 100]) and not module.in_band(69, [70, 100])
