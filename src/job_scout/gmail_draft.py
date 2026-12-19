"""Follow-up emails: written from a template, left as a DRAFT in the person's Gmail.

Decided Dec 11 2026: after 7 days without an answer the app offers a follow-up
email, saved as a Gmail draft so the person only reviews and presses Send. The
app never sends anything (``gmail.compose`` can create drafts; sending is
always the person's click inside Gmail). ``mailto:`` links were rejected.

- The text is a fixed template (no LLM call, no cost, no invented facts), in
  Spanish or English to match the job posting.
- Gmail access is the official Gmail API with OAuth (no Claude connector):
  the installer person puts the OAuth client file at
  ``data/candidate/gmail/credentials.json`` (git-ignored); the first draft
  opens Google's consent page once and the token is kept next to it.
- Without that file nothing breaks: the app shows the email text to copy.
"""

from __future__ import annotations

import base64
import re
from email.message import EmailMessage
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/gmail.compose"]
GMAIL_DIR = Path(__file__).resolve().parents[2] / "data" / "candidate" / "gmail"
DRAFTS_URL = "https://mail.google.com/mail/u/0/#drafts"

_SPANISH_HINTS = {"de", "en", "y", "para", "con", "ingeniero", "ingeniera", "analista", "gerente", "jefe", "coordinador",
                  "coordinadora", "asistente", "técnico", "auxiliar", "proyectos", "producción", "petróleos", "operaciones"}


class GmailNotConfigured(RuntimeError):
    """The OAuth client file is missing: show the text to copy instead."""


def job_language(title: str) -> str:
    """'es' when the posting title reads as Spanish, else 'en'."""
    words = re.findall(r"[a-záéíóúñ]+", title.lower())
    return "es" if any(w in _SPANISH_HINTS for w in words) or re.search(r"[áéíóúñ]", title.lower()) else "en"


def _applied_on(app: dict, lang: str) -> str:
    raw = (app.get("last_contact") or app.get("updated_at") or "")[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        return ""
    y, m, d = raw.split("-")
    return f"{d}/{m}/{y}" if lang == "es" else f"{m}/{d}/{y}"


def followup_email(app: dict, candidate_name: str) -> tuple[str, str]:
    """(subject, body) of a polite follow-up for one applied job."""
    title, company = app["title"].strip(), app["company"].strip()
    name = (candidate_name or "").strip()
    lang = job_language(title)
    when = _applied_on(app, lang)
    if lang == "es":
        sent = f", que envié el {when}" if when else ""
        subject = f"Seguimiento a mi postulación: {title}"
        body = (
            f"Hola, equipo de {company}:\n\n"
            f"Les escribo para hacer seguimiento a mi postulación al cargo de {title}{sent}. "
            "Sigo con mucho interés en la posición y me gustaría saber en qué etapa va el proceso.\n\n"
            "Quedo pendiente de cualquier información adicional que necesiten.\n\n"
            f"Saludos cordiales,\n{name}"
        )
    else:
        sent = f", submitted on {when}" if when else ""
        subject = f"Following up on my application: {title}"
        body = (
            f"Hello {company} team,\n\n"
            f"I am writing to follow up on my application for the {title} position{sent}. "
            "I remain very interested in the role and would appreciate any update on the hiring process.\n\n"
            "Please let me know if you need any additional information.\n\n"
            f"Best regards,\n{name}"
        )
    return subject, body.rstrip()


def linkedin_recruiter_url(company: str) -> str:
    """People search on LinkedIn for the company's recruiters (a link the person opens; no automation)."""
    from urllib.parse import quote_plus

    return f"https://www.linkedin.com/search/results/people/?keywords={quote_plus(f'{company} recruiter')}"


def _gmail_service(gmail_dir: Path = GMAIL_DIR):
    """An authorized Gmail API client; the first call opens Google's consent page once."""
    creds_file, token_file = gmail_dir / "credentials.json", gmail_dir / "token.json"
    if not creds_file.exists():
        raise GmailNotConfigured(
            "Gmail todavía no está conectado en este computador. Copia el texto de abajo y pégalo en un correo nuevo."
        )
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = Credentials.from_authorized_user_file(str(token_file), SCOPES) if token_file.exists() else None
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except Exception:  # noqa: BLE001 - revoked or expired grant: ask for consent again
            creds = None
    if not creds or not creds.valid:
        creds = InstalledAppFlow.from_client_secrets_file(str(creds_file), SCOPES).run_local_server(port=0)
    token_file.write_text(creds.to_json(), encoding="utf-8")
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def create_draft(subject: str, body: str, to: str = "", service=None) -> str:
    """Save the email as a Gmail draft (never sends). Returns the draft id."""
    message = EmailMessage()
    message["Subject"] = subject
    if to:
        message["To"] = to
    message.set_content(body)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    service = service or _gmail_service()
    draft = service.users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute()
    return draft.get("id", "")
