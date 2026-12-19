"""The one-app interface: Mis ofertas / Seguimiento actions and the Buscar → Mis ofertas bridges."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from job_scout import app
from job_scout.graph.schemas import CVContent, JobPosting, RankedJob, TailoringPack
from job_scout.tracker import daily
from job_scout.tracker import ui as tracker_ui
from job_scout.tracker.store import Tracker


def _ranked(job_id: str, score: int = 85, url: str = "https://empleo.example/oferta") -> RankedJob:
    job = JobPosting(
        job_id=job_id, title="Ingeniera de Producción", company="Orinoquía Petróleo", location="Yopal", url=url, source="cache"
    )
    return RankedJob(job=job, fit_score=score, fit_explanation="Buen encaje", matched_skills=["BES"], gaps=["Inglés técnico"])


@pytest.fixture
def tracker(tmp_path, monkeypatch):
    """A throwaway tracker for the app, and packs written under tmp_path (never the real data/)."""
    t = Tracker(tmp_path / "t.db")
    monkeypatch.setattr(tracker_ui, "_tracker", lambda: t)
    monkeypatch.setattr(tracker_ui, "ROOT", tmp_path)
    monkeypatch.setattr(daily, "ROOT", tmp_path)
    monkeypatch.setattr(daily, "PACKS_DIR", tmp_path / "data" / "packs")
    return t


def _status(tracker: Tracker, job_id: str) -> str:
    return next(a["status"] for a in tracker.all() if a["job_id"] == job_id)


def test_apply_discard_and_status_change(tracker):
    tracker_ui.save_ranked([_ranked("a"), _ranked("b")])
    assert tracker_ui.apply_job("a") and _status(tracker, "a") == "aplicada"
    assert tracker_ui.discard_job("b") and _status(tracker, "b") == "descartada"
    assert tracker_ui.change_status("a", "entrevista") and _status(tracker, "a") == "entrevista"
    assert tracker_ui.change_status("a", "inventado") is False  # only real statuses


def test_followup_records_contact(tracker):
    tracker_ui.save_ranked([_ranked("a")])
    tracker_ui.apply_job("a")
    tracker_ui.mark_followed_up("a")
    assert next(a for a in tracker.all() if a["job_id"] == "a")["last_contact"]


def test_save_ranked_counts_only_new_jobs(tracker):
    assert tracker_ui.save_ranked([_ranked("a"), _ranked("b")]) == 2
    assert tracker_ui.save_ranked([_ranked("a"), _ranked("c")]) == 1


def test_read_pack_never_leaves_the_project(tracker, tmp_path):
    pack = tmp_path / "data" / "packs" / "x"
    pack.mkdir(parents=True)
    (pack / "carta.txt").write_text("Estimado equipo", encoding="utf-8")
    assert tracker_ui.read_pack("data/packs/x")[0] == "Estimado equipo"
    assert tracker_ui.read_pack("../../Windows") == ("", "")


def test_cards_are_spanish_and_escaped():
    app_row = {
        "job_id": "a", "title": "<script>x</script>", "company": "Orinoquía", "location": "Yopal", "url": "javascript:alert(1)",
        "fit_score": 82, "fit_explanation": "Buen encaje", "matched_skills": ["BES"], "gaps": [], "status": "preparada",
    }  # fmt: skip
    html = tracker_ui.job_card_html(app_row)
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "javascript:" not in html  # unsafe links are dropped, not rendered
    assert "Lista para revisar" in html


def test_stats_show_an_empty_state_before_any_search(tracker):
    html = tracker_ui.stats_html(tracker)
    assert "Guardadas" in html and "Aún no hay búsquedas automáticas" in html


def test_save_search_results_into_mis_ofertas(tracker, monkeypatch):
    monkeypatch.setattr(app, "_thread_values", lambda thread_id: {"ranked_jobs": [_ranked("a"), _ranked("b")]})
    note, refresh = app.on_save_results("hilo", 0)
    assert "2 ofertas nuevas" in note and refresh == 1
    note, refresh = app.on_save_results("hilo", refresh)
    assert "0 ofertas nuevas" in note and "2 ya estaban" in note


def test_save_pack_lands_as_ready_to_apply(tracker, monkeypatch, sample_profile):
    pack = TailoringPack(cv=CVContent(headline="h", summary="s"), cover_letter="Estimado equipo de Orinoquía", honesty_note="Revisa el inglés.")
    values = {"selected_job_id": "a", "tailoring": pack, "ranked_jobs": [_ranked("a")], "fabrication_flags": 0}
    monkeypatch.setattr(app, "_thread_values", lambda thread_id: values)
    monkeypatch.setattr(daily, "render_pdf", lambda cv, name, out: SimpleNamespace(pdf_path=None, tex_path=out / "cv.tex"))

    note, refresh = app.on_save_pack("hilo", sample_profile, 0)

    assert "Listas para aplicar" in note and refresh == 1
    saved = tracker.all()[0]
    assert saved["status"] == "preparada"
    assert tracker_ui.read_pack(saved["pack_dir"])[0] == "Estimado equipo de Orinoquía"


def test_save_pack_without_a_pack_explains(tracker, monkeypatch, sample_profile):
    monkeypatch.setattr(app, "_thread_values", lambda thread_id: {})
    note, refresh = app.on_save_pack("hilo", sample_profile, 3)
    assert "Primero prepara una postulación" in note and refresh == 3


def test_run_daily_reports_in_spanish(monkeypatch):
    monkeypatch.setattr(daily, "run_daily", lambda tracker: {"ok": True, "fetched": 10, "new": 4, "prepared": 2, "message": ""})
    steps = list(app.on_run_daily(0))
    assert "puede tardar" in steps[0][0]
    assert "10 revisadas · 4 nuevas · 2 con CV y carta" in steps[-1][0] and steps[-1][1] == 1


def test_app_has_three_tabs_and_navigation_buttons():
    demo = app.build_app()
    config = demo.get_config_file()
    tabs = {c["props"].get("id") for c in config["components"] if c["type"] == "tabitem"}
    assert tabs == {tracker_ui.TAB_SEARCH, tracker_ui.TAB_OFFERS, tracker_ui.TAB_FOLLOWUP}
    labels = {c["props"].get("value") for c in config["components"] if c["type"] == "button"}
    for label in ("💼 Ir a Mis ofertas →", "← Buscar más ofertas", "Seguimiento →", "← Mis ofertas", "💾 Guardar en Mis ofertas"):
        assert label in labels


def test_app_is_always_light_even_if_the_computer_uses_dark_mode():
    """Rafa saw the app black: Gradio copied Windows' dark mode. Dark values must equal the light ones."""
    theme = app.THEME
    assert theme.body_background_fill_dark == theme.body_background_fill
    assert theme.block_background_fill_dark == theme.block_background_fill
    assert theme.body_text_color_dark == theme.body_text_color


def test_score_from_another_cv_is_flagged(tracker, sample_profile):
    from job_scout import candidate_store

    candidate_store.save_candidate(sample_profile, "CV de prueba de Laura")
    tracker_ui.save_ranked([_ranked("a")])
    app_row = tracker.all()[0]
    current = candidate_store.cv_fingerprint()
    assert app_row["cv_id"] == current and not tracker_ui.stale_score(app_row, current)

    candidate_store.save_candidate(sample_profile, "Otra hoja de vida, la real")
    assert tracker_ui.stale_score(app_row, candidate_store.cv_fingerprint())


def test_jobs_without_cv_record_are_not_flagged():
    assert not tracker_ui.stale_score({"cv_id": ""}, "abc123")
    assert not tracker_ui.stale_score({"cv_id": "abc123"}, "")


def test_rescore_uses_the_current_cv_and_keeps_progress(tracker, sample_profile):
    from job_scout import candidate_store

    candidate_store.save_candidate(sample_profile, "CV de prueba de Laura")
    tracker_ui.save_ranked([_ranked("a", 85), _ranked("b", 60)])
    tracker_ui.apply_job("a")
    candidate_store.save_candidate(sample_profile.model_copy(update={"locations": ["Bogotá"]}), "Hoja de vida real", {"locations": ["Yopal"], "remote": False})
    assert len(tracker_ui.stale_jobs()) == 2

    seen = {}

    def fake_rank(state):
        seen["locations"] = state["profile"].locations
        return {"ranked_jobs": [r.model_copy(update={"fit_score": 40}) for r in (_ranked(j.job_id) for j in state["jobs"])]}

    msg = tracker_ui.rescore_saved(rank_fn=fake_rank)
    assert "2 ofertas re-puntuadas" in msg and seen["locations"] == ["Yopal"]
    rows = {a["job_id"]: a for a in tracker.all()}
    assert rows["a"]["fit_score"] == 40 and rows["a"]["status"] == "aplicada"  # score fixed, progress kept
    assert tracker_ui.stale_jobs() == []
    assert "ya son de tu hoja de vida actual" in tracker_ui.rescore_saved(rank_fn=fake_rank)


def test_rescore_reports_failures_and_old_rows(tracker, sample_profile):
    from job_scout import candidate_store

    candidate_store.save_candidate(sample_profile, "CV uno")
    tracker_ui.save_ranked([_ranked("a")])
    with tracker._conn() as conn:  # a job saved before job_json existed
        conn.execute("UPDATE applications SET job_json='' WHERE job_id='a'")
    candidate_store.save_candidate(sample_profile, "CV dos")
    assert "no se pueden re-puntuar" in tracker_ui.rescore_saved(rank_fn=lambda s: {"ranked_jobs": []})

    tracker_ui.save_ranked([_ranked("b")])
    candidate_store.save_candidate(sample_profile, "CV tres")

    def boom(state):
        raise RuntimeError("sin sesión de Claude")

    assert "falló: sin sesión de Claude" in tracker_ui.rescore_saved(rank_fn=boom)


def test_followup_draft_note(tracker, sample_profile):
    from job_scout import candidate_store
    from job_scout.gmail_draft import GmailNotConfigured

    candidate_store.save_candidate(sample_profile, "cv")
    tracker_ui.save_ranked([_ranked("a")])
    subject, body = tracker_ui.followup_text("a")
    assert "Ingeniera de Producción" in subject and body.endswith(sample_profile.name)
    sent = []
    assert "Borrador listo" in tracker_ui.draft_followup("a", create=lambda s, b: sent.append((s, b)))
    assert sent == [(subject, body)]

    def not_configured(s, b):
        raise GmailNotConfigured("Gmail todavía no está conectado")

    assert "todavía no está conectado" in tracker_ui.draft_followup("a", create=not_configured)
    assert "No encontré" in tracker_ui.draft_followup("zzz")


# --- Support mode: the user is always told, never silently observed -----------


def _settings_with(monkeypatch, **env):
    from job_scout.config import get_settings

    for key in ("SUPPORT_MODE", "OPIK_API_KEY", "OPIK_ENABLED"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()


def test_support_notice_is_hidden_by_default(monkeypatch):
    from job_scout.app import _support_html

    _settings_with(monkeypatch)
    assert _support_html() == ""


def test_support_notice_needs_both_the_mode_and_a_real_connection(monkeypatch):
    from job_scout.app import _support_html

    _settings_with(monkeypatch, SUPPORT_MODE="true")  # no key: nothing is being sent, so nothing to announce
    assert _support_html() == ""


def test_support_notice_is_shown_when_traces_go_to_the_owner(monkeypatch):
    from job_scout.app import _opik_link, _support_html

    _settings_with(monkeypatch, SUPPORT_MODE="true", OPIK_API_KEY="test-key")
    html = _support_html()
    assert "Modo soporte activo" in html and "hoja de vida" in html and "OPIK_ENABLED=false" in html
    assert _opik_link() == ""  # the dashboard is the owner's: the user gets no link to it


def test_turning_opik_off_removes_the_notice(monkeypatch):
    from job_scout.app import _support_html

    _settings_with(monkeypatch, SUPPORT_MODE="true", OPIK_API_KEY="test-key", OPIK_ENABLED="false")
    assert _support_html() == ""


def test_owner_still_gets_the_link_without_support_mode(monkeypatch):
    from job_scout.app import _opik_link

    _settings_with(monkeypatch, OPIK_API_KEY="test-key")
    assert "ver trazas en Opik" in _opik_link()
