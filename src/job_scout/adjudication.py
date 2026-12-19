"""A second reading for what the deterministic validator flagged, language-proof by construction.

``validate_pack`` compares words, so a true statement written in another language than the CV ("Nodal
analysis" for "Análisis nodal", "Petroleum" for "Petróleos") gets flagged. Here a model judges the
MEANING of those flagged statements, under three guards that keep it from simply waving things through:

1. Numbers are never up for discussion. A flagged statement with a figure that is not in the CV stays
   flagged and is not even sent to the model.
2. "Supported" counts only with evidence: a passage the model must copy from the CV word for word. The
   code checks that passage is really in the CV, and that it contains the statement's figures.
3. Any failure (no budget, model error) leaves the flags exactly as the deterministic pass left them.

Only claims already flagged go to the model, so a clean application costs no extra call. The job posting is
given too, because a sentence can mix a fact about the candidate with a fact about the job.
"""

from __future__ import annotations

import sys

from job_scout.config import get_settings
from job_scout.graph.prompts.adjudicate import ADJUDICATE_PROMPT
from job_scout.graph.schemas import AdjudicationResult, ClearedClaim, FabricationReport
from job_scout.llm import get_chat_model
from job_scout.validation import _fact_tokens, _is_number, _normalize, _token_in

_MIN_EVIDENCE_CHARS = 10


def _numbers(text: str) -> list[str]:
    return [t for t in _fact_tokens(text) if _is_number(t)]


def _has_numbers_in(text_norm: str, numbers: list[str]) -> bool:
    words = set(text_norm.split())
    return all(_token_in(n, text_norm, words) for n in numbers)


def adjudicate(report: FabricationReport, cv_text: str, model=None, job_text: str = "") -> tuple[FabricationReport, bool]:
    """Return the report after the second reading, and whether the model was called.

    ``model`` is injectable for tests; by default the configured chat model is used.
    """
    cv_norm = _normalize(cv_text)
    # Guard 1: a figure that is not in the CV is a fabrication, not a translation problem.
    eligible = [f for f in report.flagged if _has_numbers_in(cv_norm, _numbers(f.text))]
    if not eligible or not cv_text.strip():
        return report, False

    claims = "\n".join(f"{i}. {f.text}" for i, f in enumerate(eligible, start=1))
    prompt = ADJUDICATE_PROMPT.format(cv=cv_text, job=job_text or "(no job posting available)", claims=claims)
    result: AdjudicationResult | None = None
    last_error: Exception | None = None
    llm = model or get_chat_model(get_settings().scout_model, temperature=0.0).with_structured_output(AdjudicationResult)
    for _attempt in range(2):  # one retry: a single hiccup of the model must not bury the user in false alarms
        try:
            result = llm.invoke(prompt)
            break
        except Exception as exc:  # noqa: BLE001 - guard 3: the second reading must never break an application
            last_error = exc
    if result is None:
        print(
            f"Aviso: la segunda lectura no estuvo disponible ({type(last_error).__name__}); "
            "se muestran las marcas de la primera comprobación sin revisar.",
            file=sys.stderr,
        )
        return report, True

    cleared: list[ClearedClaim] = []
    cleared_ids: set[int] = set()
    for verdict in result.verdicts:
        if not verdict.supported or not (1 <= verdict.id <= len(eligible)) or verdict.id in cleared_ids:
            continue
        claim = eligible[verdict.id - 1]
        evidence = verdict.evidence.strip()
        evidence_norm = _normalize(evidence)
        # Guard 2: the evidence must be a real passage of the CV and carry the claim's figures.
        if len(evidence) < _MIN_EVIDENCE_CHARS or evidence_norm not in cv_norm:
            continue
        if not _has_numbers_in(evidence_norm, _numbers(claim.text)):
            continue
        cleared.append(ClearedClaim(where=claim.where, text=claim.text, evidence=evidence))
        cleared_ids.add(verdict.id)

    cleared_texts = {(c.where, c.text) for c in cleared}
    remaining = [f for f in report.flagged if (f.where, f.text) not in cleared_texts]
    return report.model_copy(update={"flagged": remaining, "flags": len(remaining), "cleared": [*report.cleared, *cleared]}), True
