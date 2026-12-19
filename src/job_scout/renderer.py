"""Render the tailored CV: Jinja2 → LaTeX → PDF via tectonic.

The template pipes every user-derived value through the ``tex`` escape filter,
so LLM output can never inject LaTeX. Compilation uses tectonic (a single
binary, ``brew install tectonic``) — never a full texlive install.

Degradation contract: rendering must never fail a run. A Word file and a PDF
are always written in pure Python (``cv_document``), so a normal Windows PC
with no LaTeX still gets files it can open and send. When tectonic IS present,
its typeset PDF replaces the pure-Python one.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from jinja2 import Environment, PackageLoader

from job_scout.cv_document import contact_line, write_docx, write_pdf
from job_scout.graph.schemas import CVContent

_COMPILE_TIMEOUT_S = 120

OVERLEAF_HINT = "tectonic is not installed — download the .tex file and compile it on overleaf.com (New Project → Upload)."

# Order matters: backslash first, since the replacements introduce backslashes.
_TEX_REPLACEMENTS = [
    ("\\", r"\textbackslash{}"),
    ("&", r"\&"),
    ("%", r"\%"),
    ("$", r"\$"),
    ("#", r"\#"),
    ("_", r"\_"),
    ("{", r"\{"),
    ("}", r"\}"),
    ("~", r"\textasciitilde{}"),
    ("^", r"\textasciicircum{}"),
]


@dataclass
class RenderResult:
    """Outcome of one render: .tex, Word and PDF (the PDF only fails if both writers fail)."""

    tex_path: Path
    pdf_path: Path | None = None
    message: str = ""
    docx_path: Path | None = None


def latex_escape(text: str) -> str:
    """Escape LaTeX special characters in user-derived text."""
    # \textbackslash{} contains braces, which must not be re-escaped: replace
    # backslashes with a placeholder first, braces next, then resolve it.
    text = str(text).replace("\\", "\x00")
    for char, replacement in _TEX_REPLACEMENTS[1:]:
        text = text.replace(char, replacement)
    return text.replace("\x00", r"\textbackslash{}")


def _environment() -> Environment:
    """Jinja2 env with LaTeX-safe delimiters (``<< >>`` / ``<% %>``)."""
    env = Environment(
        loader=PackageLoader("job_scout", "templates"),
        variable_start_string="<<",
        variable_end_string=">>",
        block_start_string="<%",
        block_end_string="%>",
        comment_start_string="<#",
        comment_end_string="#>",
        autoescape=False,  # noqa: S701 - LaTeX, not HTML; the |tex filter escapes
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["tex"] = latex_escape
    return env


def render_tex(cv: CVContent, candidate_name: str) -> str:
    """Render the tailored CV to LaTeX source."""
    template = _environment().get_template("cv.tex.j2")
    return template.render(cv=cv, name=candidate_name)


def tectonic_path() -> str | None:
    """Absolute path of the tectonic binary, or ``None`` when not installed."""
    return shutil.which("tectonic")


def render_pdf(cv: CVContent, candidate_name: str, out_dir: Path, contact: str | None = None) -> RenderResult:
    """Write the CV as Word + PDF (+ ``.tex``); typeset with tectonic when available.

    ``contact`` defaults to the email/phone/LinkedIn found in the saved CV text.
    Never raises: every failure mode returns a ``RenderResult`` with an
    actionable ``message``.
    """
    if contact is None:
        from job_scout.candidate_store import load_candidate

        stored = load_candidate()
        contact = contact_line(stored.cv_text) if stored else ""
    out_dir.mkdir(parents=True, exist_ok=True)
    tex_path = out_dir / "tailored_cv.tex"
    tex_path.write_text(render_tex(cv, candidate_name), encoding="utf-8")
    result = _render_typeset(cv, candidate_name, tex_path)
    try:
        result.docx_path = write_docx(cv, candidate_name, out_dir / "hoja_de_vida.docx", contact)
    except Exception as exc:  # noqa: BLE001 - the CV files must never fail a run
        result.message = f"No se pudo crear el Word ({exc}). {result.message}".strip()
    if result.pdf_path is None:
        try:
            result.pdf_path = write_pdf(cv, candidate_name, out_dir / "hoja_de_vida.pdf", contact)
            result.message = ""
        except Exception as exc:  # noqa: BLE001
            result.message = f"No se pudo crear el PDF ({exc}); usa el Word. {result.message}".strip()
    return result


def _render_typeset(cv: CVContent, candidate_name: str, tex_path: Path) -> RenderResult:
    """The LaTeX path: compile ``tex_path`` with tectonic, or say why not."""
    binary = tectonic_path()
    if binary is None:
        return RenderResult(tex_path=tex_path, message=OVERLEAF_HINT)
    out_dir = tex_path.parent

    try:
        proc = subprocess.run(
            [binary, str(tex_path), "--outdir", str(out_dir)],
            capture_output=True,
            text=True,
            timeout=_COMPILE_TIMEOUT_S,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return RenderResult(tex_path=tex_path, message=f"tectonic failed to run ({exc}); {OVERLEAF_HINT}")

    pdf_path = tex_path.with_suffix(".pdf")
    if proc.returncode != 0 or not pdf_path.exists():
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
        return RenderResult(tex_path=tex_path, message="tectonic compile failed: " + " / ".join(tail))
    return RenderResult(tex_path=tex_path, pdf_path=pdf_path)
