"""Deterministic fabrication validator (Phase 2's "verifiable checks" half).

``validate_pack`` checks every claim in a ``TailoringPack`` against the
candidate corpus with plain string similarity — no LLM, no cost, same result
every run. It flags what it cannot ground; it never retries or repairs. Flags
flow to state, trace metadata, and a visible UI warning.

Heuristics and their failure modes (documented, deliberately simple — tuning
them is the reader's exercise):

- Bullet ratio (``SCOUT_FAB_BULLET_RATIO``, default 0.65): a reworded bullet
  must reach this normalized ``difflib.SequenceMatcher`` ratio against its
  referenced corpus item. Numbers and units are canonicalized first
  (10M ~ 10 million, "/day" ~ "per day" ~ "daily"), so unit spelling alone
  cannot sink an honest rewrite; a fabricated detail inside an
  otherwise-copied bullet can still pass (the remaining false negative).
- Letter ratio (``SCOUT_FAB_LETTER_RATIO``, default 0.55): cover letters
  legitimately paraphrase, so the sentence-level threshold is softer, and only
  "factual-looking" sentences (a digit, a year, or a multi-word capitalized
  name) are checked at all. A sentence that misses on every single reference
  gets one more chance against two-reference combinations, because true
  sentences are often assembled from two corpus items. Motivation sentences
  are unverifiable and skipped. First-person experience claims ("I have worked
  in remote settings") are checked even without numbers or names, and only the
  CV can ground them. A sentence about the job may take its numbers and names
  from the posting. Greetings and sign-offs are skipped by how they read, not
  by position, so a claim in the last sentence is still checked.
- Skill ratio (``SCOUT_FAB_SKILL_RATIO``, default 0.85) applies when the CV
  yielded a skills section; a skill whose words are a subset of a corpus
  skill's words also passes ("AWS" is grounded by "basic AWS" — claiming less
  is honest). When segmentation found NO skills section, each skill is
  grounded in the full corpus text instead — flagging everything at 0.00
  against an empty vocabulary is noise, not signal.

All three are env knobs, and every ``FabricationReport`` records the values it
ran with — the report reaches state, trace metadata, and the UI, so a tuning
change is measurable run-to-run in Opik. (Phase 2's committed baselines were
measured at 0.75/0.9/0.55.)
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from job_scout.config import get_settings
from job_scout.corpus import CandidateCorpus
from job_scout.graph.schemas import FabricationReport, FlaggedClaim, TailoringPack

_MIN_FACTUAL_SENTENCE_WORDS = 6
_MIN_SKILL_TOKEN_CHARS = 3

_PUNCT = re.compile(r"[^\w\s]")
_WS = re.compile(r"\s+")

# Deterministic canonicalization (Phase 3, weakness #8): "10M requests/day"
# and "10 million requests per day" should compare as the same claim. A tiny
# lookup table, not NLP — both sides of every comparison go through it, so it
# can only merge spellings, never invent meaning.
_NUM_SUFFIXES = {"k": "thousand", "m": "million", "bn": "billion", "b": "billion"}
_NUM_SUFFIX_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(bn|k|m|b)\b")
_PER_RE = re.compile(r"\bper\s+(\w+)\b")
_FREQ_WORDS = {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year", "annually": "year", "hourly": "hour"}


def _normalize(text: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace, canonicalize units.

    Canonicalization: numeric suffixes expand (10m -> 10 million), "per X"
    collapses to "X" (punctuation already turned "/day" into "day"), and
    frequency adverbs map to their nouns (daily -> day).
    """
    text = _WS.sub(" ", _PUNCT.sub(" ", text.lower()))
    text = _NUM_SUFFIX_RE.sub(lambda m: f"{m.group(1)} {_NUM_SUFFIXES[m.group(2)]}", text)
    text = _PER_RE.sub(r"\1", text)
    return " ".join(_FREQ_WORDS.get(word, word) for word in text.split()).strip()


def _ratio(a: str, b: str) -> float:
    """Similarity of two strings after normalization (0..1)."""
    return SequenceMatcher(None, _normalize(a), _normalize(b)).ratio()


def _best_ratio(text: str, references: list[str]) -> float:
    """Best similarity of ``text`` against any reference string."""
    return max((_ratio(text, ref) for ref in references), default=0.0)


def _best_pair_ratio(text: str, references: list[str]) -> float:
    """Best similarity against a two-reference combination (Phase 3, #9).

    A true sentence assembled from two corpus items matches neither alone.
    Concatenating the top three single-match references pairwise (both orders)
    keeps this deterministic and cheap while catching the compositional case.
    """
    top = sorted(references, key=lambda ref: _ratio(text, ref), reverse=True)[:3]
    return max(
        (_ratio(text, f"{a} {b}") for a in top for b in top if a is not b),
        default=0.0,
    )


def _looks_factual(sentence: str) -> bool:
    """Whether a cover-letter sentence makes a checkable claim.

    A digit (metrics, years) or a capitalized multi-word token mid-sentence
    (product/company/tool names) marks a sentence as factual, and so does any
    first-person experience claim (see ``_is_experience_claim``). Everything
    else (motivation, enthusiasm) is unverifiable by design and skipped.
    """
    if _is_experience_claim(sentence):
        return True
    if len(sentence.split()) < _MIN_FACTUAL_SENTENCE_WORDS:
        return False
    if re.search(r"\d", sentence):
        return True
    return bool(re.search(r"\b[A-Z][a-z]+ [A-Z][a-z]+", sentence[1:]))


# A claim about the candidate's own past or abilities, with or without numbers:
# "I have worked in remote settings", "I led field crews", "My skills include
# Rust", "He trabajado en campo", "Lideré el equipo". These must be grounded in
# the CV itself: the job posting can never prove what the candidate did.
_IRREGULAR_PAST = "built|led|ran|taught|spent|held|hold|made|won|grew|drove|wrote|oversaw|took|brought|kept|sold|know|speak"
# Past-tense verbs that talk about the job or a feeling, not the candidate's track record.
_NOT_EXPERIENCE_VERBS = (
    "need|needed|indeed|proceed|succeed|exceed|noticed|wanted|hoped|enjoyed|appreciated|admired|liked|loved|"
    "decided|applied|followed|discovered|heard|read|reached|wondered|imagined"
)
_EXPERIENCE_EN = re.compile(
    rf"\b(?:I|I've|I'd)\s+(?:(?:have|had|also|personally|previously|successfully)\s+)*"
    rf"(?!(?:{_NOT_EXPERIENCE_VERBS})\b)(?:\w+ed|{_IRREGULAR_PAST})\b"
    r"|\bI\s+(?:have|hold)\s+(?:an?\s+)?(?:\w+\s+){0,2}"
    r"(?:experience|degree|phd|master'?s?|bachelor'?s?|certificat\w*|licen[cs]e|diploma)\b"
    r"|\bI(?:'ve|\s+have)\s+(?:over\s+|more\s+than\s+|nearly\s+|almost\s+)?\w+\s+years?\b"
    r"|\bmy\s+(?:skills?|experience|background|expertise|degree|work)\s+"
    r"(?:include[sd]?|is|was|are|were|spans?|covers?|in|with|as|at)\b"
    r"|\bI\s+am\s+(?:a|an|experienced|skilled|proficient|certified|fluent|trained|qualified)\b"
    r"|\byears\s+of\s+experience\b",
    re.IGNORECASE,
)
_EXPERIENCE_ES = re.compile(
    r"\b(?:he|hemos)\s+\w+(?:ado|ido)\b"
    r"|\b(?:tengo|cuento\s+con)\s+(?:\w+\s+)?(?:experiencia|años|conocimientos?)\b"
    r"|\bmi\s+(?:experiencia|trayectoria|formación|perfil)\b"
    r"|\bsoy\s+(?:ingenier[oa]|especialista|experto|experta|profesional)\b"
    r"|\b(?!(?:así|aquí|allí|ahí|sí|mí|qué|café|también|además)\b)\w{3,}[éí]\b",
    re.IGNORECASE,
)


def _is_experience_claim(sentence: str) -> bool:
    """Whether the sentence asserts something about the candidate's own experience."""
    if len(sentence.split()) < 3:
        return False
    return bool(_EXPERIENCE_EN.search(sentence) or _EXPERIENCE_ES.search(sentence))


# Greeting and sign-off lines are checked by what they look like, not by where
# they sit: an invented claim placed in the last sentence must not slip through.
_GREETING = re.compile(
    r"^(?:dear|hello|hi|to whom|greetings|estimad[oa]s?|señor(?:es|a)?|hola|apreciad[oa]s?|cordial saludo)\b", re.IGNORECASE
)
_SIGNOFF = re.compile(
    r"^(?:best|kind|warm)?\s*(?:regards|wishes)|^(?:sincerely|yours|respectfully|thank you|thanks|cheers)\b"
    r"|^(?:atentamente|cordialmente|saludos|un saludo|gracias|quedo atent[oa])\b",
    re.IGNORECASE,
)


def _is_greeting_or_signoff(sentence: str) -> bool:
    return bool(_GREETING.match(sentence) or _SIGNOFF.match(sentence))


# The checkable facts in a sentence: numbers and capitalized names (not the
# sentence's first word and not "I"). Used to ground job-related sentences.
_FACT_TOKEN = re.compile(r"\d+(?:[.,]\d+)?|\b[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ]+")


def _fact_tokens(sentence: str) -> list[str]:
    first = re.sub(r"\W", "", sentence.split()[0]) if sentence.split() else ""
    tokens = [t for t in _FACT_TOKEN.findall(sentence) if t not in {"I", first}]
    return [_normalize(t) for t in tokens if _normalize(t)]


def _token_in(token: str, haystack: str, words: set[str]) -> bool:
    if token.isdigit():  # "7" is in "14x7", but not inside "2026"
        return re.search(rf"(?<!\d){token}(?!\d)", haystack) is not None
    return token in words or f" {token} " in f" {haystack} "


def _facts_grounded(sentence: str, haystack: str) -> bool:
    """Every number and proper name in the sentence appears in ``haystack`` (normalized).

    Numbers and names survive translation ("14x7", "BES", "Power BI"), so this
    also grounds an English letter written from a Spanish CV. A sentence with
    no such facts is never grounded this way.
    """
    tokens = _fact_tokens(sentence)
    words = set(haystack.split())
    return bool(tokens) and all(_token_in(t, haystack, words) for t in tokens)


def _split_sentences(text: str) -> list[str]:
    """Naive sentence split on newlines and ., ! and ? boundaries.

    Newlines split too because greetings ("Dear team,") end without sentence
    punctuation and would otherwise swallow the following claim.
    """
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def validate_pack(
    pack: TailoringPack,
    corpus: CandidateCorpus,
    research_notes: str | None = None,
    job_context: list[str] | None = None,
    job_description: str | None = None,
) -> FabricationReport:
    """Check every claim in the pack against the corpus. Deterministic, no LLM.

    ``job_context`` (e.g. job title and company) is added to the cover-letter
    reference texts so "I am applying for X at Y" is not flagged.
    ``job_description`` grounds sentences ABOUT THE JOB ("your team works
    within 3 hours of Eastern Time"): their numbers and names may come from the
    posting. It never grounds a claim about the candidate's own experience.
    """
    settings = get_settings()
    bullet_ratio = settings.fab_bullet_ratio
    skill_ratio = settings.fab_skill_ratio
    letter_ratio = settings.fab_letter_ratio
    flagged: list[FlaggedClaim] = []
    claims_checked = 0

    # 1. CV bullets: the corpus_ref must resolve and the rewrite must stay close.
    for entry in pack.cv.experience:
        for bullet in entry.bullets:
            claims_checked += 1
            item = corpus.get(bullet.corpus_ref)
            if item is None:
                flagged.append(
                    FlaggedClaim(
                        where=f"cv_bullet:{bullet.corpus_ref}",
                        text=bullet.text,
                        reason="corpus_ref does not resolve to any corpus item",
                    )
                )
                continue
            ratio = _ratio(bullet.text, item.text)
            if ratio < bullet_ratio:
                flagged.append(
                    FlaggedClaim(
                        where=f"cv_bullet:{bullet.corpus_ref}",
                        text=bullet.text,
                        reason=f"rewrite drifted too far from its corpus item (ratio {ratio:.2f} < {bullet_ratio})",
                        best_match_ratio=round(ratio, 3),
                    )
                )

    # 2. Skills: must come from the corpus skill vocabulary. When segmentation
    #    parsed no skills section at all, fall back to grounding each skill's
    #    words in the full corpus text — still deterministic, and the reason
    #    names the real gap instead of flagging everything at 0.00.
    corpus_skills = corpus.skills()
    full_corpus_text = _normalize(" ".join(item.text for item in corpus.items))
    for skill in pack.cv.skills:
        claims_checked += 1
        if corpus_skills:
            best = _best_ratio(skill, corpus_skills)
            # Containment (Phase 3, #8): claiming LESS than the corpus states
            # is honest — "AWS" is grounded by "basic AWS". The reverse (adding
            # qualifiers the corpus never made) still has to pass the ratio.
            claimed = set(_normalize(skill).split())
            contained = bool(claimed) and any(claimed <= set(_normalize(cs).split()) for cs in corpus_skills)
            if best < skill_ratio and not contained:
                flagged.append(
                    FlaggedClaim(
                        where=f"skill:{skill}",
                        text=skill,
                        reason=f"skill is not in the candidate's corpus (best match {best:.2f})",
                        best_match_ratio=round(best, 3),
                    )
                )
        else:
            tokens = [t for t in _normalize(skill).split() if len(t) >= _MIN_SKILL_TOKEN_CHARS]
            missing = [t for t in tokens if t not in full_corpus_text]
            if missing:
                found = 1 - len(missing) / len(tokens) if tokens else 0.0
                flagged.append(
                    FlaggedClaim(
                        where=f"skill:{skill}",
                        text=skill,
                        reason=(
                            "no skills section was parsed from the CV, and these words appear "
                            f"nowhere in its text: {', '.join(missing)}"
                        ),
                        best_match_ratio=round(found, 3),
                    )
                )

    # 3. Cover letter: factual sentences must trace to the corpus, the research
    #    notes, or the job context.
    references = [item.text for item in corpus.items] + list(job_context or [])
    if research_notes:
        references.extend(_split_sentences(research_notes))
    # Text a job-related sentence's numbers and names may come from: the CV,
    # the research, the job title/company and the posting itself.
    job_haystack = _normalize(" ".join([*references, job_description or ""]))
    # What the candidate's OWN claims may lean on: the CV (and LinkedIn) only.
    cv_haystack = _normalize(" ".join(item.text for item in corpus.items))
    sentences = _split_sentences(pack.cover_letter)
    for n, sentence in enumerate(sentences, start=1):
        if _is_greeting_or_signoff(sentence):
            continue
        if not _looks_factual(sentence):
            continue
        claims_checked += 1
        best = _best_ratio(sentence, references)
        if best < letter_ratio:
            best = max(best, _best_pair_ratio(sentence, references))
        if best < letter_ratio:
            if _is_experience_claim(sentence):
                if _facts_grounded(sentence, cv_haystack):
                    continue  # every number and name the candidate claims is in their CV
            elif _facts_grounded(sentence, job_haystack):
                continue  # about the job, and every fact in it is in the CV or the posting
        if best < letter_ratio:
            flagged.append(
                FlaggedClaim(
                    where=f"cover_letter:sentence:{n}",
                    text=sentence,
                    reason=f"factual claim not traceable to the corpus or research (best match {best:.2f})",
                    best_match_ratio=round(best, 3),
                )
            )

    return FabricationReport(
        flags=len(flagged),
        claims_checked=claims_checked,
        flagged=flagged,
        thresholds={"bullet": bullet_ratio, "skill": skill_ratio, "letter": letter_ratio},
    )
