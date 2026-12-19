"""Prompt for the second reading of claims the deterministic validator could not ground.

The validator compares words, so it cannot tell that "Nodal analysis" and "Análisis nodal" are the same
skill. This prompt asks a model to judge meaning across languages, but it must back every "supported"
with a passage copied from the CV, and the code then checks that the passage really is in the CV.
"""

ADJUDICATE_PROMPT_NAME = "adjudicate_claims"

ADJUDICATE_PROMPT = """You check whether statements in a job application are supported by the candidate's real CV. The CV and the statements may be written in different languages: judge the meaning, not the wording.

Rules:
- A statement is supported only if the CV says the same thing; a translation or a paraphrase counts.
- A statement may mix something about the candidate with something about the job (for example "I led a team on the same shifts your plant uses"). The part about the candidate must be supported by the CV; the part that only describes the job or the employer is checked against the job posting.
- Skills, tools, employers, titles and degrees the candidate claims must be in the CV in some form. Do not give credit for what is merely plausible for someone with this background.
- For every supported statement, copy as evidence ONE passage from the CV exactly as it is written there (same language, same words, at most 25 words). Evidence copied from anywhere else is not accepted.
- If a statement is not supported, set supported to false and leave evidence empty.
- Return one verdict for every statement, using its id.

<cv>
{cv}
</cv>

<job>
{job}
</job>

<statements>
{claims}
</statements>

Evidence always comes from the CV, never from the job posting. Before answering, check that every evidence passage is copied word for word from the CV.
"""
