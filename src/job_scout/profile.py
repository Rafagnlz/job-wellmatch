"""Extract a structured candidate profile from CV text.

This is a preprocessing step that runs *before* the job-finding graph: the graph
takes the resulting ``Profile`` as input and focuses on searching and ranking
jobs. Keeping extraction out of the graph keeps the graph about one thing —
finding jobs — and lets a caller (like the UI) extract once and reuse it.
"""

from __future__ import annotations

from job_scout.config import get_settings
from job_scout.graph.schemas import Profile
from job_scout.llm import get_chat_model

EXTRACT_PROFILE_PROMPT_NAME = "extract_profile"

# Hand edit, 2026-12-19 (Job WellMatch): the seniority line gave no rule, so the same 7-year CV came back
# as "senior" about half the time and "mid" the other half, in Spanish and in English alike, and that
# coin flip moved some fit scores by up to 15 points. It now states the rule (years first).
EXTRACT_PROFILE_PROMPT = """You are a recruiting assistant. Read the CV text below and extract a structured candidate profile.

Fill in every field:
- name: the candidate's name, or null if not present.
- seniority: one of junior, mid, senior, lead, or unknown. Decide it from the total years of professional experience, in this order: under 2 years = junior; 2 to under 5 = mid; 5 or more = senior. Use lead only when the person manages people or owns a team's results (coordinating a crew is not enough) AND has 8 or more years. Use unknown only if the CV gives no dates or years.
- primary_roles: the job titles/roles this person is a fit for, ordered with their current or most recent role first.
- skills: a list of their skills, lowercased.
- years_experience: total years of professional experience as a number, or null.
- locations: locations where they could work.
- languages: spoken languages.
- remote_ok: true. Set false only if the CV explicitly says on-site only (a CV rarely mentions remote work: silence means open).
- raw_summary: a 3-4 sentence summary, starting with their most recent experience.

CV text:
{cv_text}
"""


def extract_profile(
    cv_text: str, *, thread_id: str | None = None, tags: list[str] | None = None, model: str | None = None
) -> Profile:
    """Extract a structured profile from CV text with a single LLM call.

    Pass ``thread_id`` and ``tags`` to trace the call in Opik (grouped with the
    search run on the same thread). ``model`` overrides ``SCOUT_MODEL`` — used
    by the eval harness to compare extractors.
    """
    from job_scout.tracing import get_tracer

    settings = get_settings()
    llm = get_chat_model(model or settings.scout_model, temperature=0.0).with_structured_output(Profile)

    tracer = get_tracer(thread_id, tags or ["extract"]) if thread_id else None
    config = {"callbacks": [tracer]} if tracer else {}
    profile: Profile = llm.invoke(EXTRACT_PROFILE_PROMPT.format(cv_text=cv_text), config=config)
    if tracer:
        tracer.flush()
    return profile
