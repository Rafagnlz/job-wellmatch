"""The daily pipeline, with the agent faked out: checks the wiring, not the LLM."""

from types import SimpleNamespace

from job_scout.candidate_store import StoredCandidate
from job_scout.graph.schemas import CVContent, JobPosting, Profile, RankedJob, TailoringPack
from job_scout.runner import RunResult, TailorResult
from job_scout.tracker import daily
from job_scout.tracker.store import Tracker


def _ranked(job_id, score):
    job = JobPosting(
        job_id=job_id,
        title="Production Engineer",
        company=f"Co {job_id}",
        location="Remote",
        url="https://x.test/1",
        source="remotive",
    )
    return RankedJob(job=job, fit_score=score, fit_explanation="ok")


def _fake(monkeypatch, tmp_path, *, jobs, fail_search=False):
    monkeypatch.setattr(daily, "PACKS_DIR", tmp_path / "packs")
    monkeypatch.setattr(daily, "ROOT", tmp_path)
    monkeypatch.setattr(
        daily,
        "load_candidate",
        lambda: StoredCandidate(Profile(name="Laura", primary_roles=["Petroleum Engineer"]), "cv text", None),
    )
    monkeypatch.setattr(daily, "load_focus", lambda: [{"name": "principal", "roles": []}])

    def search(profile, **kw):
        res = RunResult(
            failed=fail_search, error_message="boom" if fail_search else "", ranked_jobs=jobs, n_jobs_fetched=len(jobs)
        )
        yield ("result", res)

    def tailor(**kw):
        pack = TailoringPack(cv=CVContent(headline="h", summary="s"), cover_letter="Estimada...", honesty_note="ok")
        yield ("result", TailorResult(pack=pack))

    monkeypatch.setattr(daily, "stream_search", search)
    monkeypatch.setattr(daily, "stream_tailor", tailor)
    monkeypatch.setattr(
        daily, "render_pdf", lambda cv, name, out: SimpleNamespace(tex_path=out / "x.tex", pdf_path=None, message="")
    )


def test_daily_records_and_prepares_only_the_best(monkeypatch, tmp_path):
    tracker = Tracker(tmp_path / "t.db")
    _fake(monkeypatch, tmp_path, jobs=[_ranked("a", 90), _ranked("b", 72), _ranked("c", 55), _ranked("d", 30)])
    summary = daily.run_daily(tracker=tracker, max_prepare=1)
    assert summary["ok"] and summary["new"] == 3  # 30 < floor 50 is not even recorded
    status = {a["job_id"]: a["status"] for a in tracker.all()}
    assert status == {"a": "preparada", "b": "nueva", "c": "nueva"}  # only the best one was prepared (cost cap)
    assert (tmp_path / "packs").exists()


def test_daily_second_run_does_not_duplicate(monkeypatch, tmp_path):
    tracker = Tracker(tmp_path / "t.db")
    _fake(monkeypatch, tmp_path, jobs=[_ranked("a", 90)])
    daily.run_daily(tracker=tracker)
    again = daily.run_daily(tracker=tracker)
    assert again["new"] == 0 and len(tracker.all()) == 1


def test_daily_failure_is_logged_not_silent(monkeypatch, tmp_path):
    tracker = Tracker(tmp_path / "t.db")
    _fake(monkeypatch, tmp_path, jobs=[], fail_search=True)
    summary = daily.run_daily(tracker=tracker)
    assert summary["ok"] is False
    last = tracker.stats()["last_run"]
    assert last["ok"] == 0 and "boom" in last["message"]


def test_daily_without_candidate_says_what_to_do(monkeypatch, tmp_path):
    tracker = Tracker(tmp_path / "t.db")
    monkeypatch.setattr(daily, "load_candidate", lambda: None)
    summary = daily.run_daily(tracker=tracker)
    assert summary["ok"] is False and "CV" in summary["message"]


def test_daily_searches_the_places_the_person_chose(monkeypatch, tmp_path):
    tracker = Tracker(tmp_path / "t.db")
    _fake(monkeypatch, tmp_path, jobs=[_ranked("a", 90)])
    prefs = {"locations": ["Yopal, Colombia"], "remote": True}
    profile = Profile(name="Ana", primary_roles=["Contadora"], locations=["Bogotá"], remote_ok=False)
    monkeypatch.setattr(daily, "load_candidate", lambda: StoredCandidate(profile, "cv", prefs))
    seen = []

    def search(p, **kw):
        seen.append(p)
        yield ("result", RunResult(ranked_jobs=[], n_jobs_fetched=1))

    monkeypatch.setattr(daily, "stream_search", search)
    daily.run_daily(tracker=tracker)
    assert seen[0].locations == ["Yopal, Colombia"] and seen[0].remote_ok is True
    assert seen[0].primary_roles == ["Contadora"]  # no focus.json: the CV's own roles, any profession
