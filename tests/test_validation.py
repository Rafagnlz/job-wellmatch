"""Fabrication validator: grounding checks, thresholds, degradation modes."""

from __future__ import annotations

from job_scout.config import get_settings
from job_scout.corpus import CandidateCorpus, CorpusItem, build_corpus
from job_scout.graph.schemas import CVContent, ExperienceEntry, TailoredBullet, TailoringPack
from job_scout.validation import validate_pack
from tests.test_corpus import SAMPLE_CV


def _corpus():
    return build_corpus(SAMPLE_CV)


def _pack(
    bullets: list[TailoredBullet], skills: list[str] | None = None, letter: str = "Dear team,\nBest, Jane"
) -> TailoringPack:
    return TailoringPack(
        cv=CVContent(
            headline="Data Engineer",
            summary="Builds pipelines.",
            experience=[ExperienceEntry(role="Data Engineer", company="PipeCorp", dates="2022-2026", bullets=bullets)],
            skills=skills if skills is not None else ["Python"],
        ),
        cover_letter=letter,
    )


def test_threshold_defaults_are_documented():
    # Changing a default should be a conscious diff, not a drive-by tweak.
    # (Env-tunable via SCOUT_FAB_*; Phase 2 baselines ran at 0.75/0.9/0.55.)
    settings = get_settings()
    assert settings.fab_bullet_ratio == 0.65
    assert settings.fab_skill_ratio == 0.85
    assert settings.fab_letter_ratio == 0.55


def test_thresholds_are_recorded_in_the_report():
    report = validate_pack(_pack([]), _corpus())
    assert report.thresholds == {"bullet": 0.65, "bullet_soft": 0.40, "skill": 0.85, "letter": 0.55}


def test_soft_floor_is_env_tunable(monkeypatch):
    # A bullet with no figures or names is judged by wording alone, against the soft floor.
    bullet = TailoredBullet(text="Built streaming ingestion pipelines", corpus_ref="cv-bullet-002")
    assert validate_pack(_pack([bullet]), _corpus()).flags == 0
    monkeypatch.setenv("SCOUT_FAB_SOFT_RATIO", "0.99")
    get_settings.cache_clear()
    assert validate_pack(_pack([bullet]), _corpus()).flags == 1


def test_close_rewrite_passes():
    # cv-bullet-002: "Built streaming ingestion handling 2M events/day."
    bullet = TailoredBullet(text="Built streaming ingestion pipelines handling 2M events/day", corpus_ref="cv-bullet-002")
    report = validate_pack(_pack([bullet]), _corpus())
    assert report.flags == 0


def test_fabricated_bullet_is_flagged():
    bullet = TailoredBullet(text="Led a 30-person org and shipped a self-driving car", corpus_ref="cv-bullet-002")
    report = validate_pack(_pack([bullet]), _corpus())
    assert report.flags == 1
    assert report.flagged[0].where == "cv_bullet:cv-bullet-002"
    assert report.flagged[0].best_match_ratio < get_settings().fab_bullet_ratio


def test_unresolvable_corpus_ref_is_flagged():
    bullet = TailoredBullet(text="Built streaming ingestion handling 2M events/day.", corpus_ref="cv-bullet-999")
    report = validate_pack(_pack([bullet]), _corpus())
    assert report.flags == 1
    assert "does not resolve" in report.flagged[0].reason


def test_skill_outside_corpus_is_flagged():
    report = validate_pack(_pack([], skills=["Python", "Kubernetes"]), _corpus())
    assert report.flags == 1
    assert report.flagged[0].where == "skill:Kubernetes"


def test_skill_normalization_tolerates_case():
    report = validate_pack(_pack([], skills=["python", "SQL"]), _corpus())
    assert report.flags == 0


def _corpus_without_skills_section() -> CandidateCorpus:
    return CandidateCorpus(
        items=[
            CorpusItem(
                id="cv-bullet-001",
                text="Built Python and PySpark pipelines on AWS Bedrock",
                kind="bullet",
                source="cv",
                section="Experience",
            )
        ]
    )


def test_skills_ground_in_full_text_when_no_skills_section_parsed():
    # A CV whose layout defeats the skills-section heuristic must not flag
    # every skill at 0.00 against an empty vocabulary.
    report = validate_pack(_pack([], skills=["Python, PySpark", "AWS Bedrock"]), _corpus_without_skills_section())
    assert report.flags == 0


def test_ungrounded_skill_still_flagged_without_skills_section():
    report = validate_pack(_pack([], skills=["Kubernetes"]), _corpus_without_skills_section())
    assert report.flags == 1
    assert "no skills section was parsed" in report.flagged[0].reason
    assert "kubernetes" in report.flagged[0].reason


def test_cover_letter_invented_metric_is_flagged():
    letter = "Dear team,\nI increased revenue by 300% at Google Cloud last year.\nBest regards, Jane"
    report = validate_pack(_pack([], letter=letter), _corpus())
    assert report.flags == 1
    assert report.flagged[0].where.startswith("cover_letter:sentence:")


def test_cover_letter_grounded_in_corpus_passes():
    letter = "Dear team,\nI built streaming ingestion handling 2M events/day at PipeCorp.\nBest regards, Jane"
    report = validate_pack(_pack([], letter=letter), _corpus())
    assert report.flags == 0


def test_cover_letter_grounded_in_research_passes():
    letter = "Dear team,\nI admire that Acme Rockets launched 12 missions in 2025.\nBest regards, Jane"
    research = "Acme Rockets launched 12 missions in 2025 and builds reusable boosters."
    flagged_without = validate_pack(_pack([], letter=letter), _corpus())
    passed_with = validate_pack(_pack([], letter=letter), _corpus(), research_notes=research)
    assert flagged_without.flags == 1
    assert passed_with.flags == 0


def test_cover_letter_job_context_not_flagged():
    letter = "Dear team,\nI am excited to apply for the Data Engineer role at Initech Systems in Berlin.\nBest regards, Jane"
    job_context = ["Data Engineer at Initech Systems", "Initech Systems"]
    report = validate_pack(_pack([], letter=letter), _corpus(), job_context=job_context)
    assert report.flags == 0


def test_non_factual_sentences_are_skipped():
    letter = "Dear team,\nI am deeply passionate about building wonderful things together with kind people.\nBest regards, Jane"
    report = validate_pack(_pack([], letter=letter), _corpus())
    assert report.flags == 0


def test_greeting_and_signoff_are_never_checked():
    letter = "Dear Initech Systems hiring team of 500 engineers!\nSincerely, Jane Doe, 42nd applicant"
    report = validate_pack(_pack([], letter=letter), _corpus())
    assert report.flags == 0


def test_unit_spelling_rewrite_is_not_flagged():
    """Phase 3 #8: '10M requests/day' and '10 million requests per day' are one claim."""
    corpus = CandidateCorpus(
        items=[
            CorpusItem(
                id="cv-bullet-001",
                text="Designed a real-time recommendation service handling 10M requests/day.",
                kind="bullet",
                source="cv",
                section="Experience",
            )
        ]
    )
    pack = _pack(
        [
            TailoredBullet(
                text="Designed a real-time recommendation service handling 10 million requests daily", corpus_ref="cv-bullet-001"
            )
        ],
        skills=[],
    )
    report = validate_pack(pack, corpus)
    assert report.flags == 0


def test_skill_subset_of_corpus_skill_passes():
    """Phase 3 #8: claiming less than the corpus states is honest ('AWS' vs 'basic AWS')."""
    corpus = CandidateCorpus(items=[CorpusItem(id="cv-skill-001", text="basic AWS", kind="skill", source="cv", section="Skills")])
    ok = _pack([], skills=["AWS"])
    assert validate_pack(ok, corpus).flags == 0

    inflated = _pack([], skills=["advanced AWS solution architecture"])
    report = validate_pack(inflated, corpus)
    assert report.flags == 1 and report.flagged[0].where == "skill:advanced AWS solution architecture"


def _remote_corpus() -> CandidateCorpus:
    return CandidateCorpus(
        items=[
            CorpusItem(
                id="cv-summary-001",
                text="Senior engineer based in Berlin, open to remote or Berlin-based roles.",
                kind="summary",
                source="cv",
                section="Summary",
            ),
            CorpusItem(
                id="cv-bullet-001",
                text="Mentored junior engineers and owned on-call for the data platform.",
                kind="bullet",
                source="cv",
                section="Experience",
            ),
        ]
    )


# --- Hueco 1: la primera y la última frase también se revisan -------------------


def test_invented_claim_in_last_sentence_is_flagged():
    # No sign-off line: the last sentence is a claim, not a goodbye.
    letter = "Dear team,\nI built streaming ingestion handling 2M events/day at PipeCorp.\nI increased revenue by 300% at Google Cloud."
    report = validate_pack(_pack([], letter=letter), _corpus())
    assert [f.text for f in report.flagged] == ["I increased revenue by 300% at Google Cloud."]


def test_invented_claim_in_first_sentence_is_flagged():
    letter = "I increased revenue by 300% at Google Cloud last year.\nI would welcome a conversation.\nBest regards, Jane"
    report = validate_pack(_pack([], letter=letter), _corpus())
    assert report.flags == 1 and report.flagged[0].where == "cover_letter:sentence:1"


def test_spanish_greeting_and_signoff_are_not_checked():
    letter = "Estimado equipo de Llanos Andinos Energy S.A.S.,\nAtentamente, Laura Ospina, 2026"
    report = validate_pack(_pack([], letter=letter), _corpus())
    assert report.flags == 0


# --- Hueco 2: afirmaciones de experiencia sin números ni nombres propios ---------


def test_experience_claim_without_numbers_or_names_is_flagged():
    # The CV only says "open to remote", never that they WORKED remotely.
    letter = "Dear team,\nI have worked in remote settings.\nBest regards, Jane"
    report = validate_pack(_pack([], skills=[], letter=letter), _remote_corpus())
    assert [f.text for f in report.flagged] == ["I have worked in remote settings."]


def test_grounded_experience_claim_without_numbers_passes():
    letter = "Dear team,\nI mentored junior engineers and owned on-call for the data platform.\nBest regards, Jane"
    report = validate_pack(_pack([], skills=[], letter=letter), _remote_corpus())
    assert report.flags == 0


def test_spanish_experience_claim_is_checked():
    letter = "Estimado equipo,\nHe trabajado en plataformas costa afuera.\nAtentamente, Laura"
    report = validate_pack(_pack([], skills=[], letter=letter), _remote_corpus())
    assert report.flags == 1


def test_motivation_sentence_is_still_skipped():
    letter = "Dear team,\nI noticed your posting and wanted to reach out about it.\nBest regards, Jane"
    report = validate_pack(_pack([], skills=[], letter=letter), _remote_corpus())
    assert report.claims_checked == 0


def test_attitude_sentence_about_my_experience_is_not_a_claim():
    # Seen in a real run: "my experience" here is humility, not a claim to check.
    letter = "Dear team,\nI would rather tell you clearly where my experience stops than overstate it.\nBest regards, Jane"
    report = validate_pack(_pack([], skills=[], letter=letter), _remote_corpus())
    assert report.claims_checked == 0


def _spanish_corpus() -> CandidateCorpus:
    return CandidateCorpus(
        items=[
            CorpusItem(
                id="cv-bullet-001",
                text="Coordiné un equipo de 6 técnicos de campo en turnos 14x7.",
                kind="bullet",
                source="cv",
                section="Experiencia",
            ),
            CorpusItem(id="cv-skill-001", text="Power BI", kind="skill", source="cv", section="Habilidades"),
        ]
    )


def test_english_claim_from_a_spanish_cv_passes_on_its_facts():
    # Seen in a real run: true, but translated, so the text never "looks like" the CV.
    letter = "Dear team,\nI coordinated a team of 6 field technicians working 14x7 shifts.\nBest regards, Laura"
    report = validate_pack(_pack([], skills=[], letter=letter), _spanish_corpus())
    assert report.flags == 0


def test_translated_claim_with_an_invented_name_is_still_flagged():
    letter = "Dear team,\nI coordinated a team of 6 field technicians at Chevron working 14x7 shifts.\nBest regards, Laura"
    report = validate_pack(_pack([], skills=[], letter=letter), _spanish_corpus())
    assert report.flags == 1


# --- Hueco 3: lo que viene de la oferta no es una invención ----------------------


def test_job_fact_taken_from_the_posting_is_not_flagged():
    letter = (
        "Dear team,\nI am based in Berlin, and your team works within 3 hours of Eastern Time, "
        "which we should discuss early.\nBest regards, Jane"
    )
    posting = "Fully remote. You must work within 3 hours of Eastern Time (USA/Canada)."
    without = validate_pack(_pack([], skills=[], letter=letter), _remote_corpus())
    with_posting = validate_pack(_pack([], skills=[], letter=letter), _remote_corpus(), job_description=posting)
    assert without.flags == 1  # the old false alarm
    assert with_posting.flags == 0


def test_experience_claim_copied_from_the_posting_is_still_flagged():
    # The posting can describe the job, never prove what the candidate did.
    letter = "Dear team,\nI have 5 years leading Rails 8 teams.\nBest regards, Jane"
    posting = "We need 5 years leading Rails 8 teams."
    report = validate_pack(_pack([], skills=[], letter=letter), _remote_corpus(), job_description=posting)
    assert report.flags == 1


def test_job_sentence_with_an_invented_fact_is_still_flagged():
    letter = "Dear team,\nYour Houston office and its 40 rigs sound like a great place to grow.\nBest regards, Jane"
    posting = "Production engineer for our Bogota office."
    report = validate_pack(_pack([], skills=[], letter=letter), _remote_corpus(), job_description=posting)
    assert report.flags == 1


def test_compositional_letter_claim_passes_via_pair():
    """Phase 3 #9: a true sentence assembled from two corpus items is not a fabrication."""
    corpus = CandidateCorpus(
        items=[
            CorpusItem(
                id="cv-summary-001",
                text="1.5 years of experience as a Data Analyst at BrightRetail Inc.",
                kind="summary",
                source="cv",
                section="Summary",
            ),
            CorpusItem(
                id="cv-bullet-001",
                text="Built forecasting models for retail demand planning.",
                kind="bullet",
                source="cv",
                section="Experience",
            ),
        ]
    )
    letter = (
        "Dear team,\n"
        "With 1.5 years of experience as a Data Analyst at BrightRetail Inc, I built forecasting models for retail demand.\n"
        "Kind regards, Jane"
    )
    pack = _pack([], skills=[], letter=letter)
    report = validate_pack(pack, corpus)
    assert report.flags == 0


# --- Dec 2026 rule: figures and names are strict, wording (and language) is soft ---

SPANISH_CV = """\
Laura Ospina
Bogot\u00e1, Colombia  |  laura@example.com  |  Espa\u00f1ol

Perfil
Ingeniera de Petr\u00f3leos con 7 a\u00f1os de experiencia.

Habilidades
bombeo electrosumergible (BES), PIPESIM, Excel.

Experiencia
Ingeniera de Producci\u00f3n, Llanos Andinos (2021-2026)
- Optimic\u00e9 35 pozos con bombeo electrosumergible y aument\u00e9 la producci\u00f3n en 8%.
- Dict\u00e9 inducciones de seguridad a contratistas.
"""


def _es_corpus():
    return build_corpus(SPANISH_CV)


def _ref(corpus, fragment: str) -> str:
    return next(i.id for i in corpus.items if fragment in i.text)


def _bullet_flags(text: str, fragment: str):
    corpus = _es_corpus()
    bullet = TailoredBullet(text=text, corpus_ref=_ref(corpus, fragment))
    return validate_pack(_pack([bullet], skills=["Excel"]), corpus, cv_text=SPANISH_CV)


def test_translated_bullet_with_the_same_figures_passes():
    # Spanish CV, English bullet: letter similarity is low (~0.5) but every fact is true.
    report = _bullet_flags(
        "Optimized 35 wells with electrosubmersible pumping (BES), increasing field production by 8%.", "35 pozos"
    )
    assert report.flags == 0


def test_a_changed_figure_is_flagged_even_when_the_wording_is_close():
    report = _bullet_flags("Optimized 53 wells with electrosubmersible pumping, increasing production by 8%.", "35 pozos")
    assert report.flags == 1
    assert "53" in report.flagged[0].reason


def test_a_figure_moved_from_another_bullet_is_flagged():
    # "8%" belongs to the wells bullet; claiming it on the inductions bullet is an invention.
    report = _bullet_flags("Delivered safety inductions to contractors, cutting incidents by 8%.", "inducciones")
    assert report.flags == 1


def test_an_invented_tool_name_is_flagged():
    report = _bullet_flags("Optimized 35 wells with SAP S4 pumping dashboards, increasing production by 8%.", "35 pozos")
    assert report.flags == 1
    assert "sap" in report.flagged[0].reason


def test_bullet_without_figures_passes_when_it_resembles_its_item_across_languages():
    assert _bullet_flags("Delivered safety inductions to contractors.", "inducciones").flags == 0


def test_bullet_without_figures_pointing_at_an_unrelated_item_is_flagged():
    assert _bullet_flags("Managed the company payroll and annual budget.", "inducciones").flags == 1


LETTER_OWN_CLAIM = "I have seven years of experience as a petroleum engineer in Colombia."


def test_location_in_the_cv_header_grounds_a_letter_claim():
    corpus = _es_corpus()  # the header ("Bogota, Colombia") is not a corpus item
    pack = _pack([], skills=["Excel"], letter=f"Dear team,\n{LETTER_OWN_CLAIM}\nBest, Laura")
    assert validate_pack(pack, corpus).flags == 1  # without the CV text it cannot be grounded
    assert validate_pack(pack, corpus, cv_text=SPANISH_CV).flags == 0


def test_years_written_in_letters_are_checked_as_numbers():
    corpus = _es_corpus()
    ok = _pack([], skills=["Excel"], letter="Dear team,\nI have seven years of experience as a petroleum engineer.\nBest, Laura")
    bad = _pack([], skills=["Excel"], letter="Dear team,\nI have ten years of experience as a petroleum engineer.\nBest, Laura")
    assert validate_pack(ok, corpus, cv_text=SPANISH_CV).flags == 0
    assert validate_pack(bad, corpus, cv_text=SPANISH_CV).flags == 1


# --- Admissions of a gap are not claims -------------------------------------------


def _letter_flags(sentence: str) -> int:
    pack = _pack([], skills=["Excel"], letter=f"Dear team,\n{sentence}\nBest, Laura")
    return validate_pack(pack, _es_corpus(), cv_text=SPANISH_CV).flags


def test_admitting_a_lack_of_experience_is_not_flagged():
    assert _letter_flags("No tengo experiencia documentada en React, TypeScript ni CSS.") == 0
    assert _letter_flags("I have no experience in React or TypeScript.") == 0
    assert _letter_flags("I do not have experience with SAP.") == 0


def test_an_admission_followed_by_a_made_up_claim_is_still_checked():
    assert _letter_flags("I have no React experience, but I managed Kubernetes clusters at Ecopetrol.") == 1
    assert _letter_flags("No tengo experiencia en React, aunque lideré un equipo de 30 ingenieros en Ecopetrol.") == 1
    assert _letter_flags("I have no experience in sales and I led a team of 30 engineers.") == 1  # a figure: always checked


def test_a_claim_that_merely_contains_a_negation_is_still_checked():
    assert _letter_flags("I managed Kubernetes clusters at Ecopetrol and had no downtime.") == 1
