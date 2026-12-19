"""Tracker tests: no network, no LLM, no keys."""

from datetime import UTC, datetime, timedelta

import pytest

from job_scout.graph.schemas import JobPosting, RankedJob
from job_scout.tracker.store import Tracker


def ranked(job_id="j1", score=82, title="Reservoir Engineer", company="Acme Energy", url="https://example.com/job/1"):
    job = JobPosting(job_id=job_id, title=title, company=company, location="Bogotá", url=url, source="remotive")
    return RankedJob(job=job, fit_score=score, fit_explanation="Buen encaje", matched_skills=["Petrel"], gaps=["PMP"])


@pytest.fixture
def tracker(tmp_path):
    return Tracker(tmp_path / "t.db")


def test_new_job_is_recorded_once(tracker):
    assert tracker.upsert_ranked(ranked()) is True
    assert tracker.upsert_ranked(ranked(score=90)) is False  # found again: not "new"
    apps = tracker.all()
    assert len(apps) == 1 and apps[0]["fit_score"] == 90 and apps[0]["status"] == "nueva"


def test_refind_never_resets_progress(tracker):
    tracker.upsert_ranked(ranked())
    tracker.set_status("j1", "aplicada")
    tracker.upsert_ranked(ranked(score=40))
    app = tracker.all()[0]
    assert app["status"] == "aplicada" and app["fit_score"] == 82


def test_invalid_status_or_id_is_rejected(tracker):
    tracker.upsert_ranked(ranked())
    assert tracker.set_status("j1", "hackeada") is False
    assert tracker.set_status("nope", "aplicada") is False


def test_followups_only_for_applied_and_waiting(tracker):
    tracker.upsert_ranked(ranked("a"))
    tracker.upsert_ranked(ranked("b"))
    tracker.set_status("a", "aplicada")
    assert tracker.followups(10) == []  # just applied
    future = datetime.now(UTC) + timedelta(days=11)
    due = tracker.followups(10, now=future)
    assert [d["job_id"] for d in due] == ["a"] and due[0]["days_waiting"] >= 10
    tracker.touch_contact("a")
    assert tracker.followups(10, now=datetime.now(UTC) + timedelta(days=3)) == []


def test_stats_response_rate(tracker):
    for i in range(4):
        tracker.upsert_ranked(ranked(f"j{i}"))
        tracker.set_status(f"j{i}", "aplicada")
    tracker.set_status("j0", "entrevista")
    stats = tracker.stats()
    assert stats["applied_total"] == 4 and stats["response_rate"] == 25


def test_unsafe_url_is_not_stored(tracker):
    tracker.upsert_ranked(ranked(url="javascript:alert(1)"))
    assert tracker.all()[0]["url"] == ""


def test_saved_job_card_escapes_html(tracker):
    from job_scout.tracker.ui import job_card_html

    tracker.upsert_ranked(ranked(title="<script>alert(1)</script>", company="<img src=x onerror=1>"))
    page = job_card_html(tracker.all()[0])
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page
    assert "<img src=x" not in page


def test_failed_run_is_visible_not_silent(tracker):
    from job_scout.tracker.ui import stats_html

    tracker.log_run(focus="x", fetched=0, new_jobs=0, prepared=0, ok=False, message="sin sesión de Claude")
    page = stats_html(tracker)
    assert "falló" in page and "sin sesión de Claude" in page


def test_cv_id_is_stored_and_refreshed_only_while_nueva(tracker):
    tracker.upsert_ranked(ranked(), cv_id="cv-laura")
    tracker.upsert_ranked(ranked(score=70), cv_id="cv-real")  # still nueva: re-scored with the new CV
    assert tracker.all()[0]["cv_id"] == "cv-real"
    tracker.set_status("j1", "aplicada")
    tracker.upsert_ranked(ranked(score=40), cv_id="cv-otro")  # progress is never touched
    assert tracker.all()[0]["cv_id"] == "cv-real"


def test_old_database_gets_the_cv_id_column(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE applications (job_id TEXT PRIMARY KEY, title TEXT NOT NULL, company TEXT NOT NULL,"
        " location TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', source TEXT NOT NULL DEFAULT '',"
        " fit_score INTEGER NOT NULL DEFAULT 0, fit_explanation TEXT NOT NULL DEFAULT '',"
        " matched_skills TEXT NOT NULL DEFAULT '[]', gaps TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'nueva',"
        " found_at TEXT NOT NULL, updated_at TEXT NOT NULL, last_contact TEXT NOT NULL DEFAULT '',"
        " pack_dir TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '')"
    )
    conn.execute("INSERT INTO applications (job_id, title, company, found_at, updated_at) VALUES ('old','T','C','x','x')")
    conn.commit()
    conn.close()
    t = Tracker(path)
    assert t.all()[0]["cv_id"] == ""  # old rows: unknown CV
    Tracker(path)  # opening twice must not fail
