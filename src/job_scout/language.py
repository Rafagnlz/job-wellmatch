"""Which language each text is written in: decided by code, never left to the model.

The product follows one rule, so the language of a CV or of a posting cannot change the quality
of the result:

- text FOR THE CANDIDATE (fit explanation, gaps, honesty note) is written in the interface
  language (``UI_LANGUAGE``, Spanish by default), whatever language the CV and the jobs are in;
- documents FOR THE EMPLOYER (cover letter, CV headline, summary and bullets) are written in the
  language of the posting, whatever language the CV is in. If the posting is too short to tell,
  they follow the CV's language.

Detection is a plain stopword count (no model, no cost, same answer every time). It only has to
tell Spanish from English on a few sentences.
"""

from __future__ import annotations

import re

_EN_WORDS = frozenset("the of and to in for with on at by is are was were this that your you our we i a an as from or be have has will".split())
_ES_WORDS = frozenset("el la los las de del y en para con por un una es son fue se su sus tu tus nuestro nuestra al lo que como más o".split())

LANGUAGE_NAMES = {"es": "Spanish", "en": "English"}
_MIN_HITS = 3  # fewer stopwords than this: not enough text to decide


def _counts(text: str) -> tuple[int, int]:
    words = re.findall(r"[a-záéíóúñü]+", text.lower())
    return sum(w in _EN_WORDS for w in words), sum(w in _ES_WORDS for w in words)


def detect_language(text: str) -> str:
    """'en' or 'es' when one language clearly dominates (3 to 1), 'mixed' when both are present, '?' for too little text."""
    en, es = _counts(text)
    if en + es < _MIN_HITS:
        return "?"
    if en >= 3 * es:
        return "en"
    if es >= 3 * en:
        return "es"
    return "mixed"


def dominant_language(text: str) -> str | None:
    """The language with clearly more stopwords (3 to 2 or better), or ``None`` when it is a toss-up or too short.

    Looser than ``detect_language`` on purpose: a Spanish posting full of English tool names is still Spanish.
    """
    en, es = _counts(text)
    if en + es < _MIN_HITS:
        return None
    if en * 2 >= es * 3:
        return "en"
    if es * 2 >= en * 3:
        return "es"
    return None


def document_language(job_text: str, cv_text: str) -> str:
    """Language for the documents sent to the employer: the posting's, else the CV's, else English."""
    return dominant_language(job_text) or dominant_language(cv_text) or "en"


def language_name(code: str) -> str:
    """'es' -> 'Spanish', for use inside a prompt. Unknown codes fall back to English."""
    return LANGUAGE_NAMES.get(code, "English")
