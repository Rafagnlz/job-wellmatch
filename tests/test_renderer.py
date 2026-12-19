"""LaTeX renderer: escaping, template rendering, tectonic degradation."""

from __future__ import annotations

import shutil

import pytest

from job_scout.graph.schemas import CVContent, ExperienceEntry, TailoredBullet
from job_scout.renderer import latex_escape, render_pdf, render_tex

_HAS_TECTONIC = shutil.which("tectonic") is not None


@pytest.mark.parametrize(
    ("raw", "escaped"),
    [
        ("A & B", r"A \& B"),
        ("100%", r"100\%"),
        ("$5", r"\$5"),
        ("#1", r"\#1"),
        ("snake_case", r"snake\_case"),
        ("{braces}", r"\{braces\}"),
        ("~home", r"\textasciitilde{}home"),
        ("x^2", r"x\textasciicircum{}2"),
        ("a\\b", r"a\textbackslash{}b"),
        ("plain text", "plain text"),
    ],
)
def test_latex_escape(raw, escaped):
    assert latex_escape(raw) == escaped


def test_latex_escape_backslash_then_special_chars():
    # A backslash followed by an escapable char must not double-escape.
    assert latex_escape("\\&") == r"\textbackslash{}\&"


def _cv() -> CVContent:
    return CVContent(
        headline="ML Engineer & Data Scientist",  # deliberate LaTeX special char
        summary="Ships models with 100% test coverage.",
        experience=[
            ExperienceEntry(
                role="ML Engineer",
                company="C&A Analytics",
                dates="2020-2026",
                bullets=[TailoredBullet(text="Cut costs by 20% via smart_caching", corpus_ref="cv-bullet-001")],
            )
        ],
        skills=["Python", "SQL", "CI/CD"],
        education=["M.Sc. Computer Science, TU Munich"],
    )


def test_render_tex_escapes_user_content():
    tex = render_tex(_cv(), candidate_name="Jane & Co")
    assert r"Jane \& Co" in tex
    assert r"ML Engineer \& Data Scientist" in tex
    assert r"C\&A Analytics" in tex
    assert r"20\%" in tex
    assert r"smart\_caching" in tex
    # No unescaped specials sneak through from user values.
    assert "Jane & Co" not in tex


def test_render_tex_is_a_complete_document():
    tex = render_tex(_cv(), candidate_name="Jane")
    assert tex.strip().startswith(r"\documentclass")
    assert tex.strip().endswith(r"\end{document}")
    assert r"\begin{itemize}" in tex


def test_render_tex_handles_empty_sections():
    cv = CVContent(headline="X", summary="Y")
    tex = render_tex(cv, candidate_name="Jane")
    assert "Experience" not in tex
    assert "Skills" not in tex
    assert "Education" not in tex


def test_render_pdf_degrades_without_tectonic(tmp_path, monkeypatch):
    import job_scout.renderer as renderer_mod

    monkeypatch.setattr(renderer_mod, "tectonic_path", lambda: None)
    result = render_pdf(_cv(), "Jane", tmp_path)
    assert result.tex_path.exists()
    # No LaTeX on a normal PC: Word + PDF are still written in pure Python.
    assert result.docx_path is not None and result.docx_path.exists()
    assert result.pdf_path is not None and result.pdf_path.read_bytes()[:5] == b"%PDF-"
    assert result.message == ""


def test_cv_files_speak_the_cv_language(tmp_path):
    from docx import Document

    from job_scout.cv_document import cv_language, write_docx, write_pdf
    from job_scout.graph.schemas import CVContent, ExperienceEntry, TailoredBullet

    cv = CVContent(
        headline="Ingeniera de petróleos con 7 años de experiencia",
        summary="Ingeniera de producción con experiencia en campos de crudo pesado y en análisis de fallas.",
        experience=[
            ExperienceEntry(
                role="Ingeniera de producción",
                company="Orinoquía Petróleo",
                dates="2019–2024",
                bullets=[TailoredBullet(text="Redujo las fallas de bombas en un 20 % — análisis de causa raíz", corpus_ref="e1")],
            )
        ],
        skills=["Petrel", "Power BI"],
        education=["Ingeniería de Petróleos, Universidad de América"],
    )
    assert cv_language(cv) == "es" and cv_language(_cv()) == "en"
    text = "\n".join(p.text for p in Document(str(write_docx(cv, "Laura Ñúñez", tmp_path / "cv.docx"))).paragraphs)
    assert "EXPERIENCIA" in text and "Laura Ñúñez" in text and "Petrel · Power BI" in text
    assert write_pdf(cv, "Laura Ñúñez", tmp_path / "cv.pdf").stat().st_size > 1000


def test_pdf_falls_back_to_core_font_without_windows_fonts(tmp_path, monkeypatch):
    import job_scout.cv_document as cvd

    monkeypatch.setattr(cvd, "_FONT_DIR", tmp_path / "no-fonts")
    assert cvd.write_pdf(_cv(), "Jane — Ñ “Doe”", tmp_path / "cv.pdf").read_bytes()[:5] == b"%PDF-"


@pytest.mark.compile
@pytest.mark.skipif(not _HAS_TECTONIC, reason="tectonic binary not installed")
def test_render_pdf_compiles_with_tectonic(tmp_path):
    result = render_pdf(_cv(), "Jane & Co", tmp_path)
    assert result.pdf_path is not None
    assert result.pdf_path.exists()
    assert result.pdf_path.stat().st_size > 1000


def test_contact_line_is_copied_from_the_cv_not_invented():
    from job_scout.cv_document import contact_line

    text = "Laura Ospina\nlaura.ospina@correo.co | +57 310 555 1234 | linkedin.com/in/laura-ospina/\nCampo X 2019-2024"
    assert contact_line(text) == "laura.ospina@correo.co · +57 310 555 1234 · linkedin.com/in/laura-ospina"
    assert contact_line("Experiencia 2019-2024, 35 pozos") == ""  # dates and counts are not phones


def test_render_uses_the_saved_cv_contact(tmp_path, sample_profile):
    from docx import Document

    from job_scout import candidate_store

    candidate_store.save_candidate(sample_profile, "Jane Doe\njane@doe.dev  (601) 555-0199")
    result = render_pdf(_cv(), "Jane", tmp_path)
    text = "\n".join(p.text for p in Document(str(result.docx_path)).paragraphs)
    assert "jane@doe.dev · (601) 555-0199" in text
