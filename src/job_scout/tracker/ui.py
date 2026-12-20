"""The "Mis ofertas" and "Seguimiento" tabs: the daily tracker inside the one Gradio app.

Before this, the tracker lived in a separate local web page (``tracker.dashboard``,
port 8792, retired Dec 18 2026) with no way to go back and forth with the search
wizard. Here the same data and the same actions live as two tabs of the app:

- Mis ofertas: counters, last automatic search, "Buscar ofertas nuevas ahora",
  jobs ready to apply (CV + letter prepared) and new jobs found.
- Seguimiento: applied jobs with no answer for 7 days (follow-up email as a Gmail
  draft + a LinkedIn tip), and the ones in process with their status.

The action functions (``apply_job``, ``discard_job``...) are plain Python, so
the tests drive them without a browser; ``build_tracker_tabs`` only wires them
to buttons. Every change goes through ``Tracker``, the same SQLite store the
daily run writes, so both paths always agree.
"""

from __future__ import annotations

import json
from html import escape
from pathlib import Path

import gradio as gr

from job_scout.candidate_store import cv_fingerprint
from job_scout.gmail_draft import DRAFTS_URL, GmailNotConfigured, create_draft, followup_email, linkedin_recruiter_url
from job_scout.tracker.store import STATUSES, Tracker, safe_url

ROOT = Path(__file__).resolve().parents[3]
FOLLOWUP_DAYS = 7  # decided Dec 11 2026: remind after 7 days without an answer
_LABEL = {
    "nueva": "Nueva",
    "preparada": "Lista para revisar",
    "aplicada": "Aplicada",
    "entrevista": "Entrevista",
    "oferta": "Oferta",
    "rechazada": "Rechazada",
    "descartada": "Descartada",
}
IN_PROCESS = ("aplicada", "entrevista", "oferta", "rechazada")
TAB_SEARCH, TAB_OFFERS, TAB_FOLLOWUP = "buscar", "ofertas", "seguimiento"


def _tracker() -> Tracker:
    """The tracker the app uses (a seam for tests)."""
    return Tracker()


# --- Actions (no Gradio here: tested directly) -------------------------------------


def apply_job(job_id: str) -> bool:
    """The person opened the posting to apply: record it as applied."""
    return _tracker().set_status(job_id, "aplicada", "desde la app")


def discard_job(job_id: str) -> bool:
    return _tracker().set_status(job_id, "descartada", "desde la app")


def change_status(job_id: str, status: str) -> bool:
    return _tracker().set_status(job_id, status, "desde la app") if status in STATUSES else False


def mark_followed_up(job_id: str) -> None:
    _tracker().touch_contact(job_id)


def followup_text(job_id: str) -> tuple[str, str]:
    """(subject, body) of the follow-up email for one saved job, signed with the saved CV's name."""
    from job_scout.candidate_store import load_candidate

    app = next((a for a in _tracker().all() if a["job_id"] == job_id), None)
    if app is None:
        return "", ""
    stored = load_candidate()
    return followup_email(app, stored.profile.name if stored and stored.profile.name else "")


def draft_followup(job_id: str, create=None) -> str:
    """Leave the follow-up email as a Gmail draft. Returns an HTML note for the person (never sends)."""
    subject, body = followup_text(job_id)
    if not subject:
        return '<div class="js-run js-run-fail">No encontré esa oferta.</div>'
    try:
        (create or create_draft)(subject, body)
    except GmailNotConfigured as exc:
        return f'<div class="js-run">{escape(str(exc))}</div>'
    except Exception as exc:  # noqa: BLE001 - say why, the text is still below to copy
        return f'<div class="js-run js-run-fail">No se pudo crear el borrador en Gmail ({escape(str(exc))}). Copia el texto de abajo y pégalo en un correo nuevo.</div>'
    return (
        '<div class="js-run">✉️ Borrador listo en tu Gmail. Revísalo, agrega el correo del reclutador y envíalo tú. '
        f'<a href="{DRAFTS_URL}" target="_blank" rel="noopener noreferrer">Abrir borradores ↗</a></div>'
    )


def save_ranked(ranked_jobs) -> int:
    """Save search results into Mis ofertas. Returns how many were new."""
    tracker = _tracker()
    cv_id = cv_fingerprint()
    return sum(1 for ranked in ranked_jobs if tracker.upsert_ranked(ranked, cv_id))


def stale_score(app: dict, current_cv: str) -> bool:
    """True when this job was scored against a CV other than the one saved now.

    Jobs saved before the fingerprint existed (``cv_id`` empty) are not flagged:
    we cannot know, and a false alarm teaches people to ignore the warning.
    """
    saved = app.get("cv_id") or ""
    return bool(saved and current_cv and saved != current_cv)


STALE_NOTE = '<div class="js-stale">⚠ Este puntaje se calculó con otra hoja de vida.</div>'

RESCORE_CHUNK = 20  # jobs per ranking call group; stays well under MAX_LLM_CALLS_PER_RUN


def stale_jobs(tracker: Tracker | None = None, current_cv: str | None = None) -> list[dict]:
    """Saved jobs whose score came from a CV other than the current one."""
    tracker = tracker or _tracker()
    current = cv_fingerprint() if current_cv is None else current_cv
    return [a for a in tracker.all() if stale_score(a, current)]


def rescore_saved(rank_fn=None) -> str:
    """Re-score every stale saved job against the CV saved now. Returns a message for the person.

    Uses the agent's own ranking node, so a re-scored job gets exactly the score
    a fresh search would give it. Jobs saved before the full posting was kept
    (``job_json`` empty) cannot be re-scored and are reported, not hidden.
    """
    from job_scout.candidate_store import apply_preferences, load_candidate
    from job_scout.graph.schemas import JobPosting

    if rank_fn is None:
        from job_scout.graph.nodes.rank_jobs import rank_jobs as rank_fn
    stored = load_candidate()
    if stored is None:
        return "Primero sube tu hoja de vida en la pestaña Buscar."
    tracker, current = _tracker(), cv_fingerprint(stored)
    stale = stale_jobs(tracker, current)
    postings = [JobPosting.model_validate_json(a["job_json"]) for a in stale if a.get("job_json")]
    missing = len(stale) - len(postings)
    if not postings and not missing:
        return "Todos los puntajes ya son de tu hoja de vida actual."
    profile = apply_preferences(stored.profile, stored.preferences)
    done = 0
    try:
        for start in range(0, len(postings), RESCORE_CHUNK):
            result = rank_fn({"profile": profile, "jobs": postings[start : start + RESCORE_CHUNK]})
            done += sum(tracker.rescore(r, current) for r in result.get("ranked_jobs", []))
    except Exception as exc:  # noqa: BLE001 - show the reason, keep what was already re-scored
        return f"Se re-puntuaron {done} ofertas y luego falló: {exc}"
    msg = f"✅ {done} ofertas re-puntuadas con tu hoja de vida actual."
    if missing:
        msg += f" {missing} se guardaron con una versión anterior y no se pueden re-puntuar: búscalas de nuevo."
    return msg


def read_pack(pack_dir: str) -> tuple[str, str]:
    """(cover letter, notes) of a saved pack, or empty strings if it is gone."""
    folder = (ROOT / pack_dir).resolve()
    if not pack_dir or ROOT not in folder.parents:  # never read outside the project
        return "", ""

    def read(name: str) -> str:
        path = folder / name
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    return read("carta.txt"), read("LEEME.txt")


# --- HTML pieces ----------------------------------------------------------------


def _chips(items: list[str], kind: str, limit: int = 6) -> str:
    icon = "✓ " if kind == "match" else ""
    shown = "".join(f'<span class="js-chip js-chip-{kind}">{icon}{escape(s)}</span>' for s in items[:limit])
    return f'<div class="js-chips">{shown}</div>' if shown else ""


def _fit_tier(score: int) -> str:
    return "js-fit-high" if score >= 80 else "js-fit-mid" if score >= 60 else "js-fit-low"


def job_card_html(app: dict, extra: str = "") -> str:
    """One saved job as a card (same look as the search results)."""
    score = int(app["fit_score"])
    url = safe_url(app["url"])
    title = escape(app["title"])
    title_html = (
        f'<a class="js-job-title" href="{escape(url)}" target="_blank" rel="noopener noreferrer">{title}</a>'
        if url
        else f'<span class="js-job-title">{title}</span>'
    )
    status = f'<span class="js-status-pill js-st-{app["status"]}">{escape(_LABEL.get(app["status"], app["status"]))}</span>'
    return (
        '<div class="js-job js-job-static"><div class="js-job-head"><div>'
        f"{title_html}"
        f'<div class="js-job-meta">{escape(app["company"])} · {escape(app["location"] or "—")}{status}</div></div>'
        f'<div class="js-fit-ring {_fit_tier(score)}" style="--val:{score}" role="img" aria-label="Encaje {score} de 100">'
        f'<span class="js-fit-num">{score}</span></div></div>'
        f"{extra}"
        f'<p class="js-job-why">{escape(app["fit_explanation"])}</p>'
        f"{_chips(app['matched_skills'], 'match')}{_chips(app['gaps'], 'gap', 4)}"
        "</div>"
    )


def stats_html(tracker: Tracker | None = None) -> str:
    """Counters + the last automatic search, at the top of Mis ofertas."""
    tracker = tracker or _tracker()
    stats = tracker.stats()
    by = stats["by_status"]
    rate = f"{stats['response_rate']}%" if stats["response_rate"] is not None else "—"
    tiles = [
        ("Guardadas", stats["total"]),
        ("Listas para aplicar", by["preparada"]),
        ("Aplicadas", stats["applied_total"]),
        ("Entrevistas", by["entrevista"]),
        ("Respuestas", rate),
    ]
    tiles_html = "".join(f'<div class="js-tile"><b>{escape(str(v))}</b><span>{escape(k)}</span></div>' for k, v in tiles)
    last = stats["last_run"]
    if last is None:
        run = '<div class="js-run">Aún no hay búsquedas automáticas. Pulsa <b>Buscar ofertas nuevas ahora</b>.</div>'
    elif not last["ok"]:
        run = (
            f'<div class="js-run js-run-fail">⚠ La última búsqueda falló o vino vacía ({escape(last["at"][:16])}). '
            f"{escape(last['message'] or '')}</div>"
        )
    else:
        run = (
            f'<div class="js-run">Última búsqueda: {escape(last["at"][:16].replace("T", " "))} · '
            f"{last['fetched']} revisadas · {last['new_jobs']} nuevas · {last['prepared']} con CV y carta</div>"
        )
    return f'<div class="js-tiles">{tiles_html}</div>{run}'


def empty_html(icon: str, title: str, text: str) -> str:
    return f'<div class="js-empty js-empty-card"><div class="js-empty-icon">{icon}</div><b>{escape(title)}</b><div>{escape(text)}</div></div>'


def section_html(title: str, count: int, hint: str = "") -> str:
    hint_html = f'<span class="js-section-hint">{escape(hint)}</span>' if hint else ""
    return f'<p class="js-section-label">{escape(title)} <span class="js-count">{count}</span>{hint_html}</p>'


# --- Gradio wiring --------------------------------------------------------------------


def _open_js(url: str) -> str:
    """Client-side: open the posting in a new tab, then pass the refresh counter through."""
    return f"(r) => {{ window.open({json.dumps(url)}, '_blank', 'noopener'); return r; }}"


def build_tracker_tabs(tabs: gr.Tabs, refresh: gr.State, run_daily_fn) -> None:
    """Add the Mis ofertas and Seguimiento tabs to the current Blocks.

    ``refresh`` is a counter: every action bumps it and both tabs re-render from
    the database, so what you see is always what is saved.
    """
    bump = lambda r: (r or 0) + 1  # noqa: E731

    with gr.Tab("💼 Mis ofertas", id=TAB_OFFERS):
        with gr.Row(elem_classes=["js-nav"]):
            to_search = gr.Button("← Buscar más ofertas", variant="secondary", size="sm")
            run_now = gr.Button("🔄 Buscar ofertas nuevas ahora", variant="primary", size="sm")
            to_follow = gr.Button("Seguimiento →", variant="secondary", size="sm")
        run_status = gr.HTML()

        @gr.render(inputs=[refresh])
        def _offers(_r):
            tracker = _tracker()
            gr.HTML(stats_html(tracker))
            apps = tracker.all()
            current_cv = cv_fingerprint()
            n_stale = len([a for a in apps if stale_score(a, current_cv)])
            if n_stale:
                gr.HTML(
                    f'<div class="js-stale">⚠ {n_stale} ofertas tienen el puntaje de otra hoja de vida. '
                    "Re-puntúalas para ver qué tan bien encajan con la actual.</div>"
                )
                rescore_btn = gr.Button("🔄 Re-puntuar con mi hoja de vida actual", variant="primary", size="sm")
                rescore_btn.click(
                    lambda r: (f'<div class="js-run">{escape(rescore_saved())}</div>', bump(r)),
                    inputs=[refresh],
                    outputs=[run_status, refresh],
                )
            ready = [a for a in apps if a["status"] == "preparada"]
            fresh = [a for a in apps if a["status"] == "nueva"][:15]
            gr.HTML(section_html("Listas para aplicar", len(ready), "CV y carta ya preparados: revísalos y aplica"))
            if not ready:
                gr.HTML(empty_html("📄", "Nada listo todavía", "Cuando el agente prepare CV y carta de una oferta buena, aparece aquí."))
            for app in ready:
                _job_with_actions(app, refresh, show_pack=True, current_cv=current_cv)
            gr.HTML(section_html("Encontradas", len(fresh), "aún sin CV ni carta"))
            if not fresh and not ready:
                gr.HTML(empty_html("🔎", "Todavía no tienes ofertas guardadas", "Busca en la pestaña Buscar y pulsa «Guardar en Mis ofertas», o usa «Buscar ofertas nuevas ahora»."))
            elif not fresh:
                gr.HTML(empty_html("✨", "Sin ofertas nuevas", "Las nuevas que encuentre la búsqueda aparecerán aquí."))
            for app in fresh:
                _job_with_actions(app, refresh, show_pack=False, current_cv=current_cv)

    with gr.Tab("⏰ Seguimiento", id=TAB_FOLLOWUP):
        with gr.Row(elem_classes=["js-nav"]):
            back_offers = gr.Button("← Mis ofertas", variant="secondary", size="sm")

        @gr.render(inputs=[refresh])
        def _followup(_r):
            tracker = _tracker()
            due = tracker.followups(FOLLOWUP_DAYS)
            due_ids = {a["job_id"] for a in due}
            process = [a for a in tracker.all() if a["status"] in IN_PROCESS and a["job_id"] not in due_ids]
            gr.HTML(section_html("Para hacer seguimiento", len(due), f"aplicadas hace {FOLLOWUP_DAYS}+ días sin respuesta"))
            if not due:
                gr.HTML(empty_html("✅", "Nada pendiente", f"Te avisamos aquí cuando una postulación lleve {FOLLOWUP_DAYS} días sin respuesta."))
            for app in due:
                linkedin = escape(linkedin_recruiter_url(app["company"]))
                extra = (
                    f'<div class="js-wait">⏰ Sin respuesta hace {app["days_waiting"]} días</div>'
                    '<div class="js-tip">💡 ¿No sabes a quién escribirle? '
                    f'<a href="{linkedin}" target="_blank" rel="noopener noreferrer">Busca al reclutador de '
                    f"{escape(app['company'])} en LinkedIn ↗</a> y envíale el correo o un mensaje corto.</div>"
                )
                gr.HTML(job_card_html(app, extra))
                with gr.Row(elem_classes=["js-actions"]):
                    draft = gr.Button("✉️ Crear borrador en Gmail", variant="primary", size="sm")
                    done = gr.Button("Ya hice seguimiento", variant="secondary", size="sm")
                    status = gr.Dropdown(choices=[(_LABEL[s], s) for s in STATUSES], value=app["status"], label="Estado", scale=2)
                gr.HTML('<div class="js-tip">✉️ El botón guarda este correo como <b>borrador en tu Gmail</b> (tu cuenta de Google). La app nunca lo envía: lo revisas y lo envías tú.</div>')
                draft_note = gr.HTML()
                subject, body = followup_text(app["job_id"])
                with gr.Accordion("Ver el texto del correo (el mismo que irá a tu borrador de Gmail)", open=False):
                    gr.HTML(f'<div class="js-card js-letter"><b>{escape(subject)}</b>\n\n{escape(body)}</div>')
                draft.click(lambda j=app["job_id"]: draft_followup(j), outputs=[draft_note])
                done.click(lambda r, j=app["job_id"]: (mark_followed_up(j), bump(r))[1], inputs=[refresh], outputs=[refresh])
                status.input(lambda s, r, j=app["job_id"]: (change_status(j, s), bump(r))[1], inputs=[status, refresh], outputs=[refresh])
            gr.HTML(section_html("En proceso", len(process), "cambia el estado cuando te respondan"))
            if not process:
                gr.HTML(empty_html("📬", "Aún no has aplicado", "Cuando pulses «Aplicar» en Mis ofertas, la oferta pasa aquí."))
            for app in process:
                gr.HTML(job_card_html(app))
                with gr.Row(elem_classes=["js-actions"]):
                    status = gr.Dropdown(choices=[(_LABEL[s], s) for s in STATUSES], value=app["status"], label="Estado", scale=2)
                status.input(lambda s, r, j=app["job_id"]: (change_status(j, s), bump(r))[1], inputs=[status, refresh], outputs=[refresh])

    to_search.click(lambda: gr.Tabs(selected=TAB_SEARCH), outputs=[tabs])
    to_follow.click(lambda: gr.Tabs(selected=TAB_FOLLOWUP), outputs=[tabs])
    back_offers.click(lambda: gr.Tabs(selected=TAB_OFFERS), outputs=[tabs])
    run_now.click(run_daily_fn, inputs=[refresh], outputs=[run_status, refresh])


def _job_with_actions(app: dict, refresh: gr.State, *, show_pack: bool, current_cv: str = "") -> None:
    """A job card plus its buttons: Aplicar ↗ (opens the ad and records it), Descartar, Ver CV y carta."""
    bump = lambda r: (r or 0) + 1  # noqa: E731
    gr.HTML(job_card_html(app, STALE_NOTE if stale_score(app, current_cv) else ""))
    url = safe_url(app["url"])
    with gr.Row(elem_classes=["js-actions"]):
        apply_btn = gr.Button("Aplicar ↗" if url else "Marcar como aplicada", variant="primary", size="sm")
        discard_btn = gr.Button("Descartar", variant="secondary", size="sm")
    apply_btn.click(
        lambda r, j=app["job_id"]: (apply_job(j), bump(r))[1],
        inputs=[refresh],
        outputs=[refresh],
        js=_open_js(url) if url else None,
    )
    discard_btn.click(lambda r, j=app["job_id"]: (discard_job(j), bump(r))[1], inputs=[refresh], outputs=[refresh])
    if show_pack and app.get("pack_dir"):
        letter, notes = read_pack(app["pack_dir"])
        with gr.Accordion("Ver CV y carta", open=False):
            if notes:
                gr.HTML(f'<div class="js-honesty"><b>Antes de enviar</b> — {escape(notes)}</div>')
            gr.HTML(f'<div class="js-card js-letter">{escape(letter or "La carta no está en la carpeta del paquete.")}</div>')
            gr.HTML(f'<p class="js-muted js-small">Archivos (CV y carta): <code>{escape(app["pack_dir"])}</code></p>')
