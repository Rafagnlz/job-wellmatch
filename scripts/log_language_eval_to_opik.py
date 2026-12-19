"""Log an Opik experiment: does the language of the CV change how well the profile is extracted?

The same fictional CV, in Spanish and in English, is run through profile extraction and scored against its
hand-written label with the project's ``ProfileFieldAccuracy``. Both cases become one Opik dataset
(``wellmatch-language-cases``) and one experiment (``extraction-by-cv-language``), so the owner can open
Opik -> Experiments and compare the two rows. Needs Opik in ``.env`` (OPIK_API_KEY and OPIK_WORKSPACE).

    uv run python scripts/log_language_eval_to_opik.py --yes      # 2 Claude calls
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
LABELS_ES = ROOT / "data" / "labels" / "expected_profiles.yaml"
LABEL_EN = ROOT / "data" / "labels" / "expected_profile_en.yaml"
CV_ES = ROOT / "data" / "fixture_cvs" / "petro_produccion_co.pdf"
CV_EN = ROOT / "data" / "fixture_cvs" / "petro_produccion_en.txt"
DATASET = "wellmatch-language-cases"
EXPERIMENT = "extraction-by-cv-language"


def cases() -> list[dict]:
    from job_scout.tools.cv_reader import extract_cv_text

    es = next(e for e in yaml.safe_load(LABELS_ES.read_text(encoding="utf-8")) if e["cv_file"] == CV_ES.name and e.get("verified"))
    en = yaml.safe_load(LABEL_EN.read_text(encoding="utf-8"))
    return [
        {"case": "cv-es", "language": "es", "cv_text": extract_cv_text(CV_ES), "expected": es["expected"]},
        {"case": "cv-en", "language": "en", "cv_text": CV_EN.read_text(encoding="utf-8"), "expected": en["expected"]},
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes", action="store_true", help="run it (2 Claude calls)")
    args = parser.parse_args()
    if not args.yes:
        print("Plan: sube 2 casos a Opik y corre 2 extracciones. Agrega --yes para ejecutarlo.")
        sys.exit(0)

    import opik
    from opik.evaluation import evaluate

    from job_scout.evals.metrics import ProfileFieldAccuracy
    from job_scout.profile import extract_profile
    from job_scout.tracing import configure_opik

    if not configure_opik():
        raise SystemExit("Opik no está configurado: pon OPIK_API_KEY y OPIK_WORKSPACE en .env (y OPIK_ENABLED=true).")

    dataset = opik.Opik().get_or_create_dataset(DATASET)
    dataset.insert(cases())

    def task(item: dict) -> dict:
        profile = extract_profile(item["cv_text"])
        return {"output": profile.model_dump(), "expected": item["expected"]}

    result = evaluate(
        dataset=dataset,
        task=task,
        scoring_metrics=[ProfileFieldAccuracy()],
        experiment_name=EXPERIMENT,
        task_threads=1,
    )
    for test in result.test_results:
        for score in test.score_results:
            print(f"{test.test_case.dataset_item_id[:8]}  {score.name}: {score.value:.2f}  {score.reason}")


if __name__ == "__main__":
    main()
