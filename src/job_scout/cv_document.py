"""The tailored CV as files a person can actually send: Word (.docx) and PDF.

The LaTeX path (``renderer.render_tex`` + tectonic) needs a compiler that a
normal Windows PC does not have, so on its own it left people with a ``.tex``
file they could not open. This module writes the same content in pure Python:

- ``write_docx``: an editable Word file (python-docx). The person can fix a
  line before sending, which matters because they sign what they send.
- ``write_pdf``: a one-column, ATS-friendly PDF (fpdf2). Uses Arial from
  Windows when present (full accents, bullets); otherwise a core font with the
  text folded to Latin-1 so it never crashes.

Section headings follow the CV's language (Spanish or English), guessed from
the text itself: a Spanish CV with "Experience" headings looks careless.
"""

from __future__ import annotations

import re
from pathlib import Path

from job_scout.graph.schemas import CVContent

_HEADINGS = {
    "es": {"summary": "Perfil", "experience": "Experiencia", "skills": "Habilidades", "education": "Educación"},
    "en": {"summary": "Summary", "experience": "Experience", "skills": "Skills", "education": "Education"},
}
_SPANISH_WORDS = {"de", "la", "el", "en", "y", "con", "para", "los", "las", "del", "por", "una", "un", "años", "experiencia"}
_ENGLISH_WORDS = {"the", "and", "of", "in", "with", "for", "to", "a", "years", "experience", "on", "at"}

_FONT_DIR = Path("C:/Windows/Fonts")


def cv_language(cv: CVContent) -> str:
    """'es' or 'en', by counting common words in the CV's own text."""
    parts = [cv.headline, cv.summary, *cv.education]
    for entry in cv.experience:
        parts.extend([entry.role, *(b.text for b in entry.bullets)])
    words = re.findall(r"[a-záéíóúñ]+", " ".join(parts).lower())
    es = sum(w in _SPANISH_WORDS for w in words)
    en = sum(w in _ENGLISH_WORDS for w in words)
    return "es" if es > en else "en"


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<![\w(])(?:\+\s?)?\(?\d[\d\s().-]{6,}\d(?![\w])")
_YEAR_RANGE = re.compile(r"(?:19|20)\d\d\s*[-–]\s*(?:19|20)\d\d")
_LINKEDIN = re.compile(r"(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/in/[\w%-]+/?", re.IGNORECASE)


def contact_line(cv_text: str) -> str:
    """Email · phone · LinkedIn copied verbatim from the person's own CV ("" if none).

    Deterministic (regex), never generated: a CV with a wrong phone number is worse
    than one without. Dates like 2019-2024 are not phones (they need 8+ digits).
    """
    parts = []
    if m := _EMAIL.search(cv_text):
        parts.append(m.group(0))
    for m in _PHONE.finditer(cv_text):
        if len(re.sub(r"\D", "", m.group(0))) >= 8 and not _YEAR_RANGE.fullmatch(m.group(0).strip()):
            parts.append(" ".join(m.group(0).split()))
            break
    if m := _LINKEDIN.search(cv_text):
        parts.append(m.group(0).rstrip("/"))
    return " · ".join(parts)


def _role_line(entry) -> str:
    return f"{entry.role} — {entry.company}" if entry.company else entry.role


# --- Word ------------------------------------------------------------------------


def write_docx(cv: CVContent, candidate_name: str, path: Path, contact: str = "") -> Path:
    """Write the CV as an editable Word document."""
    from docx import Document
    from docx.shared import Pt

    h = _HEADINGS[cv_language(cv)]
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)

    title = doc.add_paragraph()
    run = title.add_run(candidate_name)
    run.bold = True
    run.font.size = Pt(18)
    if contact:
        doc.add_paragraph(contact)
    if cv.headline:
        doc.add_paragraph().add_run(cv.headline).italic = True

    def heading(text: str) -> None:
        p = doc.add_paragraph()
        r = p.add_run(text.upper())
        r.bold = True
        r.font.size = Pt(11.5)

    if cv.summary:
        heading(h["summary"])
        doc.add_paragraph(cv.summary)
    if cv.experience:
        heading(h["experience"])
        for entry in cv.experience:
            p = doc.add_paragraph()
            p.add_run(_role_line(entry)).bold = True
            if entry.dates:
                p.add_run(f"   {entry.dates}")
            for bullet in entry.bullets:
                doc.add_paragraph(bullet.text, style="List Bullet")
    if cv.skills:
        heading(h["skills"])
        doc.add_paragraph(" · ".join(cv.skills))
    if cv.education:
        heading(h["education"])
        for line in cv.education:
            doc.add_paragraph(line, style="List Bullet")

    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


# --- PDF -------------------------------------------------------------------------


def _latin1(text: str) -> str:
    """Core PDF fonts only know Latin-1: swap the usual typographic characters, drop the rest."""
    swaps = {"—": "-", "–": "-", "•": "-", "·": "-", "“": '"', "”": '"', "‘": "'", "’": "'", "…": "..."}
    for a, b in swaps.items():
        text = text.replace(a, b)
    return text.encode("latin-1", "replace").decode("latin-1")


def write_pdf(cv: CVContent, candidate_name: str, path: Path, contact: str = "") -> Path:
    """Write the CV as a one-column PDF."""
    from fpdf import FPDF

    h = _HEADINGS[cv_language(cv)]
    pdf = FPDF(format="A4")
    pdf.set_margins(16, 16, 16)
    pdf.set_auto_page_break(auto=True, margin=16)
    regular, bold, italic = _FONT_DIR / "arial.ttf", _FONT_DIR / "arialbd.ttf", _FONT_DIR / "ariali.ttf"
    if regular.exists() and bold.exists() and italic.exists():
        pdf.add_font("Body", "", str(regular))
        pdf.add_font("Body", "B", str(bold))
        pdf.add_font("Body", "I", str(italic))
        family, clean, dot = "Body", (lambda s: s), "•"
    else:
        family, clean, dot = "Helvetica", _latin1, "-"
    pdf.add_page()
    width = pdf.epw

    def line(text: str, size: float = 10, style: str = "", gap: float = 1.2) -> None:
        pdf.set_font(family, style, size)
        pdf.multi_cell(width, size * 0.5, clean(text), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(gap)

    def heading(text: str) -> None:
        pdf.ln(2)
        line(text.upper(), 11.5, "B", 0.5)
        y = pdf.get_y()
        pdf.line(pdf.l_margin, y, pdf.l_margin + width, y)
        pdf.ln(2)

    line(candidate_name, 18, "B", 1)
    if contact:
        line(contact if dot == "•" else contact.replace(" · ", " | "), 9.5, "", 1)
    if cv.headline:
        line(cv.headline, 10.5, "I", 1)
    if cv.summary:
        heading(h["summary"])
        line(cv.summary)
    if cv.experience:
        heading(h["experience"])
        for entry in cv.experience:
            head = _role_line(entry) + (f"   ({entry.dates})" if entry.dates else "")
            line(head, 10.5, "B", 0.6)
            for bullet in entry.bullets:
                line(f"{dot} {bullet.text}", 10, "", 0.6)
            pdf.ln(1.2)
    if cv.skills:
        heading(h["skills"])
        line(" · ".join(cv.skills) if dot == "•" else " - ".join(cv.skills))
    if cv.education:
        heading(h["education"])
        for entry in cv.education:
            line(f"{dot} {entry}", 10, "", 0.6)

    path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(path))
    return path
