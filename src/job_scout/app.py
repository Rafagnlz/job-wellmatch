"""Gradio UI for Job WellMatch: one app, three tabs, all in Spanish.

- Buscar: the four-step wizard. (1) drop your resume, (2) review the extracted
  profile and choose where to search (the human decides locations and remote,
  not the model), (3) find jobs, ranked as cards with a fit gauge, matched-skill
  chips and honest gaps, (4) tailor an application for one job: cover letter +
  reworded CV, every claim checked against the resume. Results and packs can be
  saved into Mis ofertas with one click.
- Mis ofertas and Seguimiento: the daily tracker (``job_scout.tracker.ui``),
  with Aplicar, Descartar and status changes.

Look: warm sand paper with a faint wash, a display serif (Fraunces) for names,
petroleum blue as the brand colour and amber as the accent.
"""

from __future__ import annotations

import tempfile
from html import escape
from pathlib import Path
from uuid import uuid4

import gradio as gr

from job_scout import candidate_store
from job_scout.graph.schemas import Profile, RankedJob
from job_scout.profile import extract_profile
from job_scout.renderer import render_pdf
from job_scout.runner import RunResult, TailorResult, stream_search, stream_tailor
from job_scout.tools.cv_reader import CVReadError, extract_cv_text
from job_scout.config import get_settings
from job_scout.tracing import opik_url, register_prompts
from job_scout.tracker import ui as tracker_ui

CAPTION = "Prepara tus postulaciones. Nunca envía nada por ti."

_SENIORITY = {"junior": "Junior", "mid": "Semi-senior", "senior": "Senior", "lead": "Líder", "unknown": "Nivel sin definir"}

INTRO_HTML = """
<p class="js-lead">Sube tu hoja de vida y Job WellMatch busca ofertas que de verdad encajan contigo,
ordenadas por encaje y con las brechas dichas con honestidad.</p>
<ol class="js-steps">
  <li><span class="js-num">1</span><div><b>Sube tu hoja de vida</b> en PDF aquí abajo.</div></li>
  <li><span class="js-num">2</span><div>La <b>leemos</b> y te mostramos tus habilidades, experiencia y ciudades.</div></li>
  <li><span class="js-num">3</span><div>Pulsa <b>Buscar ofertas</b> y verás las vacantes ordenadas por encaje.</div></li>
</ol>
"""

# Brand palette: petroleum blue (trust, the industry) with an amber accent (energy, the flame).
_PETROLEO = gr.themes.Color(
    c50="#EEF6F6", c100="#D3E9E9", c200="#A8D2D2", c300="#74B4B5", c400="#3F9093", c500="#1D7276",
    c600="#145C60", c700="#114B4F", c800="#0F3D41", c900="#0C3236", c950="#061D20", name="petroleo",
)  # fmt: skip

THEME = gr.themes.Soft(
    primary_hue=_PETROLEO,
    secondary_hue=gr.themes.colors.amber,
    neutral_hue=gr.themes.colors.stone,
    font=(gr.themes.GoogleFont("Public Sans"), "ui-sans-serif", "system-ui", "sans-serif"),
    radius_size=gr.themes.sizes.radius_md,
).set(
    body_background_fill="#F7F4EE",
    body_background_fill_dark="#0F1517",
    block_background_fill="#FFFFFF",
    block_background_fill_dark="#172124",
    button_primary_background_fill="linear-gradient(180deg, #1D7276, #145C60)",
    button_primary_background_fill_hover="linear-gradient(180deg, #145C60, #0F3D41)",
    button_primary_text_color="#FFFFFF",
    button_secondary_background_fill="#FFFFFF",
    button_secondary_background_fill_hover="#FFF7EA",
    button_secondary_border_color="#E6C48E",
    button_secondary_text_color="#7A4A0C",
    button_large_radius="12px",
    button_small_radius="10px",
)

# Always light. Gradio follows the computer's dark mode, which turned the app black
# on Rafa's PC; this design is meant light, so every "_dark" value copies its light twin.
for _name, _value in list(vars(THEME).items()):
    if not _name.startswith("_") and not _name.endswith("_dark") and hasattr(THEME, f"{_name}_dark"):
        setattr(THEME, f"{_name}_dark", _value)

# Fine tiled grain, kept as a constant so the CSS block stays within line length.
_GRAIN = "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='140' height='140'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)' opacity='0.5'/%3E%3C/svg%3E\")"  # noqa: E501

CSS = """
@import url('https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,400;9..144,500;9..144,600;9..144,700&family=Public+Sans:wght@400;500;600&family=IBM+Plex+Mono:wght@500;600&display=swap');

:root {
  --js-accent: #145C60;
  --js-accent-bright: #1D7276;
  --js-ring-track: rgba(20,19,17,0.08);
  --js-amber: #D9831F;
}
.js-dark-off {
  --js-ring-track: rgba(255,255,255,0.10);
}

/* --- Atmospheric background: faint petroleum + amber wash over warm sand --- */
.gradio-container {
  max-width: 920px !important;
  margin: 0 auto !important;
  position: relative;
}
body::before {
  content: "";
  position: fixed; inset: 0; z-index: 0; pointer-events: none;
  background:
    radial-gradient(60% 45% at 12% 4%, rgba(29,114,118,0.10), transparent 70%),
    radial-gradient(55% 45% at 92% 8%, rgba(180,83,9,0.07), transparent 72%);
}
.js-dark-off body::before {
  background:
    radial-gradient(60% 45% at 12% 4%, rgba(29,114,118,0.14), transparent 70%),
    radial-gradient(55% 45% at 92% 8%, rgba(180,83,9,0.10), transparent 72%);
}
/* fine grain */
body::after {
  content: "";
  position: fixed; inset: 0; z-index: 0; pointer-events: none; opacity: 0.35;
  background-image: __GRAIN__;
}
.js-dark-off body::after { opacity: 0.5; mix-blend-mode: screen; }
.gradio-container > * { position: relative; z-index: 1; }

/* --- Header --- */
#js-header { text-align: center; padding: 22px 0 4px; }
#js-header .js-mark {
  display: inline-flex; align-items: center; justify-content: center; gap: 10px;
}
#js-header .js-mark svg { width: 30px; height: 30px; color: var(--js-accent); }
#js-header .js-support {
  max-width: 640px; margin: 10px auto 0; padding: 8px 14px; border-radius: 10px; text-align: left;
  background: #FFF4E3; border: 1px solid #E9C48F; color: #6B4A12; font-size: 0.8rem; line-height: 1.35;
}
#js-header .js-support code { background: rgba(0,0,0,.06); padding: 0 4px; border-radius: 4px; }
#js-header .js-mark svg.js-drop { width: 24px; height: 24px; color: #D9831F; margin-left: 2px; }
#js-header h1 {
  font-family: 'Fraunces', Georgia, serif; font-weight: 600;
  font-size: 2.85rem; letter-spacing: -0.025em; margin: 0; line-height: 1.02;
}
#js-header .js-tag {
  display: inline-block; margin-top: 13px; font-size: 0.76rem; letter-spacing: 0.01em;
  color: var(--body-text-color-subdued);
  border: 1px solid var(--border-color-primary); border-radius: 999px; padding: 4px 14px;
  background: color-mix(in srgb, var(--block-background-fill) 55%, transparent);
  backdrop-filter: blur(4px);
}

/* --- Stepper --- */
.js-stepper {
  list-style: none; display: flex; align-items: center; justify-content: center;
  gap: 0; margin: 20px auto 6px; padding: 0; max-width: 420px;
}
.js-step { display: flex; align-items: center; gap: 9px; font-size: 0.82rem; }
.js-step-dot {
  width: 26px; height: 26px; border-radius: 50%; flex: none;
  display: grid; place-items: center; font-size: 0.78rem; font-weight: 700;
  font-family: 'IBM Plex Mono', monospace;
  border: 1.5px solid var(--border-color-primary); color: var(--body-text-color-subdued);
  background: var(--block-background-fill); transition: all .2s ease;
}
.js-step-label { color: var(--body-text-color-subdued); font-weight: 500; white-space: nowrap; }
.js-step::after {
  content: ""; width: 34px; height: 1.5px; margin: 0 12px;
  background: var(--border-color-primary); border-radius: 2px;
}
.js-step:last-child::after { display: none; }
.js-step-active .js-step-dot {
  border-color: var(--js-accent); color: #fff; background: var(--js-accent);
  box-shadow: 0 0 0 4px rgba(20,92,96,0.14);
}
.js-step-active .js-step-label { color: var(--body-text-color); font-weight: 600; }
.js-step-done .js-step-dot {
  border-color: var(--js-accent); color: var(--js-accent);
  background: rgba(20,92,96,0.12);
}

/* --- Intro --- */
.js-lead { text-align: center; font-size: 1.05rem; line-height: 1.55; color: var(--body-text-color-subdued);
  margin: 14px auto 4px; max-width: 480px; }
.js-steps { list-style: none; padding: 0; margin: 18px auto 8px; max-width: 470px; }
.js-steps li { display: flex; gap: 13px; align-items: flex-start; padding: 9px 0; font-size: 0.95rem; line-height: 1.45; }
.js-steps .js-num { flex: none; width: 26px; height: 26px; border-radius: 50%;
  background: rgba(20,92,96,0.12); color: var(--js-accent); font-weight: 700; font-size: 0.82rem;
  font-family: 'IBM Plex Mono', monospace; margin-top: 1px;
  display: flex; align-items: center; justify-content: center; }

.js-section-label { font-size: 0.76rem; font-weight: 600; letter-spacing: 0.08em;
  text-transform: uppercase; color: var(--body-text-color-subdued); margin: 4px 0 10px 2px; }
.js-muted { color: var(--body-text-color-subdued); }

/* --- Dropzone polish --- */
.js-drop { border: 1.5px dashed var(--border-color-primary) !important;
  border-radius: 16px !important; background: color-mix(in srgb, var(--block-background-fill) 70%, transparent) !important;
  transition: border-color .2s ease, background .2s ease; }
.js-drop:hover { border-color: var(--js-accent) !important; }

/* --- Cards --- */
.js-card { background: var(--block-background-fill); border: 1px solid var(--border-color-primary);
  border-radius: 16px; padding: 20px 22px; box-shadow: 0 1px 2px rgba(20,19,17,0.03); }
.js-profile-name { font-family: 'Fraunces', serif; font-size: 1.5rem; font-weight: 600; margin: 0; letter-spacing: -0.01em; }
.js-profile-sub { color: var(--body-text-color-subdued); font-size: 0.92rem; margin: 3px 0 14px; }
.js-profile-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin: 4px 0 14px;
  border-top: 1px solid var(--border-color-primary); padding-top: 14px; }
.js-stat .js-stat-val { font-family: 'IBM Plex Mono', monospace; font-size: 1.15rem; font-weight: 600; line-height: 1; }
.js-stat .js-stat-key { font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.05em;
  color: var(--body-text-color-subdued); margin-top: 5px; }
.js-profile-row { font-size: 0.9rem; margin: 3px 0; }
.js-profile-row b { font-weight: 600; }
.js-pill { display: inline-block; font-size: 0.75rem; padding: 3px 11px; border-radius: 999px;
  background: rgba(20,92,96,0.10); color: var(--js-accent); margin: 5px 5px 0 0; }

/* --- Job cards --- */
.js-jobs { display: flex; flex-direction: column; gap: 12px; }
.js-job { border: 1px solid var(--border-color-primary); border-radius: 14px;
  padding: 17px 19px; background: var(--block-background-fill);
  box-shadow: 0 1px 2px rgba(20,19,17,0.03);
  transition: box-shadow .18s ease, transform .18s ease, border-color .18s ease;
  opacity: 0; transform: translateY(8px); animation: js-rise .4s ease forwards; }
.js-job:hover { box-shadow: 0 12px 30px rgba(20,19,17,0.09); transform: translateY(-2px);
  border-color: color-mix(in srgb, var(--js-accent) 40%, var(--border-color-primary)); }
@keyframes js-rise { to { opacity: 1; transform: none; } }

.js-job-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; }
.js-job-title { font-weight: 600; font-size: 1.06rem; text-decoration: none; color: var(--body-text-color);
  line-height: 1.3; }
.js-job-title:hover { color: var(--js-accent); }
.js-job-meta { font-size: 0.85rem; color: var(--body-text-color-subdued); margin-top: 4px;
  display: flex; align-items: center; flex-wrap: wrap; gap: 7px; }
.js-remote, .js-source { font-size: 0.66rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em;
  border-radius: 5px; padding: 2px 7px; line-height: 1.5; }
.js-remote { color: var(--js-accent); border: 1px solid rgba(20,92,96,0.35); }
.js-source { color: var(--body-text-color-subdued); border: 1px solid var(--border-color-primary); }
.js-job-why { font-size: 0.92rem; line-height: 1.55; margin: 12px 0 0; }

/* chips */
.js-chips { margin-top: 11px; display: flex; flex-wrap: wrap; gap: 6px; }
.js-chip { display: inline-flex; align-items: center; gap: 4px; font-size: 0.75rem;
  padding: 3px 10px; border-radius: 999px; line-height: 1.5; }
.js-chip-match { background: rgba(20,92,96,0.11); color: var(--js-accent); }
.js-chip-gap { background: rgba(100,116,139,0.13); color: var(--body-text-color-subdued); }

/* --- Fit gauge --- */
.js-fit-ring { --size: 56px; width: var(--size); height: var(--size); flex: none;
  border-radius: 50%; display: grid; place-items: center; position: relative;
  background: conic-gradient(var(--ring) calc(var(--val) * 1%), var(--js-ring-track) 0); }
.js-fit-ring::before { content: ""; position: absolute; inset: 5px; border-radius: 50%;
  background: var(--block-background-fill); }
.js-fit-num { position: relative; font-family: 'IBM Plex Mono', monospace; font-weight: 600;
  font-size: 1.05rem; color: var(--tier-fg); }
.js-fit-high { --ring: var(--js-accent-bright); --tier-fg: #145C60; }
.js-fit-mid  { --ring: #D97706; --tier-fg: #B45309; }
.js-fit-low  { --ring: #94A3B8; --tier-fg: #64748B; }
.js-dark-off .js-fit-high { --tier-fg: #5FC7C7; }
.js-dark-off .js-fit-mid  { --tier-fg: #FBBF24; }
.js-dark-off .js-fit-low  { --tier-fg: #94A3B8; }

/* --- States --- */
.js-empty { text-align: center; padding: 40px 20px; color: var(--body-text-color-subdued); }
.js-empty .js-empty-icon { font-size: 1.8rem; opacity: 0.8; margin-bottom: 8px; }
.js-status { font-size: 0.86rem; color: var(--body-text-color-subdued); text-align: center; min-height: 18px; }
.js-status-err { color: #B45309; }
.js-spin { display: inline-block; width: 13px; height: 13px; margin-right: 8px; vertical-align: -1px;
  border: 2px solid rgba(20,92,96,0.25); border-top-color: var(--js-accent); border-radius: 50%;
  animation: js-rotate .7s linear infinite; }
@keyframes js-rotate { to { transform: rotate(360deg); } }

/* --- Footer --- */
.js-footer { text-align: center; font-size: 0.82rem; color: var(--body-text-color-subdued);
  border-top: 1px solid var(--border-color-primary); margin-top: 20px; padding-top: 15px; }
.js-footer .js-meta-mono { font-family: 'IBM Plex Mono', monospace; }
.js-footer a { color: var(--js-accent); text-decoration: none; }
.js-footer a:hover { text-decoration: underline; }

/* --- Tailor pack (Phase 2) --- */
.js-pack { display: flex; flex-direction: column; gap: 14px; }
.js-letter { white-space: pre-wrap; font-size: 0.93rem; line-height: 1.6; }
.js-cvprev-role { font-weight: 600; margin: 10px 0 2px; }
.js-cvprev-dates { color: var(--body-text-color-subdued); font-size: 0.85rem; font-weight: 400; }
.js-cvprev ul { margin: 4px 0 0; padding-left: 1.2em; }
.js-cvprev li { font-size: 0.9rem; line-height: 1.5; margin: 3px 0; }
.js-ref { font-family: 'IBM Plex Mono', monospace; font-size: 0.66rem; color: var(--js-accent);
  background: rgba(20,92,96,0.09); border-radius: 5px; padding: 1px 6px; margin-left: 6px;
  vertical-align: 1px; white-space: nowrap; }
.js-honesty { border-left: 3px solid #D97706; background: rgba(217,119,6,0.07);
  border-radius: 0 12px 12px 0; padding: 12px 16px; font-size: 0.9rem; line-height: 1.55; }
.js-honesty b { color: #B45309; }
.js-fab-ok { border: 1px solid rgba(20,92,96,0.35); background: rgba(20,92,96,0.06);
  border-radius: 12px; padding: 11px 16px; font-size: 0.88rem; color: var(--js-accent); }
.js-fab-warn { border: 1px solid rgba(217,119,6,0.45); background: rgba(217,119,6,0.07);
  border-radius: 12px; padding: 12px 16px; font-size: 0.88rem; }
.js-fab-warn b { color: #B45309; }
.js-fab-warn ul { margin: 8px 0 0; padding-left: 1.2em; }
.js-fab-warn li { margin: 4px 0; line-height: 1.5; }
.js-fab-warn .js-fab-reason { color: var(--body-text-color-subdued); font-size: 0.8rem; }

/* --- Tabs: the app's navigation --- */
#js-tabs > .tab-wrapper, #js-tabs .tab-container { justify-content: center; }
#js-tabs .tab-container > button {
  font-size: 0.98rem; font-weight: 600; padding: 11px 20px; border-radius: 12px 12px 0 0;
  color: var(--body-text-color-subdued); transition: color .15s ease, background .15s ease; }
#js-tabs button[role="tab"]:hover { color: var(--js-accent); background: rgba(20,92,96,0.06); }
#js-tabs button[role="tab"].selected, #js-tabs button[role="tab"][aria-selected="true"] {
  color: var(--js-accent); box-shadow: inset 0 -3px 0 var(--js-amber); }

/* --- Buttons that feel pressable --- */
button.primary, button.secondary { transition: transform .12s ease, box-shadow .15s ease, filter .15s ease !important; }
button.primary:hover, button.secondary:hover { transform: translateY(-1px); box-shadow: 0 6px 16px rgba(12,50,54,0.16) !important; }
button.primary:active, button.secondary:active { transform: translateY(1px) scale(0.99); box-shadow: none !important; }
button:disabled { opacity: .55; cursor: not-allowed; transform: none !important; }

/* --- Navigation rows and per-job actions --- */
.js-nav { gap: 10px !important; margin: 6px 0 10px !important; }
.js-addrow { align-items: center !important; }
.js-nav button { flex: 1 1 0 !important; }
.js-actions { margin: -4px 0 14px !important; gap: 8px !important; align-items: end; }
.js-actions button { max-width: 230px; }

/* --- Tracker: counters, last run, statuses --- */
.js-tiles { display: grid; grid-template-columns: repeat(5, 1fr); gap: 10px; margin: 4px 0 10px; }
.js-tile { background: var(--block-background-fill); border: 1px solid var(--border-color-primary); border-radius: 14px;
  padding: 12px 10px; text-align: center; }
.js-tile b { display: block; font-family: 'IBM Plex Mono', monospace; font-size: 1.45rem; color: var(--js-accent); line-height: 1.1; }
.js-tile span { font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--body-text-color-subdued); }
.js-run { font-size: 0.86rem; color: var(--body-text-color-subdued); background: rgba(20,92,96,0.06);
  border-radius: 10px; padding: 9px 14px; margin-bottom: 12px; }
.js-run-fail { background: rgba(217,119,6,0.10); color: #92400E; }
.js-count { display: inline-block; min-width: 22px; text-align: center; background: var(--js-amber); color: #fff;
  border-radius: 999px; font-size: 0.7rem; padding: 1px 7px; margin-left: 6px; letter-spacing: 0; }
.js-section-hint { text-transform: none; letter-spacing: 0; font-weight: 400; margin-left: 8px; font-size: 0.8rem; }
.js-status-pill { font-size: 0.66rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em;
  border-radius: 999px; padding: 2px 9px; background: rgba(100,116,139,0.14); color: #475569; }
.js-st-preparada { background: rgba(20,92,96,0.12); color: var(--js-accent); }
.js-st-aplicada { background: rgba(217,119,6,0.14); color: #92400E; }
.js-st-entrevista, .js-st-oferta { background: rgba(22,163,74,0.14); color: #166534; }
.js-st-rechazada, .js-st-descartada { background: rgba(100,116,139,0.14); color: #64748B; }
.js-wait { font-size: 0.85rem; font-weight: 600; color: #92400E; margin-top: 8px; }
.js-tip { font-size: 0.82rem; margin-top: 6px; color: var(--body-text-color-subdued); }
.js-tip a { color: var(--js-accent); font-weight: 600; }
.js-stale { font-size: 0.82rem; color: #92400E; background: rgba(217,119,6,0.10); border-radius: 10px;
  padding: 6px 10px; margin-top: 8px; }
.js-job-static { opacity: 1; transform: none; animation: none; margin-bottom: 8px; }
.js-empty-card { border: 1.5px dashed var(--border-color-primary); border-radius: 16px; padding: 26px 20px; margin-bottom: 14px; }
.js-empty-card b { display: block; color: var(--body-text-color); margin-bottom: 4px; }
.js-small { font-size: 0.8rem; }
.js-saved { text-align: center; font-size: 0.9rem; color: var(--js-accent); background: rgba(20,92,96,0.07);
  border-radius: 10px; padding: 9px 14px; }

/* --- Strip the Gradio chrome: pages float directly on the paper --- */
footer { display: none !important; }
.js-page { background: transparent !important; border: none !important; box-shadow: none !important; }
.js-page > .styler, .js-page .form { background: transparent !important; border: none !important; box-shadow: none !important; }

/* accessibility: visible focus */
a:focus-visible, button:focus-visible, .js-job-title:focus-visible {
  outline: 2px solid var(--js-accent); outline-offset: 2px; border-radius: 4px; }

@media (max-width: 520px) {
  #js-header h1 { font-size: 2.3rem; }
  .js-step-label { display: none; }
  .js-step::after { width: 22px; margin: 0 8px; }
  .js-profile-grid { grid-template-columns: repeat(3, 1fr); gap: 8px; }
  .js-tiles { grid-template-columns: repeat(3, 1fr); }
  /* Gradio measures a hidden copy of the tab bar to decide overflow: size both copies alike */
  #js-tabs .tab-container > button { padding: 8px 6px; font-size: 0.8rem; min-width: 0; }
  .js-step::after { width: 14px; margin: 0 6px; }
}
@media (prefers-reduced-motion: reduce) {
  .js-job { animation: none; opacity: 1; transform: none; }
  .js-spin { animation: none; }
}
""".replace("__GRAIN__", _GRAIN)

# Oil-drop mark for the wordmark, with an amber highlight.
_MARK = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    # A barrel: the Job WellMatch mark (well = oil well; match = the fit score).
    '<path d="M7 3h10c1.2 2.8 1.8 5.8 1.8 9s-.6 6.2-1.8 9H7c-1.2-2.8-1.8-5.8-1.8-9S5.8 5.8 7 3z" '
    'fill="currentColor" fill-opacity="0.12"/>'
    '<path d="M5.7 8.2h12.6M5.7 15.8h12.6" stroke="#D9831F"/></svg>'
)

# A drop of oil, amber: sits after the name, next to the barrel.
_DROP = (
    '<svg class="js-drop" viewBox="0 0 24 24" aria-hidden="true">'
    '<path d="M12 2.5c3.4 4.4 5.6 7.5 5.6 10.7a5.6 5.6 0 0 1-11.2 0c0-3.2 2.2-6.3 5.6-10.7z" fill="#E08A1E"/>'
    '<path d="M9.6 14.2a2.6 2.6 0 0 0 2 2.5" fill="none" stroke="#fff" stroke-opacity="0.7" '
    'stroke-width="1.4" stroke-linecap="round"/></svg>'
)


def _stepper(active: int) -> str:
    """Render the 4-step progress indicator with ``active`` (1-4) highlighted."""
    labels = ("Hoja de vida", "Perfil", "Ofertas", "Postulación")
    items = []
    for i, label in enumerate(labels, 1):
        state = "done" if i < active else "active" if i == active else "todo"
        mark = "✓" if state == "done" else str(i)
        items.append(
            f'<li class="js-step js-step-{state}">'
            f'<span class="js-step-dot">{mark}</span>'
            f'<span class="js-step-label">{label}</span></li>'
        )
    return f'<ol class="js-stepper">{"".join(items)}</ol>'


def _loading_html(text: str) -> str:
    """Centered spinner with a message."""
    return f'<div class="js-empty"><div class="js-empty-icon"><span class="js-spin"></span></div><div>{escape(text)}</div></div>'


def _chips(items: list[str], kind: str, limit: int) -> str:
    """Render a row of matched-skill or gap chips."""
    icon = "✓ " if kind == "match" else ""
    shown = "".join(f'<span class="js-chip js-chip-{kind}">{icon}{escape(s)}</span>' for s in items[:limit])
    return f'<div class="js-chips">{shown}</div>' if shown else ""


def _profile_html(profile: Profile | None) -> str:
    """Render the extracted profile as a card."""
    if profile is None:
        return '<div class="js-card js-muted">No pudimos leer un perfil en esa hoja de vida.</div>'
    skills = "".join(f'<span class="js-pill">{escape(s)}</span>' for s in profile.skills) or "—"
    years = f"{profile.years_experience:g}" if profile.years_experience else "—"
    languages = escape(", ".join(profile.languages) or "—")
    return (
        '<div class="js-card">'
        f'<p class="js-profile-name">{escape(profile.name or "Candidata")}</p>'
        f'<p class="js-profile-sub">{escape(_SENIORITY.get(profile.seniority, profile.seniority))} · '
        f"{escape(', '.join(profile.primary_roles) or '—')}</p>"
        '<div class="js-profile-grid">'
        f'<div class="js-stat"><div class="js-stat-val">{years}</div><div class="js-stat-key">Años de exp.</div></div>'
        f'<div class="js-stat"><div class="js-stat-val">{"Sí" if profile.remote_ok else "No"}</div>'
        '<div class="js-stat-key">Remoto</div></div>'
        f'<div class="js-stat"><div class="js-stat-val">{len(profile.skills)}</div><div class="js-stat-key">Habilidades</div></div>'
        "</div>"
        f'<p class="js-profile-row"><b>Ciudades</b> &nbsp;{escape(", ".join(profile.locations) or "—")}</p>'
        f'<p class="js-profile-row"><b>Idiomas</b> &nbsp;{languages}</p>'
        f'<div style="margin-top:12px">{skills}</div>'
        "</div>"
    )


def _fit_class(score: int) -> str:
    """Return the CSS tier class for a fit score."""
    if score >= 80:
        return "js-fit-high"
    if score >= 60:
        return "js-fit-mid"
    return "js-fit-low"


def _fit_ring(score: int) -> str:
    """Render the fit score as a conic-gradient gauge."""
    return (
        f'<div class="js-fit-ring {_fit_class(score)}" style="--val:{score}" '
        f'role="img" aria-label="Encaje {score} de 100">'
        f'<span class="js-fit-num">{score}</span></div>'
    )


def _job_card(ranked: RankedJob, index: int) -> str:
    """Render one ranked job as a card with a conic fit gauge and skill chips."""
    job = ranked.job
    title = escape(job.title)
    if job.url:
        title_html = f'<a class="js-job-title" href="{escape(job.url)}" target="_blank" rel="noopener">{title}</a>'
    else:
        title_html = f'<span class="js-job-title">{title}</span>'
    remote = '<span class="js-remote">Remoto</span>' if job.remote else ""
    source = f'<span class="js-source">{escape(job.source)}</span>'
    matched = _chips(ranked.matched_skills, "match", 6)
    gaps = _chips(ranked.gaps, "gap", 4)
    delay = f"animation-delay:{min(index, 8) * 55}ms"
    return (
        f'<div class="js-job" style="{delay}">'
        '<div class="js-job-head">'
        f"<div>{title_html}"
        f'<div class="js-job-meta">{escape(job.company)} · {escape(job.location)}{remote}{source}</div></div>'
        f"{_fit_ring(ranked.fit_score)}"
        "</div>"
        f'<p class="js-job-why">{escape(ranked.fit_explanation)}</p>'
        f"{matched}{gaps}"
        "</div>"
    )


def _results_html(result: RunResult) -> str:
    """Render the ranked jobs as cards, or an empty state."""
    if not result.ranked_jobs:
        return (
            '<div class="js-empty"><div class="js-empty-icon">🔍</div>'
            "<div><b>No encontramos ofertas que encajen.</b><br>Prueba con más ciudades o roles, o vuelve más tarde: cada día salen ofertas nuevas.</div></div>"
        )
    cards = "".join(_job_card(r, i) for i, r in enumerate(result.ranked_jobs))
    return f'<div class="js-jobs">{cards}</div>'


def _opik_link(url: str = "") -> str:
    """The "ver trazas en Opik" link, only when Opik tracing is really on (a person with no Opik account gets no dead link).

    In support mode the dashboard belongs to the owner, so the user gets no link either.
    """
    settings = get_settings()
    if not settings.has_opik or settings.support_mode:
        return ""
    return f'<a href="{url or opik_url()}" target="_blank" rel="noopener">ver trazas en Opik ↗</a>'


def _trace_hint(link: str) -> str:
    """Sentence pointing at the Opik trace for a failed run; empty when Opik is off."""
    return f". La traza tiene el detalle · {link}" if link else "."


def _support_html() -> str:
    """Visible notice when this install sends its runs to the owner (informed consent, never silent)."""
    settings = get_settings()
    if not (settings.support_mode and settings.has_opik):
        return ""
    return (
        '<div class="js-support">ℹ️ <b>Modo soporte activo.</b> Quien te instaló este programa puede ver tus búsquedas '
        "y los textos que se envían al modelo, incluidos tu hoja de vida y las ofertas, para ayudarte si algo falla. "
        "Para apagarlo, pon <code>OPIK_ENABLED=false</code> en el archivo <code>.env</code> y reinicia la app.</div>"
    )


def _footer_html(result: RunResult) -> str:
    """Render the run footer: cost, latency, job source, and the Opik link."""
    link = _opik_link(result.opik_url)
    if result.failed:
        body = f"⚠ La búsqueda falló: {escape(result.error_message)}{_trace_hint(link)}"
    else:
        sources = escape(", ".join(result.jobs_sources) or "ninguna")
        sep = ' <span class="js-muted">·</span> '
        body = (
            f'<span class="js-meta-mono">${result.cost_usd:.4f}</span>{sep}'
            f'<span class="js-meta-mono">{result.latency_s}s</span>{sep}'
            f"fuentes: {sources}{sep if link else ''}{link}"
        )
    return f'<div class="js-footer">{body}</div>'


def _cv_preview_html(pack) -> str:
    """Render the tailored CV with each bullet's corpus_ref chip (the grounding IS the feature)."""
    cv = pack.cv
    parts = [f"<p><b>{escape(cv.headline)}</b></p>", f'<p class="js-job-why">{escape(cv.summary)}</p>']
    for entry in cv.experience:
        dates = f' <span class="js-cvprev-dates">{escape(entry.dates)}</span>' if entry.dates else ""
        parts.append(f'<p class="js-cvprev-role">{escape(entry.role)} — {escape(entry.company)}{dates}</p>')
        if entry.bullets:
            bullets = "".join(
                f"<li>{escape(b.text)}<span class='js-ref'>{escape(b.corpus_ref)}</span></li>" for b in entry.bullets
            )
            parts.append(f"<ul>{bullets}</ul>")
    if cv.skills:
        pills = "".join(f'<span class="js-pill">{escape(s)}</span>' for s in cv.skills)
        parts.append(f'<div style="margin-top:10px">{pills}</div>')
    if cv.education:
        rows = "".join(f"<li>{escape(line)}</li>" for line in cv.education)
        parts.append(f"<ul>{rows}</ul>")
    return f'<div class="js-card js-cvprev">{"".join(parts)}</div>'


def _clip(text: str, limit: int = 260) -> str:
    """Shorten a flagged sentence for display, with an ellipsis (it used to cut mid-word with no sign)."""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _fabrication_html(result: TailorResult) -> str:
    """Render the validator verdict — never hidden, whatever it says."""
    cleared = result.fabrication_report.cleared if result.fabrication_report else []
    second = (
        f"<br><span class='js-fab-reason'>{len(cleared)} de ellas se comprobaron con una segunda lectura, "
        "porque están en otro idioma que tu hoja de vida; cada una se respalda con una frase textual de tu hoja de vida.</span>"
        if cleared
        else ""
    )
    if result.fabrication_flags == 0:
        return f'<div class="js-fab-ok">✓ Cada frase de esta postulación se comprobó contra tu hoja de vida.{second}</div>'
    report = result.fabrication_report
    items = ""
    if report:
        items = "".join(
            f"<li>“{escape(_clip(f.text))}”<br><span class='js-fab-reason'>{escape(f.reason)}</span></li>" for f in report.flagged
        )
    n = result.fabrication_flags
    return (
        f'<div class="js-fab-warn"><b>⚠ {n} frase{"s" if n != 1 else ""} no se {"pudieron" if n != 1 else "pudo"} comprobar contra tu hoja de vida.</b>'
        f" Revísala{"s" if n != 1 else ""} antes de enviar.<ul>{items}</ul></div>"
    )


def _pack_html(result: TailorResult) -> str:
    """Render the application pack: cover letter, tailored CV, honesty note."""
    if result.pack is None:
        why = escape("; ".join(result.errors) or result.error_message or "error desconocido")
        return f'<div class="js-empty"><div class="js-empty-icon">⚠</div><div>No pudimos preparar esta postulación: {why}</div></div>'
    pack = result.pack
    honesty = ""
    if pack.honesty_note:
        honesty = f'<div class="js-honesty"><b>Nota de honestidad</b> — {escape(pack.honesty_note)}</div>'
    return (
        '<div class="js-pack">'
        f"{_fabrication_html(result)}"
        '<p class="js-section-label">Carta de presentación</p>'
        f'<div class="js-card js-letter">{escape(pack.cover_letter)}</div>'
        '<p class="js-section-label">Hoja de vida adaptada</p>'
        f"{_cv_preview_html(pack)}"
        f"{honesty}"
        "</div>"
    )


def _tailor_footer_html(result: TailorResult) -> str:
    """Run footer for the tailor step: cost, latency, research flag, Opik link."""
    link = _opik_link(result.opik_url)
    if result.failed:
        body = f"⚠ Falló la preparación: {escape(result.error_message)}{_trace_hint(link)}"
    else:
        sep = ' <span class="js-muted">·</span> '
        research = "con investigación de la empresa" if result.research_used else "sin investigación de la empresa"
        body = (
            f'<span class="js-meta-mono">${result.cost_usd:.4f}</span>{sep}'
            f'<span class="js-meta-mono">{result.latency_s}s</span>{sep}'
            f"{research}{sep if link else ''}{link}"
        )
    return f'<div class="js-footer">{body}</div>'


def _status(text: str, error: bool = False) -> str:
    """Render a status line on the start page."""
    cls = "js-status js-status-err" if error else "js-status"
    return f'<div class="{cls}">{escape(text)}</div>'


def _pack_downloads(result: TailorResult, profile: Profile | None) -> tuple[dict, dict, str]:
    """Footer + download-button updates for a finished tailoring run."""
    hidden = gr.update(visible=False)
    footer = _tailor_footer_html(result)
    pdf_btn, word_btn = hidden, hidden
    if result.pack is not None:
        name = (profile.name if profile else None) or "Candidata"
        render = render_pdf(result.pack.cv, name, Path(tempfile.mkdtemp(prefix="job_scout_render_")))
        if render.docx_path is not None:
            word_btn = gr.update(value=str(render.docx_path), visible=True)
        if render.pdf_path is not None:
            pdf_btn = gr.update(value=str(render.pdf_path), visible=True)
        if render.message:
            footer = f'<div class="js-footer">{escape(render.message)}</div>{footer}'
    return pdf_btn, word_btn, footer


REMOTE_CHOICE = "Remoto (desde cualquier lugar)"


def _selection_to_prefs(selection: list[str]) -> dict:
    """The chooser's ticked boxes as a preferences dict."""
    return {"locations": [s for s in selection if s != REMOTE_CHOICE], "remote": REMOTE_CHOICE in selection}


_apply_preferences = candidate_store.apply_preferences  # shared with the daily run


def _preference_selection(profile: Profile, preferences: dict | None) -> tuple[list[str], list[str]]:
    """(choices, selected) for the chooser — stored preferences win, else the extraction's suggestion."""
    if preferences:
        locations = [loc for loc in (preferences.get("locations") or []) if loc]
        remote = bool(preferences.get("remote"))
    else:
        locations, remote = list(profile.locations), bool(profile.remote_ok)
    choices = [*dict.fromkeys([*profile.locations, *locations]), REMOTE_CHOICE]
    return choices, [*locations, *([REMOTE_CHOICE] if remote else [])]


def on_prefs_change(selection: list[str], profile: Profile | None, cv_text: str, thread_id: str) -> None:
    """Persist the chooser's state."""
    if profile is None:
        return
    prefs = _selection_to_prefs(selection)
    candidate_store.save_candidate(profile, cv_text, prefs)


def on_add_location(new_location: str, choices: list[str], selection: list[str], profile, cv_text, thread_id):
    """Add a typed location to the chooser, ticked, and persist.

    Outputs: (loc_choices_state, loc_group, loc_new_textbox).
    """
    location = (new_location or "").strip()
    if not location or location in choices:
        return choices, gr.update(), ""
    choices = [*choices[:-1], location, REMOTE_CHOICE] if choices else [location, REMOTE_CHOICE]
    selection = [*selection, location]
    on_prefs_change(selection, profile, cv_text, thread_id)  # programmatic updates don't fire .change
    return choices, gr.update(choices=choices, value=selection), ""


def _on_load(thread_id: str):
    """Restore a saved candidate.

    With a stored candidate the app opens on step 2 — profile shown, chooser
    restored, Find jobs ready — and no LLM call happens
    (the extraction was paid for when the CV was first uploaded). Jobs are NOT
    restored: results go stale, so every session fetches fresh.
    Outputs: (page_start, page_profile, profile_html, cv_text_state,
    profile_state, loc_choices_state, loc_group).
    """
    stored = candidate_store.load_candidate()
    if stored is None:
        return (gr.update(), gr.update(), gr.update(), gr.update(), gr.update(), gr.update(), gr.update())
    choices, selected = _preference_selection(stored.profile, stored.preferences)
    note = (
        '<p class="js-muted" style="text-align:center;font-size:0.8rem;margin-top:10px">'
        "Recuperado de tu última sesión. «Empezar de nuevo» lo olvida.</p>"
    )
    return (
        gr.update(visible=False),
        gr.update(visible=True),
        _profile_html(stored.profile) + note,
        stored.cv_text,
        stored.profile,
        choices,
        gr.update(choices=choices, value=selected),
    )


def on_upload(file_path: str | None, thread_id: str):
    """Step 1 → 2: read the resume, extract the profile, and reveal the profile page.

    The chooser is seeded with the extraction's locations/remote as a ticked
    SUGGESTION — the human confirms or edits before any search runs.
    Outputs: (page_start, page_profile, profile_html, cv_text_state,
    start_status, profile_state, loc_choices_state, loc_group).
    """
    stay = gr.update(visible=True), gr.update(visible=False)
    go = gr.update(visible=False), gr.update(visible=True)
    no = gr.update()

    if not file_path:
        yield (*stay, gr.update(), "", _status("Sube tu hoja de vida en PDF.", error=True), None, no, no)
        return
    try:
        cv_text = extract_cv_text(file_path)
    except CVReadError as exc:
        yield (*stay, gr.update(), "", _status(f"No pudimos leer ese PDF: {exc}", error=True), None, no, no)
        return

    yield (*go, _loading_html("Leyendo tu hoja de vida… (unos 10 segundos)"), cv_text, "", gr.update(), no, no)
    try:
        profile = extract_profile(cv_text, thread_id=thread_id, tags=["phase-2", "ui", "extract"])
    except Exception as exc:  # noqa: BLE001 - show a friendly error and return to start
        msg = f"No pudimos leer tu perfil: {exc}"
        if "api_key" in str(exc).lower() or "credentials" in str(exc).lower():
            msg += " Revisa la configuración de la IA en .env (LLM_PROVIDER y su llave o tu sesión de Claude)."
        yield (*stay, gr.update(), "", _status(msg, error=True), None, no, no)
        return
    choices, selected = _preference_selection(profile, None)
    candidate_store.save_candidate(profile, cv_text, _selection_to_prefs(selected))
    yield (*go, _profile_html(profile), cv_text, "", profile, choices, gr.update(choices=choices, value=selected))


def on_find(cv_text: str, profile: Profile | None, thread_id: str, loc_selection: list[str]):
    """Step 2 → 3: run the job-finding graph for the chosen locations and stream results.

    The search runs on the EFFECTIVE profile — extraction overridden by the
    chooser's ticked locations/remote — so the model builds its query around
    where the human actually wants to work, not where it guessed.
    Outputs: (page_profile, page_results, results_html, footer_html, job_select).
    """
    go = gr.update(visible=False), gr.update(visible=True)
    if profile is None:
        yield (gr.update(visible=True), gr.update(visible=False), gr.update(), "", gr.update())
        return

    prefs = _selection_to_prefs(loc_selection or [])
    effective = _apply_preferences(profile, prefs)
    candidate_store.save_candidate(profile, cv_text, prefs)

    yield (*go, _loading_html("Buscando ofertas… (menos de un minuto)"), "", gr.update())
    result = RunResult()
    for kind, payload in stream_search(effective, cv_text=cv_text, thread_id=thread_id, tags=["phase-2", "ui"]):
        if kind == "status":
            yield (*go, _loading_html(str(payload)), "", gr.update())
        elif kind == "result":
            result = payload  # type: ignore[assignment]

    choices = [(f"{r.job.title} — {r.job.company} (encaje {r.fit_score})", r.job.job_id) for r in result.ranked_jobs]
    select = gr.update(choices=choices, value=None, visible=bool(choices))
    yield (*go, _results_html(result), _footer_html(result), select)


def on_zip(zip_path: str | None) -> str | None:
    """Store the optional LinkedIn export path in session state (path only, never traced)."""
    return zip_path


def on_tailor(selected_job_id: str | None, thread_id: str, linkedin_zip: str | None, profile: Profile | None):
    """Step 3 → 4: tailor an application for the selected job on the SAME thread.

    Only ``selected_job_id`` (+ optional LinkedIn export path) is passed to the
    graph — profile, ranked jobs and CV text come from the thread's checkpoint.
    Outputs: (page_results, page_tailor, tailor_html, tailor_footer, pdf_btn, word_btn).
    """
    stay = gr.update(visible=True), gr.update(visible=False)
    go = gr.update(visible=False), gr.update(visible=True)
    hidden = gr.update(visible=False)
    if not selected_job_id:
        gr.Warning("Primero elige una oferta de la lista.")
        yield (*stay, gr.update(), gr.update(), hidden, hidden)
        return

    yield (*go, _loading_html("Escribiendo tu carta y adaptando tu hoja de vida… (unos 30 segundos)"), "", hidden, hidden)
    result = TailorResult()
    stream = stream_tailor(
        thread_id=thread_id,
        selected_job_id=selected_job_id,
        tags=["phase-2", "ui", "tailor"],
        linkedin_zip_path=linkedin_zip,
    )
    for kind, payload in stream:
        if kind == "status":
            yield (*go, _loading_html(str(payload)), "", hidden, hidden)
        elif kind == "result":
            result = payload  # type: ignore[assignment]

    pdf_btn, word_btn, footer = _pack_downloads(result, profile)
    yield (*go, _pack_html(result), footer, pdf_btn, word_btn)


def reset():
    """Return to step 1, clear the wizard, start a FRESH thread, forget the candidate.

    A new thread_id matters now that the checkpointer is shared: reusing the
    old thread for a different resume would mix two candidates' state. The
    persisted candidate is cleared too — "start over" is the explicit way to
    switch resumes, whereas an app restart keeps you.

    Outputs: (page_start, page_profile, page_results, page_tailor, cv_file,
    cv_text_state, start_status, results_html, footer_html, thread_id,
    linkedin_zip_state, job_select, tailor_out, tailor_footer, pdf_btn, word_btn,
    loc_choices_state, loc_group).
    """
    new_thread_id = str(uuid4())
    candidate_store.clear_candidate()
    return (
        gr.update(visible=True),
        gr.update(visible=False),
        gr.update(visible=False),
        gr.update(visible=False),
        None,
        "",
        "",
        "",
        "",
        new_thread_id,
        None,
        gr.update(choices=[], value=None),
        "",
        "",
        gr.update(visible=False),
        gr.update(visible=False),
        [],
        gr.update(choices=[], value=[]),
    )


def _thread_values(thread_id: str) -> dict:
    """The search/tailor state saved on this session's thread (ranked jobs, the pack...)."""
    from job_scout.graph.graph import get_compiled_graph

    return get_compiled_graph().get_state({"configurable": {"thread_id": thread_id}}).values


def _saved(text: str) -> str:
    return f'<div class="js-saved">{escape(text)}</div>'


def on_save_results(thread_id: str, refresh: int):
    """Buscar → Mis ofertas: keep this search's ranked jobs in the tracker.

    Outputs: (save_note_html, refresh).
    """
    ranked = _thread_values(thread_id).get("ranked_jobs") or []
    if not ranked:
        return _saved("No hay resultados para guardar todavía."), refresh
    new = tracker_ui.save_ranked(ranked)
    old = len(ranked) - new
    detail = f" ({old} ya estaban guardadas)" if old else ""
    return _saved(f"💾 Listo: {new} ofertas nuevas en Mis ofertas{detail}."), (refresh or 0) + 1


def on_save_pack(thread_id: str, profile: Profile | None, refresh: int):
    """Postulación → Mis ofertas: save the tailored CV + letter as a ready-to-apply job.

    Uses the same ``save_pack`` as the daily run, so the pack lands in
    ``data/packs/`` exactly like an automatic one. Outputs: (save_note_html, refresh).
    """
    from types import SimpleNamespace

    from job_scout.tracker.daily import save_pack

    values = _thread_values(thread_id)
    job_id, pack = values.get("selected_job_id"), values.get("tailoring")
    ranked = next((r for r in values.get("ranked_jobs") or [] if r.job.job_id == job_id), None)
    if pack is None or ranked is None:
        return _saved("Primero prepara una postulación."), refresh
    tracker = tracker_ui._tracker()
    tracker.upsert_ranked(ranked, candidate_store.cv_fingerprint())
    result = SimpleNamespace(pack=pack, fabrication_flags=values.get("fabrication_flags", 0))
    name = (profile.name if profile else None) or "Candidata"
    save_pack(tracker, result, job_id=job_id, title=ranked.job.title, company=ranked.job.company, candidate_name=name)
    return _saved(f"💾 Guardada en Mis ofertas → «Listas para aplicar»: {ranked.job.title}."), (refresh or 0) + 1


def on_run_daily(refresh: int):
    """Mis ofertas: run the automatic search now (same as the 7:30 scheduled task).

    Outputs: (run_status_html, refresh).
    """
    from job_scout.tracker.daily import run_daily

    yield _loading_html("Buscando y preparando tus mejores ofertas… puede tardar de 1 a 3 minutos."), refresh
    try:
        summary = run_daily(tracker=tracker_ui._tracker())
    except Exception as exc:  # noqa: BLE001 - shown to the person, never a crash
        yield _saved(f"⚠ La búsqueda falló: {exc}"), (refresh or 0) + 1
        return
    if not summary.get("ok"):
        text = f"⚠ La búsqueda no trajo resultados: {summary.get('message') or 'sin detalle'}"
    else:
        text = (
            f"✓ Búsqueda lista: {summary['fetched']} revisadas · {summary['new']} nuevas · "
            f"{summary['prepared']} con CV y carta."
        )
    yield _saved(text), (refresh or 0) + 1


def build_app() -> gr.Blocks:
    """Build the app: header + three tabs (Buscar, Mis ofertas, Seguimiento)."""
    register_prompts()

    with gr.Blocks(title="Job WellMatch") as demo:
        thread_id = gr.State(lambda: str(uuid4()))
        cv_text_state = gr.State("")
        profile_state = gr.State(None)
        linkedin_zip_state = gr.State(None)
        refresh = gr.State(0)  # bumped by every tracker change; Mis ofertas and Seguimiento re-render from it

        gr.HTML(
            f'<div id="js-header"><div class="js-mark">{_MARK}<h1>Job WellMatch</h1>{_DROP}</div>'
            f'<div><span class="js-tag">{CAPTION}</span></div>{_support_html()}</div>'
        )

        with gr.Tabs(selected=tracker_ui.TAB_SEARCH, elem_id="js-tabs") as tabs:
            with gr.Tab("🔎 Buscar", id=tracker_ui.TAB_SEARCH):
                with gr.Group(visible=True, elem_classes=["js-page"]) as page_start:
                    gr.HTML(_stepper(1))
                    gr.HTML(INTRO_HTML)
                    cv_file = gr.File(label="", file_types=[".pdf"], type="filepath", height=150, elem_classes=["js-drop"])
                    start_status = gr.HTML('<div class="js-status"></div>')

                with gr.Group(visible=False, elem_classes=["js-page"]) as page_profile:
                    gr.HTML(_stepper(2))
                    gr.HTML('<p class="js-section-label">Tu perfil</p>')
                    profile_out = gr.HTML()
                    gr.HTML('<p class="js-section-label" style="margin-top:14px">¿Dónde quieres buscar?</p>')
                    gr.HTML(
                        '<p class="js-muted" style="font-size:0.86rem">Las casillas salen de tu hoja de vida: son una '
                        "sugerencia, no una decisión. Marca dónde quieres trabajar de verdad y agrega lo que falte.</p>"
                    )
                    loc_group = gr.CheckboxGroup(label="", show_label=False, choices=[], value=[], interactive=True)
                    with gr.Row(elem_classes=["js-addrow"]):
                        loc_new = gr.Textbox(label="", show_label=False, placeholder="Agregar otra ciudad…", scale=4)
                        loc_add = gr.Button("Agregar", size="sm", scale=0)
                    find_btn = gr.Button("🔎 Buscar ofertas", variant="primary", size="lg")
                    with gr.Accordion("Agregar tu exportación de LinkedIn (opcional)", open=False):
                        gr.HTML(
                            '<p class="js-muted" style="font-size:0.86rem">Solo se usa para enriquecer la postulación. '
                            "LinkedIn → Configuración → «Obtener una copia de tus datos». El ZIP se queda en tu "
                            "computador y nunca se adjunta a las trazas.</p>"
                        )
                        linkedin_file = gr.File(label="", file_types=[".zip"], type="filepath", height=90)
                    with gr.Row(elem_classes=["js-nav"]):
                        change_btn = gr.Button("Subir otra hoja de vida", variant="secondary")
                        offers_from_profile = gr.Button("💼 Ver mis ofertas guardadas →", variant="secondary")

                with gr.Group(visible=False, elem_classes=["js-page"]) as page_results:
                    gr.HTML(_stepper(3))
                    gr.HTML('<p class="js-section-label">Ofertas ordenadas por encaje</p>')
                    results_out = gr.HTML()
                    footer_out = gr.HTML()
                    with gr.Row(elem_classes=["js-nav"]):
                        save_results_btn = gr.Button("💾 Guardar en Mis ofertas", variant="secondary")
                        offers_from_results = gr.Button("💼 Ir a Mis ofertas →", variant="secondary")
                    save_results_note = gr.HTML()
                    gr.HTML('<p class="js-section-label" style="margin-top:14px">Preparar una postulación</p>')
                    job_select = gr.Dropdown(label="", choices=[], value=None, visible=False, interactive=True)
                    tailor_btn = gr.Button("✍️ Preparar carta y hoja de vida", variant="primary")
                    restart_btn = gr.Button("Empezar de nuevo", variant="secondary")

                with gr.Group(visible=False, elem_classes=["js-page"]) as page_tailor:
                    gr.HTML(_stepper(4))
                    gr.HTML('<p class="js-section-label">Tu postulación</p>')
                    tailor_out = gr.HTML()
                    with gr.Row():
                        pdf_btn = gr.DownloadButton("Descargar hoja de vida (PDF)", visible=False, variant="primary")
                        word_btn = gr.DownloadButton("Descargar en Word (para editar)", visible=False, variant="secondary")
                    tailor_footer = gr.HTML()
                    with gr.Row(elem_classes=["js-nav"]):
                        save_pack_btn = gr.Button("💾 Guardar CV y carta en Mis ofertas", variant="primary")
                        offers_from_tailor = gr.Button("💼 Ir a Mis ofertas →", variant="secondary")
                    save_pack_note = gr.HTML()
                    with gr.Row(elem_classes=["js-nav"]):
                        back_btn = gr.Button("← Volver a las ofertas", variant="secondary")
                        restart_btn2 = gr.Button("Empezar de nuevo", variant="secondary")

            tracker_ui.build_tracker_tabs(tabs, refresh, on_run_daily)

        to_offers = lambda: gr.Tabs(selected=tracker_ui.TAB_OFFERS)  # noqa: E731
        for button in (offers_from_profile, offers_from_results, offers_from_tailor):
            button.click(to_offers, outputs=[tabs])
        save_results_btn.click(on_save_results, inputs=[thread_id, refresh], outputs=[save_results_note, refresh])
        save_pack_btn.click(on_save_pack, inputs=[thread_id, profile_state, refresh], outputs=[save_pack_note, refresh])

        loc_choices_state = gr.State([])
        cv_file.upload(
            on_upload,
            inputs=[cv_file, thread_id],
            outputs=[
                page_start,
                page_profile,
                profile_out,
                cv_text_state,
                start_status,
                profile_state,
                loc_choices_state,
                loc_group,
            ],
        )
        linkedin_file.change(on_zip, inputs=[linkedin_file], outputs=[linkedin_zip_state])
        loc_group.input(on_prefs_change, inputs=[loc_group, profile_state, cv_text_state, thread_id])
        loc_add.click(
            on_add_location,
            inputs=[loc_new, loc_choices_state, loc_group, profile_state, cv_text_state, thread_id],
            outputs=[loc_choices_state, loc_group, loc_new],
        )
        loc_new.submit(
            on_add_location,
            inputs=[loc_new, loc_choices_state, loc_group, profile_state, cv_text_state, thread_id],
            outputs=[loc_choices_state, loc_group, loc_new],
        )
        find_btn.click(
            on_find,
            inputs=[cv_text_state, profile_state, thread_id, loc_group],
            outputs=[page_profile, page_results, results_out, footer_out, job_select],
        ).then(lambda: "", outputs=[save_results_note])
        tailor_btn.click(
            on_tailor,
            inputs=[job_select, thread_id, linkedin_zip_state, profile_state],
            outputs=[page_results, page_tailor, tailor_out, tailor_footer, pdf_btn, word_btn],
        ).then(lambda: "", outputs=[save_pack_note])
        back_btn.click(
            lambda: (gr.update(visible=True), gr.update(visible=False)),
            outputs=[page_results, page_tailor],
        )
        reset_outputs = [
            page_start,
            page_profile,
            page_results,
            page_tailor,
            cv_file,
            cv_text_state,
            start_status,
            results_out,
            footer_out,
            thread_id,
            linkedin_zip_state,
            job_select,
            tailor_out,
            tailor_footer,
            pdf_btn,
            word_btn,
            loc_choices_state,
            loc_group,
        ]
        change_btn.click(reset, outputs=reset_outputs)
        restart_btn.click(reset, outputs=reset_outputs)
        restart_btn2.click(reset, outputs=reset_outputs)

        # Restore on page load. A load event (not a Timer): on a MOUNTED app the
        # client only opens its event connection on the first event, so a timer
        # never fires unprimed. demo.load is safe on a standalone app; it was
        # only demo.route multipage that crashed on cross-page load events.
        demo.load(
            _on_load,
            inputs=[thread_id],
            outputs=[page_start, page_profile, profile_out, cv_text_state, profile_state, loc_choices_state, loc_group],
        )

    return demo


def main() -> None:
    """Serve the app on :7860 (or the next free port; GRADIO_SERVER_PORT overrides) and open the browser.

    ``JOB_SCOUT_NO_BROWSER=1`` skips opening a browser tab (used for headless checks).
    """
    import os

    open_browser = os.environ.get("JOB_SCOUT_NO_BROWSER") != "1"
    build_app().launch(server_name="127.0.0.1", theme=THEME, css=CSS, inbrowser=open_browser)


if __name__ == "__main__":
    main()
