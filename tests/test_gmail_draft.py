"""Follow-up email: template, Gmail draft (faked) and the no-Gmail fallback. No network."""

from __future__ import annotations

import base64
import email
import email.policy

import pytest

from job_scout import gmail_draft
from job_scout.gmail_draft import GmailNotConfigured, create_draft, followup_email, job_language, linkedin_recruiter_url


def _app(title="Ingeniera de Producción", company="Orinoquía Petróleo"):
    return {"title": title, "company": company, "last_contact": "2026-12-01T15:00:00+00:00", "updated_at": ""}


def test_spanish_posting_gets_a_spanish_email():
    subject, body = followup_email(_app(), "Laura Ospina")
    assert subject == "Seguimiento a mi postulación: Ingeniera de Producción"
    assert "equipo de Orinoquía Petróleo" in body and "01/12/2026" in body and body.endswith("Laura Ospina")


def test_english_posting_gets_an_english_email():
    subject, body = followup_email(_app("Customer Service Representative", "ShyftOff"), "Ana")
    assert subject.startswith("Following up") and "12/01/2026" in body and "Hello ShyftOff team" in body
    assert job_language("Reservoir Engineer") == "en" and job_language("Analista de datos") == "es"


def test_missing_date_and_name_do_not_leave_holes():
    _, body = followup_email({"title": "Analista", "company": "X", "last_contact": "", "updated_at": ""}, "")
    assert ", que envié el" not in body and "{" not in body


def test_linkedin_link_is_a_people_search():
    assert linkedin_recruiter_url("Wood & Co").startswith("https://www.linkedin.com/search/results/people/?keywords=Wood+%26+Co")


def test_without_credentials_it_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(gmail_draft, "GMAIL_DIR", tmp_path)
    with pytest.raises(GmailNotConfigured):
        gmail_draft._gmail_service(tmp_path)


def test_draft_is_created_never_sent():
    calls = {}

    class Drafts:
        def create(self, userId, body):  # noqa: N803 - Gmail API name
            calls["create"] = body
            return self

        def execute(self):
            return {"id": "d1"}

    class Users:
        def drafts(self):
            return Drafts()

        def messages(self):  # sending would go through here
            raise AssertionError("the app must never send")

    class Service:
        def users(self):
            return Users()

    assert create_draft("Asunto ñ", "Cuerpo", service=Service()) == "d1"
    raw = base64.urlsafe_b64decode(calls["create"]["message"]["raw"])
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    assert msg["Subject"] == "Asunto ñ" and msg.get_content().strip() == "Cuerpo"
