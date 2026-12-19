"""Second reading of flagged claims: meaning across languages, never at the expense of figures."""

from __future__ import annotations

import pytest

import job_scout.graph.nodes.validate_tailoring as vt
from job_scout.adjudication import adjudicate
from job_scout.graph.schemas import (
    AdjudicationResult,
    AdjudicationVerdict,
    CVContent,
    FabricationReport,
    FlaggedClaim,
    TailoringPack,
)
from tests.test_corpus import SAMPLE_CV  # an English CV: "Migrated the warehouse from Redshift to BigQuery." ...


class _Model:
    def __init__(self, *verdicts: AdjudicationVerdict, boom: bool = False):
        self.result = AdjudicationResult(verdicts=list(verdicts))
        self.boom = boom
        self.prompts: list[str] = []

    def invoke(self, prompt: str):
        self.prompts.append(prompt)
        if self.boom:
            raise RuntimeError("model down")
        return self.result


def _report(*texts: str) -> FabricationReport:
    flagged = [FlaggedClaim(where=f"skill:{i}", text=t, reason="not in corpus") for i, t in enumerate(texts)]
    return FabricationReport(flags=len(flagged), claims_checked=10, flagged=flagged)


TRANSLATED = "Migró el almacén de datos de Redshift a BigQuery."
REAL_PASSAGE = "Migrated the warehouse from Redshift to BigQuery"  # copied from SAMPLE_CV


def test_a_translated_claim_is_cleared_when_the_evidence_is_really_in_the_cv():
    model = _Model(AdjudicationVerdict(id=1, supported=True, evidence=REAL_PASSAGE))
    report, called = adjudicate(_report(TRANSLATED), SAMPLE_CV, model)
    assert called and report.flags == 0 and report.flagged == []
    assert report.cleared[0].text == TRANSLATED and report.cleared[0].evidence == REAL_PASSAGE


def test_evidence_that_is_not_in_the_cv_clears_nothing():
    model = _Model(AdjudicationVerdict(id=1, supported=True, evidence="I led a team of engineers at the bank"))
    report, _ = adjudicate(_report("Lideré un equipo de ingenieros"), SAMPLE_CV, model)
    assert report.flags == 1 and report.cleared == []


def test_a_model_that_says_unsupported_leaves_the_flag():
    model = _Model(AdjudicationVerdict(id=1, supported=False))
    report, _ = adjudicate(_report("Administré clústeres de Kubernetes"), SAMPLE_CV, model)
    assert report.flags == 1


def test_a_figure_missing_from_the_cv_is_never_sent_to_the_model():
    model = _Model(boom=True)  # would fail the test if it were called
    report, called = adjudicate(_report("Manejé 30 TB de datos"), SAMPLE_CV, model)
    assert not called and report.flags == 1 and model.prompts == []


def test_evidence_must_carry_the_claims_figures():
    # "2M" is in the CV, so the claim is eligible; but the quoted passage has no 2 in it.
    model = _Model(AdjudicationVerdict(id=1, supported=True, evidence="Data engineer with 4 years of experience building pipelines"))
    report, called = adjudicate(_report("Procesé 2M de eventos al día"), SAMPLE_CV, model)
    assert called and report.flags == 1 and report.cleared == []


def test_only_flagged_claims_are_sent_and_a_clean_report_costs_nothing():
    model = _Model(boom=True)
    clean = FabricationReport(flags=0, claims_checked=8)
    report, called = adjudicate(clean, SAMPLE_CV, model)
    assert not called and report is clean and model.prompts == []


def test_a_model_failure_keeps_the_deterministic_flags():
    report, called = adjudicate(_report(TRANSLATED), SAMPLE_CV, _Model(boom=True))
    assert called and report.flags == 1 and report.cleared == []


def test_the_job_posting_reaches_the_second_reader():
    model = _Model(AdjudicationVerdict(id=1, supported=False))
    adjudicate(_report("Lideré turnos 14x7, igual que su operación de Yopal"), SAMPLE_CV + "\n14x7", model, job_text="Plant in Yopal, 14x7 shifts")
    assert "Plant in Yopal" in model.prompts[0] and "checked against the job posting" in model.prompts[0]


def test_unknown_or_repeated_ids_are_ignored():
    model = _Model(
        AdjudicationVerdict(id=7, supported=True, evidence=REAL_PASSAGE),
        AdjudicationVerdict(id=1, supported=True, evidence=REAL_PASSAGE),
        AdjudicationVerdict(id=1, supported=True, evidence=REAL_PASSAGE),
    )
    report, _ = adjudicate(_report(TRANSLATED, "Administré clústeres de Kubernetes"), SAMPLE_CV, model)
    assert report.flags == 1 and len(report.cleared) == 1


# --- wiring in the validation node -----------------------------------------------


def _state(**extra):
    pack = TailoringPack(cv=CVContent(headline="h", summary="s", skills=["Kubernetes"]), cover_letter="Dear team,", honesty_note="")
    return {"tailoring": pack, "cv_text": SAMPLE_CV, "ranked_jobs": [], "llm_calls": 2, **extra}


def test_node_counts_the_extra_call_only_when_the_model_was_used(monkeypatch):
    monkeypatch.setattr(vt, "adjudicate", lambda report, cv_text, **_kw: (report, True))
    update = vt.validate_tailoring(_state())
    assert update["fabrication_flags"] >= 1 and update["llm_calls"] == 3  # "Kubernetes" is not in the CV: flagged

    monkeypatch.setattr(vt, "adjudicate", lambda report, cv_text, **_kw: (report, False))
    assert "llm_calls" not in vt.validate_tailoring(_state())


def test_node_skips_the_second_reading_when_the_budget_is_spent(monkeypatch):
    def must_not_run(*_a, **_k):
        pytest.fail("no budget left: the second reading must not run")

    monkeypatch.setattr(vt, "adjudicate", must_not_run)
    update = vt.validate_tailoring(_state(llm_calls=25))
    assert update["fabrication_flags"] >= 1 and "llm_calls" not in update


def test_one_hiccup_is_retried(monkeypatch):
    calls = {"n": 0}

    class _Flaky(_Model):
        def invoke(self, prompt):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("hiccup")
            return super().invoke(prompt)

    model = _Flaky(AdjudicationVerdict(id=1, supported=True, evidence=REAL_PASSAGE))
    report, called = adjudicate(_report(TRANSLATED), SAMPLE_CV, model)
    assert called and calls["n"] == 2 and report.flags == 0


def test_two_failures_say_so_on_stderr_and_keep_the_flags(capsys):
    report, called = adjudicate(_report(TRANSLATED), SAMPLE_CV, _Model(boom=True))
    assert called and report.flags == 1
    assert "segunda lectura no estuvo disponible" in capsys.readouterr().err
