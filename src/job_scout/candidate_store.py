"""Persist the candidate between app runs: CV text, typed profile, preferences.

The two kinds of session state have opposite lifetimes, and the store honors
that split: the CANDIDATE (and their chosen search locations) changes rarely,
so it survives restarts; JOBS go stale daily, so search results are
deliberately never persisted — every session fetches fresh.

``preferences`` is the human's answer to "where should we search?" —
``{"locations": [...], "remote": bool}``. It lives NEXT TO the profile rather
than inside it: the profile is what the extractor measured, the preferences
are what the person chose, and evaluation only ever grades the former.

Stored as one JSON file under ``data/candidate/`` (gitignored — it is personal
data). Loading never raises: a missing or corrupt file simply means "no saved
candidate" and the wizard starts from step 1. Version-1 files (no preferences)
load with ``preferences=None``; callers fall back to the profile's own hints.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import NamedTuple

from job_scout.graph.schemas import Profile

_STORE_DIR = Path(__file__).resolve().parents[2] / "data" / "candidate"
_STORE_PATH = _STORE_DIR / "profile.json"


class StoredCandidate(NamedTuple):
    """One saved candidate: what was extracted, plus what the human chose."""

    profile: Profile
    cv_text: str
    preferences: dict | None  # {"locations": [...], "remote": bool}; None on v1 files


def save_candidate(profile: Profile, cv_text: str, preferences: dict | None = None) -> None:
    """Persist the candidate, replacing any previous one."""
    _STORE_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"version": 2, "profile": profile.model_dump(), "cv_text": cv_text, "preferences": preferences}
    _STORE_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def load_candidate() -> StoredCandidate | None:
    """The stored candidate, or None (never raises)."""
    try:
        payload = json.loads(_STORE_PATH.read_text(encoding="utf-8"))
        profile = Profile.model_validate(payload["profile"])
        return StoredCandidate(profile, str(payload["cv_text"]), payload.get("preferences"))
    except (OSError, ValueError, KeyError):
        return None


def apply_preferences(profile: Profile, preferences: dict | None) -> Profile:
    """The profile the SEARCH sees: extraction fields overridden by the human's choice.

    The stored profile stays untouched — it is what the extractor measured and
    what evaluation grades. Only the search runs on the chosen locations. Used
    by both the app's search and the daily run, so they search the same places.
    """
    if not preferences:
        return profile
    return profile.model_copy(
        update={"locations": list(preferences.get("locations") or []), "remote_ok": bool(preferences.get("remote"))}
    )


def cv_fingerprint(stored: StoredCandidate | None = None) -> str:
    """A short id of the CV a score was computed against ("" when there is none).

    Mis ofertas keeps it next to each saved job, so when the person uploads a
    different CV the old scores are flagged instead of silently trusted.
    """
    stored = stored if stored is not None else load_candidate()
    if stored is None or not stored.cv_text.strip():
        return ""
    return hashlib.sha256(stored.cv_text.strip().encode("utf-8")).hexdigest()[:12]


def clear_candidate() -> None:
    """Forget the stored candidate (the wizard's "start over")."""
    _STORE_PATH.unlink(missing_ok=True)
