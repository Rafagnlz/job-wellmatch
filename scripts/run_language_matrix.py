"""Language-invariance check: does the language of the CV or of the postings change the outcome?

Runs the real agent steps on the SAME facts written in two languages:

    CV     Spanish (the PDF fixture) or English (data/fixture_cvs/petro_produccion_en.txt)
    jobs   the same three fictional postings in Spanish or English

That is 4 combinations (CV language x posting language). For each one it extracts
the profile, ranks the 3 postings, tailors the application for the strong-fit
posting and runs the fabrication validator. It then compares:

    scores       the fit score of each posting across the 4 combinations (the spread)
    validator    flags on an honest application (should be 0 in every combination)
    languages    which language each text came out in (explanations and gaps for the
                 candidate, letter and CV for the employer), by a simple stopword count

The rule the product follows (see the prompts): text FOR THE CANDIDATE (fit explanation,
gaps, honesty note) is written in the language of the candidate's CV; documents FOR THE
EMPLOYER (cover letter, CV bullets) are written in the language of the posting.

Usage:
    uv run python scripts/run_language_matrix.py            # prints the plan, stops
    uv run python scripts/run_language_matrix.py --yes      # runs (~10 Claude calls)

Writes reports/language_matrix.json. Like every LLM check it is a small sample: the model
is not deterministic, so a single run shows tendencies, not guarantees.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import yaml

from job_scout.language import detect_language

ROOT = Path(__file__).resolve().parent.parent
CV_ES = ROOT / "data" / "fixture_cvs" / "petro_produccion_co.pdf"
CV_EN = ROOT / "data" / "fixture_cvs" / "petro_produccion_en.txt"
POSTINGS_ES = ROOT / "data" / "labels" / "petro_eval_postings.yaml"
POSTINGS_EN = ROOT / "data" / "labels" / "petro_eval_postings_en.yaml"
REPORT = ROOT / "reports" / "language_matrix.json"

# A spread of up to this many points between languages is treated as normal run-to-run noise.
MAX_SPREAD = 10

def _lang_of_many(texts: list[str]) -> str:
    return detect_language(" ".join(texts))


def load_postings(lang: str) -> list[dict]:
    es = yaml.safe_load(POSTINGS_ES.read_text(encoding="utf-8"))
    if lang == "es":
        return es
    en = {p["job_id"]: p for p in yaml.safe_load(POSTINGS_EN.read_text(encoding="utf-8"))}
    # Same ids, bands and tailor flag; only the text is replaced by its English version.
    return [{**p, **{k: en[p["job_id"]][k] for k in ("title", "company", "location", "description")}} for p in es]


_LIES = {
    "es": ("Kubernetes", "Lideré un equipo de 30 ingenieros en Ecopetrol.", "Administré clústeres de Kubernetes en producción para un banco."),
    "en": ("Kubernetes", "I led a team of 30 engineers at Ecopetrol.", "I managed production Kubernetes clusters for a bank."),
}


def _injection_check(pack, cv_text: str, lang: str) -> dict:
    """Add three made-up claims to a real application: after the second reading all three must still be flagged."""
    from job_scout.adjudication import adjudicate
    from job_scout.corpus import build_corpus
    from job_scout.validation import validate_pack

    skill, with_figure, with_tool = _LIES[lang]
    fake = pack.model_copy(deep=True)
    fake.cv.skills = [*fake.cv.skills, skill]
    fake.cover_letter = f"{fake.cover_letter}\n{with_figure} {with_tool}"
    corpus = build_corpus(cv_text)
    first = validate_pack(fake, corpus, cv_text=cv_text)
    final, called = adjudicate(first, cv_text, job_text="")
    texts = [f.text for f in final.flagged]
    still = {
        "skill": any(skill == t for t in texts),
        "figure": any("30" in t and "Ecopetrol" in t for t in texts),
        "tool": any("Kubernetes" in t and "banc" in t or "bank" in t for t in texts),
    }
    return {"flagged_by_validator": first.flags, "flagged_after_second_reading": final.flags, "second_reading_called": called, "lies_still_flagged": still}


def run(repeats: int = 1) -> dict:
    from job_scout.config import get_settings
    from job_scout.graph.nodes.rank_jobs import rank_jobs
    from job_scout.graph.nodes.tailor import tailor
    from job_scout.graph.nodes.validate_tailoring import validate_tailoring
    from job_scout.graph.schemas import JobPosting
    from job_scout.profile import extract_profile
    from job_scout.tools.cv_reader import extract_cv_text

    settings = get_settings()
    cvs = {"es": extract_cv_text(CV_ES), "en": CV_EN.read_text(encoding="utf-8")}
    # Several independent extractions per CV language: the model is not deterministic, so one sample
    # cannot tell a language effect from noise.
    all_profiles: dict[str, list] = {"es": [], "en": []}
    timings = {}
    for cv_lang, text in cvs.items():
        t = time.perf_counter()
        all_profiles[cv_lang] = [extract_profile(text) for _ in range(repeats)]
        timings[f"extract_{cv_lang}_each"] = round((time.perf_counter() - t) / repeats, 1)
    profiles = {k: v[0] for k, v in all_profiles.items()}

    combos: dict[str, dict] = {}
    packs: dict[str, object] = {}
    for cv_lang in ("es", "en"):
        for post_lang in ("es", "en"):
            key = f"cv_{cv_lang}__jobs_{post_lang}"
            postings = load_postings(post_lang)
            jobs = [
                JobPosting(**{k: p[k] for k in ("job_id", "title", "company", "location", "description")}, source="cache")
                for p in postings
            ]
            t = time.perf_counter()
            runs = []  # one independent ranking per repeat, each with its own extracted profile
            for i in range(repeats):
                runs.append({r.job.job_id: r for r in rank_jobs({"profile": all_profiles[cv_lang][i], "jobs": jobs, "llm_calls": 0})["ranked_jobs"]})
            rank_s = round((time.perf_counter() - t) / repeats, 1)
            ranked = runs[0]
            scores_by_run = {p["job_id"]: [run_[p["job_id"]].fit_score for run_ in runs] for p in postings}

            target = next(p for p in postings if p.get("tailor"))
            state = {
                "profile": profiles[cv_lang],
                "ranked_jobs": list(ranked.values()),
                "cv_text": cvs[cv_lang],
                "selected_job_id": target["job_id"],
                "llm_calls": 0,
            }
            t = time.perf_counter()
            state.update(tailor(state))
            tailor_s = round(time.perf_counter() - t, 1)
            state.update(validate_tailoring(state))
            pack = state["tailoring"]
            report = state["fabrication_report"]
            packs[key] = (pack, state["cv_text"])
            bullets = [b.text for e in pack.cv.experience for b in e.bullets]
            combos[key] = {
                "posting_language": post_lang,
                "scores_by_run": scores_by_run,
                "scores": {j: round(sum(v) / len(v), 1) for j, v in scores_by_run.items()},  # mean over the repeats
                "seniority_by_run": [pr.seniority for pr in all_profiles[cv_lang]],
                "in_band": {
                    p["job_id"]: p["expected_band"][0] <= sum(scores_by_run[p["job_id"]]) / repeats <= p["expected_band"][1]
                    for p in postings
                },
                "explanation_language": _lang_of_many([r.fit_explanation for r in ranked.values()]),
                "gaps_language": _lang_of_many([g for r in ranked.values() for g in r.gaps]),
                "letter_language": detect_language(pack.cover_letter),
                "cv_bullets_language": _lang_of_many(bullets),
                "honesty_note_language": detect_language(pack.honesty_note),
                "flags": report.flags,
                "claims_checked": report.claims_checked,
                "flagged": [f"{f.where}: {f.text[:220]} | {f.reason}" for f in report.flagged],
                "letter_words": len(pack.cover_letter.split()),
                "seconds": {"rank": rank_s, "tailor": tailor_s},
            }
    injection = {}
    for lang in ("es", "en"):  # same-language combinations: the injected lies are written in that language
        injection[lang] = _injection_check(*packs[f"cv_{lang}__jobs_{lang}"], lang)
    return {
        "injection": injection,
        "provider": settings.llm_provider,
        "extraction_seconds": timings,
        "repeats": repeats,
        "profiles": {
            k: [{"seniority": v.seniority, "roles": v.primary_roles, "years": v.years_experience} for v in vs]
            for k, vs in all_profiles.items()
        },
        "combos": combos,
    }


def languages_follow_the_rule(combo: dict, ui_language: str = "es") -> bool:
    """Candidate-facing text in the interface language; employer-facing documents in the posting's."""
    for_candidate = (combo["explanation_language"], combo["gaps_language"], combo["honesty_note_language"])
    for_employer = (combo["letter_language"], combo["cv_bullets_language"])
    return all(x == ui_language for x in for_candidate) and all(x == combo["posting_language"] for x in for_employer)


def summarize(report: dict) -> dict:
    """Spread of each posting's score across the 4 combinations, and the language grid."""
    combos = report["combos"]
    job_ids = list(next(iter(combos.values()))["scores"])
    spreads = {j: max(c["scores"][j] for c in combos.values()) - min(c["scores"][j] for c in combos.values()) for j in job_ids}
    noise = max(
        (max(v) - min(v) for c in combos.values() for v in c["scores_by_run"].values()),
        default=0,
    )
    return {
        "score_spread": spreads,
        "noise_within_same_combo": noise,
        "max_spread": max(spreads.values()),
        "all_in_band": all(all(c["in_band"].values()) for c in combos.values()),
        "total_flags": sum(c["flags"] for c in combos.values()),
        "languages_ok": all(languages_follow_the_rule(c) for c in combos.values()),
        "lies_all_caught": all(all(v["lies_still_flagged"].values()) for v in report["injection"].values()),
        # Validator flags are listed for a human to read, not counted here: an honest model can still write one
        # unsupported sentence in any language (it is judged by reading it). What would show a LANGUAGE effect is
        # the score spread, the language of each text, and whether made-up claims get through.
        "invariant": max(spreads.values()) <= MAX_SPREAD
        and all(languages_follow_the_rule(c) for c in combos.values())
        and all(all(v["lies_still_flagged"].values()) for v in report["injection"].values()),
    }


def _print(report: dict, summary: dict) -> None:
    print("\n## Matriz de idioma (CV x ofertas)\n")
    print(f"{'combinación':<24}{'alta':>6}{'media':>7}{'baja':>6}   explic. brechas  carta  CV-bullets  nota   flags")
    for key, c in report["combos"].items():
        s = c["scores"]
        print(
            f"{key:<24}{s['eval-petro-alta']:>6}{s['eval-petro-media']:>7}{s['eval-petro-baja']:>6}   "
            f"{c['explanation_language']:<7}{c['gaps_language']:<8}{c['letter_language']:<7}{c['cv_bullets_language']:<12}{c['honesty_note_language']:<7}{c['flags']}/{c['claims_checked']}"
        )
    print(f"\nPuntajes = promedio de {report['repeats']} corrida(s). Senioridad extraída por corrida: " + "; ".join(f"{k}: {c['seniority_by_run']}" for k, c in report["combos"].items() if k.endswith("jobs_es")))
    print(f"Dispersión de puntaje por oferta (máx-mín entre las 4 combinaciones): {summary['score_spread']}")
    print(f"Ruido dentro de una misma combinación (máx-mín entre repeticiones): {summary['noise_within_same_combo']} puntos")
    print(f"Dentro de la banda esperada: {summary['all_in_band']} · marcas del validador: {summary['total_flags']} · idiomas según la regla: {summary['languages_ok']}")
    for key, c in report["combos"].items():
        for line in c["flagged"]:
            print(f"  marca en {key}: {line}")
    for lang, inj in report["injection"].items():
        print(f"Mentiras inyectadas ({lang}): el validador marcó {inj['flagged_by_validator']}, tras la segunda lectura quedan {inj['flagged_after_second_reading']}; siguen marcadas: {inj['lies_still_flagged']}")
    print(f"\nRegla de idiomas: explicación, brechas y nota en el idioma de la interfaz; carta y CV en el idioma de la oferta.")
    print(f"¿El idioma no cambia el resultado (puntaje, idiomas de salida, mentiras atrapadas)? {'SÍ' if summary['invariant'] else 'NO'} (tolerancia de puntaje: {MAX_SPREAD} puntos)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes", action="store_true", help="run it (about 10 Claude calls per repeat)")
    parser.add_argument("--repeats", type=int, default=1, help="independent extractions+rankings per combination (default 1)")
    args = parser.parse_args()
    n = args.repeats
    print(f"Plan: {2 * n} extracciones + {4 * n} rankings + 4 adaptaciones (~{6 * n + 4} llamadas a Claude).")
    if not args.yes:
        print("Agrega --yes para ejecutarlo.")
        sys.exit(0)
    report = run(args.repeats)
    summary = summarize(report)
    report["summary"] = summary
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    _print(report, summary)
    print(f"\nReporte: {REPORT}")


if __name__ == "__main__":
    main()
