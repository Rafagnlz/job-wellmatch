"""Language rules: decided by code, so the language of a CV or a posting cannot change the outcome."""

from __future__ import annotations

import job_scout.graph.nodes.rank_jobs as rank_mod
import job_scout.graph.nodes.tailor as tailor_mod
from job_scout.graph.nodes.rank_jobs import rank_jobs
from job_scout.graph.nodes.tailor import tailor
from job_scout.graph.schemas import CVContent, JobScore, JobScores, RankedJob, TailoringPack
from job_scout.language import detect_language, document_language, dominant_language, language_name
from tests.conftest import make_job, structured_llm
from tests.test_corpus import SAMPLE_CV

ES = "Buscamos ingeniero de producción con experiencia en campos de crudo pesado y manejo de los equipos de la planta."
EN = "We are looking for a production engineer with experience in heavy oil fields and the management of the plant equipment."


def test_detects_spanish_and_english():
    assert detect_language(ES) == "es"
    assert detect_language(EN) == "en"
    assert detect_language("React TypeScript CSS") == "?"  # too little text to tell


def test_a_spanish_posting_full_of_english_tool_names_is_still_spanish():
    text = "Buscamos un desarrollador con experiencia en React, TypeScript, Kubernetes y AWS para el equipo de la empresa."
    assert dominant_language(text) == "es"


def test_documents_follow_the_posting_then_the_cv():
    assert document_language(EN, ES) == "en"  # English posting, Spanish CV -> English documents
    assert document_language(ES, EN) == "es"  # Spanish posting, English CV -> Spanish documents
    assert document_language("React Node", ES) == "es"  # posting too short to tell: the CV decides
    assert document_language("", "") == "en"  # nothing to go on


def test_language_name_for_prompts():
    assert language_name("es") == "Spanish" and language_name("en") == "English"
    assert language_name("pt") == "English"  # unknown codes fall back safely


def _tailor_prompt(monkeypatch, sample_profile, job_text: str, ui: str | None = None) -> str:
    if ui:
        monkeypatch.setenv("UI_LANGUAGE", ui)
        from job_scout.config import get_settings

        get_settings.cache_clear()
    pack = TailoringPack(cv=CVContent(headline="h", summary="s"), cover_letter="x", honesty_note="y")
    llm = structured_llm(pack)
    monkeypatch.setattr(tailor_mod, "get_chat_model", lambda *a, **k: llm)
    job = make_job("j1", "Data Engineer", "Initech")
    job.description = job_text
    state = {
        "cv_text": SAMPLE_CV,  # an English CV
        "profile": sample_profile,
        "ranked_jobs": [RankedJob(job=job, fit_score=80, fit_explanation="ok")],
        "selected_job_id": "j1",
        "llm_calls": 0,
        "errors": [],
    }
    tailor(state)
    return llm.with_structured_output().invoke.call_args[0][0]


def test_tailor_prompt_asks_for_the_posting_language_whatever_the_cv_language(monkeypatch, sample_profile):
    prompt = _tailor_prompt(monkeypatch, sample_profile, ES)  # Spanish posting, English CV
    assert "in Spanish, whatever language the corpus is written in" in prompt
    assert "honesty_note in Spanish" in prompt  # the interface language is Spanish by default
    assert "exactly as they appear in the corpus" in prompt  # names are copied, never translated


def test_tailor_prompt_for_an_english_posting(monkeypatch, sample_profile):
    prompt = _tailor_prompt(monkeypatch, sample_profile, EN)
    assert "in English, whatever language the corpus is written in" in prompt
    assert "honesty_note in Spanish" in prompt


def test_candidate_facing_language_is_a_setting(monkeypatch, sample_profile):
    prompt = _tailor_prompt(monkeypatch, sample_profile, EN, ui="en")
    assert "honesty_note in English" in prompt


def test_rank_prompt_fixes_the_answer_language(monkeypatch, sample_profile):
    seen = []

    class _LLM:
        def with_structured_output(self, _):
            return self

        def invoke(self, prompt):
            seen.append(prompt)
            return JobScores(scores=[JobScore(job_id="j1", fit_score=50, fit_explanation="e", matched_skills=[], gaps=[])])

    monkeypatch.setattr(rank_mod, "get_chat_model", lambda *a, **k: _LLM())
    rank_jobs({"profile": sample_profile, "jobs": [make_job("j1", "Data Engineer", "Initech")], "llm_calls": 0})
    assert seen[0].count("in Spanish") >= 2  # stated at the top and checked at the end
