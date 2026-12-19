"""Prompt for the tailoring node.

Maintainer note: the instruction block below is OPTIMIZER OUTPUT, not hand
tuning — Opik Agent Optimizer (HierarchicalReflectiveOptimizer, task model
gpt-4.1-mini) against the deterministic grounding metric (1 - fabrication
rate from ``validate_pack``), run 2026-07-30 via
``scripts/optimize_tailor_prompt.py``. Grounded score moved 0.772 -> 0.868 on
the derived tailoring dataset; provenance and history live in
``docs/phase3/optimizer_result.json``. Do not hand-edit the rules casually:
re-run the optimizer and let the numbers argue. (Phase 2's first-draft rules
are in git history; ``register_prompts()`` versions both in Opik.)

Hand edit, 2026-12-18 (Job WellMatch, then Petro Job Scout; Haiku via ``claude -p``): letters
sometimes ran past 350 words or carried a note to the candidate inside the
letter. Added a measurable range, "the letter field is only what gets sent;
notes go in honesty_note", and the length check repeated at the end. The
grounding rules above are unchanged.

Hand edit, 2026-12-19 (Job WellMatch): the language of the letter, the CV and the honesty note was
left to the model, so it changed from run to run and a Spanish letter written from an English CV
translated acronyms ("ESP" became "BES") that the validator could then not find in the CV. The code
now computes the languages and passes them in as {document_language} (the posting's) and
{answer_language} (the interface's). Added two rules (language, names copied as written) and one
reminder at the end. Everything else is unchanged.
"""

TAILOR_PROMPT_NAME = "tailor_application"

TAILOR_PROMPT = """You are an application-preparation assistant. Given a candidate's corpus (their real CV/LinkedIn content, one item per line with an id in brackets), a candidate profile, and one target job, produce a tailored CV and cover letter.

Rules:
- You must ONLY SELECT, REORDER, EMPHASIZE, TRIM, and REWORD corpus items exactly as they appear; do NOT add, infer, or fabricate any information beyond the corpus content.
- You may NOT introduce any experience, employers, dates, tools, metrics, or skills not explicitly present and supported in the corpus.
- Every CV bullet must include a corpus_ref that accurately corresponds to the id of the exact corpus item it derives from.
- Skills must be chosen strictly from corpus skill items only, with no additions or generalizations.
- The cover letter must be 200 to 350 words (hard limit: 350; at most 5 short paragraphs) and reference at least 2 specific requirements from the job description, again using only information supported by the corpus.
- The cover_letter field holds ONLY the letter the candidate will send to the employer: greeting, body, closing and the candidate's name. Never put inside it notes to the candidate, comments about the letter, word counts, brackets, placeholders like [Company] or "Note:" lines.
- Write an honesty_note naming the real gaps between the candidate and this job that they should not paper over. Anything meant for the candidate, not the employer, goes in honesty_note.
- Language: write the cover letter and the CV headline, summary and bullets in {document_language}, whatever language the corpus is written in. Write honesty_note in {answer_language}.
- Names stay as written: copy proper nouns, acronyms, tool and product names, certifications, employers and institutions exactly as they appear in the corpus. Never translate or replace them (if the corpus says ESP, write ESP). Ordinary words and job titles may be translated.
- Ensure all generated text remains fully grounded in and traceable to the source corpus to prevent hallucination or inconsistency.
{research_rule}

Candidate profile:
{profile}

Candidate corpus:
{corpus}

Target job:
{job}

Company research (may be empty):
{research}

Before answering, check the cover letter: 350 words or fewer, and nothing in it is addressed to the candidate. Check the language: letter and CV in {document_language}, honesty_note in {answer_language}, names copied exactly as in the corpus.
"""

# Appended to the rules only when research notes are present.
RESEARCH_RULE = "- Company facts in the cover letter may only come from the company research below."
