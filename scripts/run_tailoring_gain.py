"""How much closer to the posting does the adapted CV get, without inventing anything?

For each fictional posting it tailors the fictional CV and compares, before and after:

    coverage    share of the posting's terms that the CV really backs and that appear in the CV text
                (original CV text vs the adapted CV: headline, summary, bullets, skills, education)
    forbidden   terms the CV does NOT back that show up in the adapted CV (must be 0: an invention)
    flags       the fabrication validator on the adapted CV (must be 0)
    changed     bullets dropped / bullet order changed, as information

    uv run python scripts/run_tailoring_gain.py --yes        # ~5 Claude calls

Writes reports/tailoring_gain.json. One run is one sample: the model is not deterministic.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CV_PATH = ROOT / "data" / "fixture_cvs" / "petro_produccion_co.pdf"
POSTINGS = ROOT / "data" / "labels" / "petro_eval_postings.yaml"
TERMS = ROOT / "data" / "labels" / "petro_tailoring_terms.yaml"
REPORT = ROOT / "reports" / "tailoring_gain.json"


def _fold(text: str) -> str:
    """Lowercase and strip accents, so 'perforación' matches 'perforacion'."""
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")


def coverage(text: str, supported: list[list[str]]) -> tuple[float | None, list[str]]:
    """Share of supported terms with at least one accepted spelling in ``text``, and the ones still missing."""
    if not supported:
        return None, []
    folded = _fold(text)
    missing = [spellings[0] for spellings in supported if not any(_fold(s) in folded for s in spellings)]
    return round(1 - len(missing) / len(supported), 2), missing


def forbidden_hits(text: str, forbidden: list[str]) -> list[str]:
    folded = _fold(text)
    return [t for t in forbidden if _fold(t) in folded]


def cv_text_of(pack) -> str:
    cv = pack.cv
    parts = [cv.headline, cv.summary, *cv.skills, *cv.education]
    parts += [b.text for e in cv.experience for b in e.bullets]
    return "\n".join(parts)


def run() -> dict:
    from job_scout.corpus import build_corpus
    from job_scout.graph.nodes.rank_jobs import rank_jobs
    from job_scout.graph.nodes.tailor import tailor
    from job_scout.graph.nodes.validate_tailoring import validate_tailoring
    from job_scout.graph.schemas import JobPosting
    from job_scout.profile import extract_profile
    from job_scout.tools.cv_reader import extract_cv_text

    cv_text = extract_cv_text(CV_PATH)
    postings = yaml.safe_load(POSTINGS.read_text(encoding="utf-8"))
    terms = yaml.safe_load(TERMS.read_text(encoding="utf-8"))
    jobs = [JobPosting(**{k: p[k] for k in ("job_id", "title", "company", "location", "description")}, source="cache") for p in postings]
    profile = extract_profile(cv_text)
    ranked = rank_jobs({"profile": profile, "jobs": jobs, "llm_calls": 0})["ranked_jobs"]
    corpus = build_corpus(cv_text)
    # role lines such as "Ingeniera de Producción, Empresa (2021-2026)" are corpus items but not achievements
    original_bullets = [i.id for i in corpus.items if i.kind == "bullet" and not re.search(r"\(\d{4}\s*-\s*\d{4}\)", i.text)]
    rows = []
    for p in postings:
        state = {"profile": profile, "ranked_jobs": ranked, "cv_text": cv_text, "selected_job_id": p["job_id"], "llm_calls": 1}
        state.update(tailor(state))
        state.update(validate_tailoring(state))
        pack = state["tailoring"]
        t = terms[p["job_id"]]
        after_text = cv_text_of(pack)
        before_cov, _ = coverage(cv_text, t["supported"])
        after_cov, missing_after = coverage(after_text, t["supported"])
        used = [b.corpus_ref for e in pack.cv.experience for b in e.bullets]
        rows.append(
            {
                "job_id": p["job_id"],
                "fit_score": next(r.fit_score for r in ranked if r.job.job_id == p["job_id"]),
                "coverage_before": before_cov,
                "coverage_after": after_cov,
                "still_missing": missing_after,
                "forbidden_in_adapted": forbidden_hits(after_text, t["forbidden"]),
                "validator_flags": state["fabrication_flags"],
                "flagged": [f"{f.where}: {f.text[:160]} | {f.reason[:60]}" for f in state["fabrication_report"].flagged],
                "bullets_dropped": [b for b in original_bullets if b not in used],
                "bullet_order_changed": used != [b for b in original_bullets if b in used],
                "headline": pack.cv.headline,
                "summary": pack.cv.summary,
            }
        )
    return {"rows": rows}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes", action="store_true")
    args = parser.parse_args()
    print("Plan: 1 extracción + 1 ranking + 3 adaptaciones (~5 llamadas a Claude).")
    if not args.yes:
        print("Agrega --yes para ejecutarlo.")
        sys.exit(0)
    report = run()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{'oferta':<18}{'puntaje':>8}{'cobertura antes':>17}{'después':>9}  inventos  marcas  orden")
    for r in report["rows"]:
        b = "n/a" if r["coverage_before"] is None else f"{r['coverage_before']:.2f}"
        a = "n/a" if r["coverage_after"] is None else f"{r['coverage_after']:.2f}"
        print(f"{r['job_id']:<18}{r['fit_score']:>8}{b:>17}{a:>9}  {len(r['forbidden_in_adapted']):>8}  {r['validator_flags']:>6}  {'cambió' if r['bullet_order_changed'] else 'igual'}")
        if r["still_missing"]:
            print("   faltan:", ", ".join(r["still_missing"]))
        for line in r["flagged"]:
            print("   marca:", line)
        if r["forbidden_in_adapted"]:
            print("   INVENTO:", ", ".join(r["forbidden_in_adapted"]))
    print(f"\nReporte: {REPORT}")


if __name__ == "__main__":
    main()
