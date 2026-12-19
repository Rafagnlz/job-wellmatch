"""The application tracker: one SQLite table that the agent fills by itself.

Nobody types a row. Every job the agent finds is recorded as ``nueva``; when the
agent prepares a CV and cover letter it becomes ``preparada``; when the person
presses "Aplicar" in the app it becomes ``aplicada``; the rest of the
funnel (``entrevista``, ``oferta``, ``rechazada``) is one click each.

Design notes
- SQLite file under ``data/tracker/`` (gitignored: it is personal data).
- Re-finding a job never resets progress: ``upsert_ranked`` only refreshes the
  score of jobs that are still ``nueva`` (idempotent daily runs).
- Every status change is appended to ``events``, so the funnel and the follow-up
  reminders are computed from facts, not from a mutable "last status" alone.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from job_scout.graph.schemas import RankedJob

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "data" / "tracker" / "tracker.db"

STATUSES = ("nueva", "preparada", "aplicada", "entrevista", "oferta", "rechazada", "descartada")
# Order of the funnel; ``descartada`` and ``rechazada`` are exits.
FUNNEL = ("nueva", "preparada", "aplicada", "entrevista", "oferta")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (
    job_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    company TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    fit_score INTEGER NOT NULL DEFAULT 0,
    fit_explanation TEXT NOT NULL DEFAULT '',
    matched_skills TEXT NOT NULL DEFAULT '[]',
    gaps TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'nueva',
    found_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_contact TEXT NOT NULL DEFAULT '',
    pack_dir TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    at TEXT NOT NULL,
    status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    focus TEXT NOT NULL DEFAULT '',
    fetched INTEGER NOT NULL DEFAULT 0,
    new_jobs INTEGER NOT NULL DEFAULT 0,
    prepared INTEGER NOT NULL DEFAULT 0,
    ok INTEGER NOT NULL DEFAULT 1,
    message TEXT NOT NULL DEFAULT ''
);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def safe_url(url: str) -> str:
    """Only http(s) links are ever stored or rendered as links."""
    return url if url.lower().startswith(("http://", "https://")) else ""


class Tracker:
    """Thin repository over the SQLite file."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else DEFAULT_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.executescript(_SCHEMA)
            # Migration: older databases get the newer columns; old rows keep '' (= unknown).
            # cv_id: fingerprint of the CV the score came from. job_json: the full posting, so a
            # saved job can be re-scored when the person uploads another CV.
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(applications)")}
            for col in ("cv_id", "job_json"):
                if col not in cols:
                    conn.execute(f"ALTER TABLE applications ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # --- writes -----------------------------------------------------------
    def upsert_ranked(self, ranked: RankedJob, cv_id: str = "") -> bool:
        """Record a ranked job. Returns True when it is new to the tracker.

        ``cv_id`` is the fingerprint of the CV the score was computed against
        (``candidate_store.cv_fingerprint``), so a later CV change can be flagged.
        """
        job = ranked.job
        now = _now()
        with self._conn() as conn:
            row = conn.execute("SELECT status FROM applications WHERE job_id = ?", (job.job_id,)).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO applications (job_id, title, company, location, url, source, fit_score, fit_explanation,"
                    " matched_skills, gaps, status, found_at, updated_at, cv_id, job_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        job.job_id,
                        job.title,
                        job.company,
                        job.location,
                        safe_url(job.url),
                        job.source,
                        ranked.fit_score,
                        ranked.fit_explanation,
                        json.dumps(ranked.matched_skills),
                        json.dumps(ranked.gaps),
                        "nueva",
                        now,
                        now,
                        cv_id,
                        job.model_dump_json(),
                    ),
                )
                conn.execute(
                    "INSERT INTO events (job_id, at, status, note) VALUES (?,?,?,?)",
                    (job.job_id, now, "nueva", "encontrada por el agente"),
                )
                return True
            if row["status"] == "nueva":  # still untouched: keep the freshest score
                conn.execute(
                    "UPDATE applications SET fit_score=?, fit_explanation=?, matched_skills=?, gaps=?, updated_at=?, cv_id=?"
                    " WHERE job_id=?",
                    (
                        ranked.fit_score,
                        ranked.fit_explanation,
                        json.dumps(ranked.matched_skills),
                        json.dumps(ranked.gaps),
                        now,
                        cv_id,
                        job.job_id,
                    ),
                )
            return False

    def rescore(self, ranked: RankedJob, cv_id: str) -> bool:
        """Replace a saved job's score with one computed against another CV.

        Unlike ``upsert_ranked`` this applies at any status: the person changed
        CV, so the old score is simply wrong now. Progress (status) is untouched.
        """
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE applications SET fit_score=?, fit_explanation=?, matched_skills=?, gaps=?, cv_id=?, updated_at=?"
                " WHERE job_id=?",
                (
                    ranked.fit_score,
                    ranked.fit_explanation,
                    json.dumps(ranked.matched_skills),
                    json.dumps(ranked.gaps),
                    cv_id,
                    _now(),
                    ranked.job.job_id,
                ),
            )
            return cur.rowcount > 0

    def set_status(self, job_id: str, status: str, note: str = "") -> bool:
        """Move a job to ``status``. Unknown ids or statuses are rejected (returns False)."""
        if status not in STATUSES:
            return False
        now = _now()
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE applications SET status=?, updated_at=?, last_contact=CASE WHEN ? IN ('aplicada','entrevista') THEN ? ELSE last_contact END"
                " WHERE job_id=?",
                (status, now, status, now, job_id),
            )
            if cur.rowcount == 0:
                return False
            conn.execute("INSERT INTO events (job_id, at, status, note) VALUES (?,?,?,?)", (job_id, now, status, note[:300]))
        return True

    def mark_prepared(self, job_id: str, pack_dir: str) -> None:
        """The agent wrote a CV + letter for this job."""
        with self._conn() as conn:
            conn.execute("UPDATE applications SET pack_dir=?, updated_at=? WHERE job_id=?", (pack_dir, _now(), job_id))
        self.set_status(job_id, "preparada", "CV y carta listos")

    def touch_contact(self, job_id: str) -> None:
        """She followed up: restart the 'no answer' clock."""
        now = _now()
        with self._conn() as conn:
            conn.execute("UPDATE applications SET last_contact=?, updated_at=? WHERE job_id=?", (now, now, job_id))
            conn.execute(
                "INSERT INTO events (job_id, at, status, note) VALUES (?,?,?,?)", (job_id, now, "seguimiento", "hizo seguimiento")
            )

    def log_run(self, *, focus: str, fetched: int, new_jobs: int, prepared: int, ok: bool, message: str = "") -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO runs (at, focus, fetched, new_jobs, prepared, ok, message) VALUES (?,?,?,?,?,?,?)",
                (_now(), focus, fetched, new_jobs, prepared, int(ok), message[:500]),
            )

    # --- reads ------------------------------------------------------------
    def all(self) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM applications ORDER BY fit_score DESC, found_at DESC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["matched_skills"] = json.loads(d["matched_skills"] or "[]")
            d["gaps"] = json.loads(d["gaps"] or "[]")
            out.append(d)
        return out

    def followups(self, days: int = 7, now: datetime | None = None) -> list[dict]:
        """Applied jobs with no movement for ``days`` days (the reminder list)."""
        limit = (now or datetime.now(UTC)) - timedelta(days=days)
        due = []
        for app in self.all():
            if app["status"] != "aplicada":
                continue
            ref = app["last_contact"] or app["updated_at"]
            if datetime.fromisoformat(ref) <= limit:
                due.append({**app, "days_waiting": ((now or datetime.now(UTC)) - datetime.fromisoformat(ref)).days})
        return sorted(due, key=lambda a: -a["days_waiting"])

    def stats(self) -> dict:
        apps = self.all()
        count = {s: sum(1 for a in apps if a["status"] == s) for s in STATUSES}
        applied_total = sum(count[s] for s in ("aplicada", "entrevista", "oferta", "rechazada"))
        answered = count["entrevista"] + count["oferta"] + count["rechazada"]
        with self._conn() as conn:
            last = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return {
            "total": len(apps),
            "by_status": count,
            "applied_total": applied_total,
            "response_rate": round(answered / applied_total * 100) if applied_total else None,
            "last_run": dict(last) if last else None,
        }
