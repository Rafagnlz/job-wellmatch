"""The tailoring measure and the rules the tailor prompt must keep."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from job_scout.graph.prompts.tailor import TAILOR_PROMPT

_SPEC = importlib.util.spec_from_file_location("run_tailoring_gain", Path(__file__).resolve().parent.parent / "scripts" / "run_tailoring_gain.py")
gain = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(gain)


def test_coverage_counts_any_accepted_spelling_and_ignores_accents():
    supported = [["bombeo electrosumergible", "bes"], ["perforación"], ["cuadrillas"]]
    value, missing = gain.coverage("Optimicé pozos con BES en perforacion", supported)
    assert value == 0.67 and missing == ["cuadrillas"]


def test_coverage_is_not_applicable_without_supported_terms():
    assert gain.coverage("cualquier texto", []) == (None, [])


def test_forbidden_terms_are_found_regardless_of_case_and_accents():
    assert gain.forbidden_hits("Experiencia en Recobro Mejorado", ["recobro mejorado", "inyección de agua"]) == ["recobro mejorado"]
    assert gain.forbidden_hits("Producción de crudo", ["react"]) == []


def test_the_prompt_asks_to_mirror_the_posting_and_order_by_relevance_without_inventing():
    for rule in ("Mirror the job", "Order by relevance", "never add a requirement the candidate does not meet", "never write gaps, excuses or disclaimers"):
        assert rule in TAILOR_PROMPT
    # the no-invention rules must still be there, first
    assert TAILOR_PROMPT.index("do NOT add, infer, or fabricate") < TAILOR_PROMPT.index("Mirror the job")
