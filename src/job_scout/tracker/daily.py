"""The daily run: search → rank → record → prepare.

``python -m job_scout.tracker.daily`` does, with no human in the loop:

1. loads the saved candidate (CV + profile) and the *search focus* (``data/candidate/focus.json``);
2. runs the existing LangGraph agent once per focus (main roles first, plan B after);
3. records every job that clears ``--floor`` in the tracker (``nueva``), idempotently;
4. for the best new matches (>= ``--min-score``, at most ``--max-prepare``) runs the tailoring
   pipeline, writes the CV (Word + PDF) and the cover letter to ``data/packs/<job>/``
   and marks the job ``preparada``;
5. logs the run (also on failure, so a broken day is visible instead of silent). The person
   sees it all in the app's Mis ofertas tab (the old standalone dashboard.html is retired).

The agent never sends an application. The person reviews the pack and presses "Aplicar".
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

from job_scout.candidate_store import apply_preferences, cv_fingerprint, load_candidate
from job_scout.graph.schemas import Profile
from job_scout.renderer import render_pdf
from job_scout.runner import stream_search, stream_tailor
from job_scout.tracker.store import Tracker

ROOT = Path(__file__).resolve().parents[3]
FOCUS_PATH = ROOT / "data" / "candidate" / "focus.json"
PACKS_DIR = ROOT / "data" / "packs"


def load_focus() -> list[dict]:
    """The searches to run each day: ``[{"name": "...", "roles": [...]}, ...]``.

    ``focus.json`` is written by the person (or the installer). Without it the
    agent searches with the roles it extracted from the CV.
    """
    try:
        data = json.loads(FOCUS_PATH.read_text(encoding="utf-8"))
        focuses = [f for f in data.get("focuses", []) if f.get("roles")]
        return focuses or [{"name": "principal", "roles": []}]
    except (OSError, ValueError):
        return [{"name": "principal", "roles": []}]


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "job"


def _with_roles(profile: Profile, roles: list[str]) -> Profile:
    """The same candidate, searching under different roles (plan B keeps the same CV facts)."""
    return profile.model_copy(update={"primary_roles": roles}) if roles else profile


def prepare_pack(tracker: Tracker, *, thread_id: str, job_id: str, title: str, company: str, candidate_name: str) -> bool:
    """Tailor a CV + letter for one job and save them. Returns True on success."""
    result = None
    for kind, payload in stream_tailor(thread_id=thread_id, selected_job_id=job_id, tags=["daily"]):
        if kind == "result":
            result = payload
    if result is None or result.failed or result.pack is None:
        return False
    save_pack(tracker, result, job_id=job_id, title=title, company=company, candidate_name=candidate_name)
    return True


def save_pack(tracker: Tracker, result, *, job_id: str, title: str, company: str, candidate_name: str) -> Path:
    """Write CV + letter + notes to ``data/packs/<job>/`` and mark the job prepared.

    Shared by the daily run and the app's "Guardar en Mis ofertas" button, so a
    pack looks the same wherever it was made.
    """
    out = PACKS_DIR / _slug(f"{company}-{title}-{job_id[-6:]}")
    out.mkdir(parents=True, exist_ok=True)
    render_pdf(result.pack.cv, candidate_name, out)
    (out / "carta.txt").write_text(result.pack.cover_letter, encoding="utf-8")
    note = f"AVISO: {result.fabrication_flags} frases por revisar\n" if result.fabrication_flags else ""
    (out / "LEEME.txt").write_text(
        f"{note}{result.pack.honesty_note}\n\nRevisa todo antes de enviar. El agente nunca envía nada por ti.\n", encoding="utf-8"
    )
    tracker.mark_prepared(job_id, str(out.relative_to(ROOT)))
    return out


def run_daily(*, floor: int = 50, min_score: int = 70, max_prepare: int = 3, tracker: Tracker | None = None) -> dict:
    """One full daily pass. Returns a summary dict (also logged in the tracker)."""
    tracker = tracker or Tracker()
    stored = load_candidate()
    if stored is None:
        msg = "No hay candidata guardada: abre la app (make app), sube el CV y vuelve a intentar."
        tracker.log_run(focus="-", fetched=0, new_jobs=0, prepared=0, ok=False, message=msg)
        return {"ok": False, "message": msg}

    today = date.today().isoformat()
    cv_id = cv_fingerprint(stored)
    total_fetched = new_jobs = prepared = 0
    problems: list[str] = []
    candidates: list[tuple[str, object]] = []  # (thread_id, RankedJob) that are new and good

    for focus in load_focus():
        thread_id = f"daily-{today}-{_slug(focus['name'])}"
        # Same places the person ticked in the app (not the extractor's guess), then this focus's roles.
        profile = _with_roles(apply_preferences(stored.profile, stored.preferences), focus["roles"])
        result = None
        for kind, payload in stream_search(profile, cv_text=stored.cv_text, thread_id=thread_id, tags=["daily", focus["name"]]):
            if kind == "result":
                result = payload
        if result is None or result.failed:
            problems.append(f"{focus['name']}: {getattr(result, 'error_message', 'sin resultado')}")
            continue
        total_fetched += result.n_jobs_fetched
        problems.extend(f"{focus['name']}: {e}" for e in result.errors)
        for ranked in result.ranked_jobs:
            if ranked.fit_score < floor:
                continue
            if tracker.upsert_ranked(ranked, cv_id):
                new_jobs += 1
                if ranked.fit_score >= min_score:
                    candidates.append((thread_id, ranked))

    candidates.sort(key=lambda c: -c[1].fit_score)
    name = stored.profile.name or "Candidata"
    for thread_id, ranked in candidates[:max_prepare]:
        try:
            if prepare_pack(
                tracker,
                thread_id=thread_id,
                job_id=ranked.job.job_id,
                title=ranked.job.title,
                company=ranked.job.company,
                candidate_name=name,
            ):
                prepared += 1
        except Exception as exc:  # noqa: BLE001 - one bad pack must not stop the day
            problems.append(f"preparar {ranked.job.company}: {type(exc).__name__}: {exc}")

    ok = total_fetched > 0 and not any("sin resultado" in p for p in problems)
    message = "; ".join(problems)[:500]
    tracker.log_run(
        focus=", ".join(f["name"] for f in load_focus()),
        fetched=total_fetched,
        new_jobs=new_jobs,
        prepared=prepared,
        ok=ok,
        message=message,
    )
    return {"ok": ok, "fetched": total_fetched, "new": new_jobs, "prepared": prepared, "message": message}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Búsqueda diaria automática del agente.")
    parser.add_argument("--floor", type=int, default=50, help="puntaje mínimo para guardar una oferta (0-100)")
    parser.add_argument("--min-score", type=int, default=70, help="puntaje mínimo para preparar CV y carta")
    parser.add_argument("--max-prepare", type=int, default=3, help="máximo de paquetes preparados por día (controla el costo)")
    args = parser.parse_args(argv)
    summary = run_daily(floor=args.floor, min_score=args.min_score, max_prepare=args.max_prepare)
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
