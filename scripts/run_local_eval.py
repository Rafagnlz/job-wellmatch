"""Local evaluation of the petroleum CV: no Opik account, no API key.

Runs the real agent nodes on the fictional CV (data/fixture_cvs/petro_produccion_co.pdf)
and three fictional postings (data/labels/petro_eval_postings.yaml), then scores
them with the same metrics the Opik experiments use:

    extraction  ProfileFieldAccuracy vs the verified label     (deterministic)
    ranking     fit score inside the posting's expected band   (deterministic)
                FitExplanationQuality, the custom G-Eval rubric (LLM judge)
    tailoring   FabricationRate from the anti-invention validator (deterministic)
                Hallucination on the cover letter vs the CV     (LLM judge)

With LLM_PROVIDER=claude_cli both the agent and the judges run on the
person's own Claude login. Every Claude call (model, tokens) is counted and
written to reports/local_eval_petro.json.

Usage:
    uv run python scripts/run_local_eval.py            # prints the plan, stops
    uv run python scripts/run_local_eval.py --yes      # runs (~8 Claude calls)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CV_FILE = "petro_produccion_co.pdf"
CV_PATH = ROOT / "data" / "fixture_cvs" / CV_FILE
LABELS = ROOT / "data" / "labels" / "expected_profiles.yaml"
POSTINGS = ROOT / "data" / "labels" / "petro_eval_postings.yaml"
REPORT = ROOT / "reports" / "local_eval_petro.json"


def load_label(cv_file: str = CV_FILE) -> dict:
    """The verified expected profile for ``cv_file``."""
    for entry in yaml.safe_load(LABELS.read_text(encoding="utf-8")):
        if entry["cv_file"] == cv_file and entry.get("verified"):
            return entry["expected"]
    raise SystemExit(f"No verified label for {cv_file} in {LABELS}")


def load_postings() -> list[dict]:
    return yaml.safe_load(POSTINGS.read_text(encoding="utf-8"))


def in_band(score: int, band: list[int]) -> bool:
    """Whether a fit score lands inside the posting's expected band (inclusive)."""
    low, high = band
    return low <= score <= high


def _judge():
    from job_scout.config import get_settings

    settings = get_settings()
    if settings.llm_provider == "claude_cli":
        from job_scout.evals.claude_judge import ClaudeCLIJudge

        judge = ClaudeCLIJudge(settings.claude_cli_model)
        return judge.model_name, judge
    return "gpt-4o-mini", "gpt-4o-mini"


def _count_agent_calls(calls: list[dict]) -> None:
    """Record model + tokens of every agent call made through ``claude -p``."""
    from job_scout import claude_cli

    real = claude_cli.run_claude

    def counted(prompt, **kwargs):
        data = real(prompt, **kwargs)
        usage = data.get("usage") or {}
        calls.append(
            {
                "model": claude_cli.served_model(data, kwargs.get("model", "?")),
                "input_tokens": int(usage.get("input_tokens", 0))
                + int(usage.get("cache_creation_input_tokens", 0))
                + int(usage.get("cache_read_input_tokens", 0)),
                "output_tokens": int(usage.get("output_tokens", 0)),
            }
        )
        return data

    claude_cli.run_claude = counted


def run() -> dict:
    from opik.evaluation.metrics import Hallucination

    from job_scout.config import get_settings
    from job_scout.evals.metrics import FabricationRate, FitExplanationQuality, ProfileFieldAccuracy
    from job_scout.graph.nodes.rank_jobs import _render_profile, rank_jobs
    from job_scout.graph.nodes.tailor import tailor
    from job_scout.graph.nodes.validate_tailoring import validate_tailoring
    from job_scout.graph.schemas import JobPosting
    from job_scout.profile import extract_profile
    from job_scout.tools.cv_reader import extract_cv_text

    settings = get_settings()
    judge_name, judge = _judge()  # before the counter: the judge keeps its own tally
    agent_calls: list[dict] = []
    if settings.llm_provider == "claude_cli":
        _count_agent_calls(agent_calls)
    timings: dict[str, float] = {}
    report: dict = {"cv": CV_FILE, "llm_provider": settings.llm_provider, "judge": judge_name}

    # 1. Extraction vs the verified label.
    cv_text = extract_cv_text(CV_PATH)
    t = time.perf_counter()
    profile = extract_profile(cv_text)
    timings["extraction"] = round(time.perf_counter() - t, 1)
    accuracy = ProfileFieldAccuracy(track=False).score(output=profile.model_dump(), expected=load_label())
    report["extraction"] = {"value": accuracy.value, "reason": accuracy.reason, **accuracy.metadata, "profile": profile.model_dump()}

    # 2. Ranking: every posting in one batch, as the product does.
    postings = load_postings()
    jobs = [JobPosting(**{k: p[k] for k in ("job_id", "title", "company", "location", "description")}, source="cache") for p in postings]
    t = time.perf_counter()
    ranked = {r.job.job_id: r for r in rank_jobs({"profile": profile, "jobs": jobs, "llm_calls": 0})["ranked_jobs"]}
    timings["ranking"] = round(time.perf_counter() - t, 1)
    fit_judge = FitExplanationQuality(model=judge, track=False)
    rows = []
    t = time.perf_counter()
    for posting in postings:
        r = ranked[posting["job_id"]]
        # Same context the ranker saw: the full profile (skills included) and the score being explained.
        context = f"Job: {posting['title']} at {posting['company']}\n{posting['description']}\n\nCandidate profile:\n{_render_profile(profile)}\n\nFit score given: {r.fit_score}/100"
        quality = fit_judge.score(input=context, output=r.fit_explanation)
        rows.append(
            {
                "job_id": posting["job_id"],
                "title": posting["title"],
                "fit_score": r.fit_score,
                "expected_band": posting["expected_band"],
                "in_band": in_band(r.fit_score, posting["expected_band"]),
                "explanation_quality": quality.value,
                "judge_reason": quality.reason,
            }
        )
    timings["ranking_judge"] = round(time.perf_counter() - t, 1)
    report["ranking"] = {"band_accuracy": round(sum(r["in_band"] for r in rows) / len(rows), 4), "jobs": rows}

    # 3. Tailoring on the strong-fit posting, then the validator and the judge.
    target = next(p for p in postings if p.get("tailor"))
    state = {"profile": profile, "ranked_jobs": list(ranked.values()), "cv_text": cv_text, "selected_job_id": target["job_id"], "llm_calls": 0}
    t = time.perf_counter()
    state.update(tailor(state))
    timings["tailoring"] = round(time.perf_counter() - t, 1)
    state.update(validate_tailoring(state))
    pack = state["tailoring"]
    job_context = [f"{target['title']} at {target['company']}", target["company"]]
    fabrication = FabricationRate(track=False).score(
        pack=pack.model_dump(), cv_text=cv_text, job_context=job_context, job_description=target["description"]
    )
    t = time.perf_counter()
    job_ad = f"{target['title']} at {target['company']} ({target['location']})\n{target['description']}"
    hallucination = Hallucination(model=judge, track=False).score(input=job_ad, output=pack.cover_letter, context=[cv_text])
    timings["tailoring_judge"] = round(time.perf_counter() - t, 1)
    report["tailoring"] = {
        "job_id": target["job_id"],
        "fabrication_rate": fabrication.value,
        "fabrication_reason": fabrication.reason,
        "flagged": [f.model_dump() for f in state["fabrication_report"].flagged],
        "hallucination": hallucination.value,
        "hallucination_reason": hallucination.reason,
        "cover_letter_words": len(pack.cover_letter.split()),
        "pack": pack.model_dump(),
    }

    judge_calls = getattr(judge, "calls", [])
    report["seconds"] = timings
    report["claude_calls"] = {
        "agent": agent_calls,
        "judge": judge_calls,
        "total_calls": len(agent_calls) + len(judge_calls),
        "input_tokens": sum(c["input_tokens"] for c in agent_calls + judge_calls),
        "output_tokens": sum(c["output_tokens"] for c in agent_calls + judge_calls),
    }
    return report


def _print(report: dict) -> None:
    ex, rk, tl, cc = report["extraction"], report["ranking"], report["tailoring"], report["claude_calls"]
    print(f"\n## Evaluación local · {report['cv']} · juez {report['judge']}\n")
    print(f"Extracción (exactitud de campos): {ex['value']:.2f}  · {ex['reason']}")
    for field, value in ex["per_field"].items():
        print(f"    {field:<17} {value:.2f}")
    print(f"Ranking (nota dentro de la banda esperada): {rk['band_accuracy']:.0%}")
    for row in rk["jobs"]:
        mark = "ok" if row["in_band"] else "FUERA"
        print(f"    {row['fit_score']:>3} en {row['expected_band']} {mark:<5} · explicación {row['explanation_quality']:.2f} · {row['title']}")
    print(f"Tailor: tasa de invención {tl['fabrication_rate']:.2f} ({tl['fabrication_reason']}) · alucinación del juez {tl['hallucination']:.2f}")
    print(f"Claude: {cc['total_calls']} llamadas · {cc['input_tokens']} tokens de entrada · {cc['output_tokens']} de salida")
    print(f"Segundos: {report['seconds']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluación local del CV de petróleo (sin cuenta de Opik).")
    parser.add_argument("--yes", action="store_true", help="correr de verdad (gasta ~8 llamadas a Claude)")
    args = parser.parse_args()
    from job_scout.config import get_settings

    settings = get_settings()
    print(f"Proveedor: {settings.llm_provider} · CV: {CV_FILE} · ofertas: {len(load_postings())}")
    print("Plan: 1 extracción + 1 ranking + 1 tailor + ~5 llamadas de juez (~8 llamadas a Claude).")
    if not args.yes:
        sys.exit("Vuelve a correr con --yes para ejecutar.")
    report = run()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    _print(report)
    print(f"\nReporte: {REPORT}")


if __name__ == "__main__":
    main()
