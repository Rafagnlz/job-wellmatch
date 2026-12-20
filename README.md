# 🛢️💧 Job WellMatch

**An AI agent that runs a job search for you: it finds openings, scores each one 0-100 against your CV with honest gaps, writes a tailored CV and cover letter for the best ones, and tracks everything on its own. You review and press "Apply". It never sends anything for you.**

Built first for a friend who works in oil and gas (hence the name: *well* as in oil well, *match* as in fit score). Nothing in it is oil-specific: the roles it searches come from whatever CV you upload. The interface is in Spanish (the first user is Colombian); the agent reads and writes CVs in the CV's own language.

![Search results ranked by fit](docs/screenshot-1-buscar.jpg)

## What it does

| Step | What happens |
|---|---|
| **1. Read the CV** | Upload a PDF. An LLM extracts a structured profile (roles, skills, years, languages, cities). |
| **2. Search** | JSearch (a Google-for-Jobs aggregator) with Remotive as fallback. The agent writes queries in the local language of the country. |
| **3. Score** | Every posting gets a 0-100 fit score, the skills that match and the gaps, in plain words. |
| **4. Tailor** | For the postings you pick, it writes a cover letter and a CV, as **PDF and Word**. Every sentence is checked against your real CV by a validator (see below). |
| **5. Track** | SQLite tracker nobody types into: *new → prepared → applied → interview*. A job found twice never resets your progress. |
| **6. Follow up** | Applications with no answer after 7 days appear in a tab, with a ready-made follow-up email saved as a **Gmail draft** and a LinkedIn link to find the recruiter. |

| Tailored letter, honest about gaps | Follow-up after 7 days |
|---|---|
| ![Tailored cover letter](docs/screenshot-3-carta.jpg) | ![Follow-up tab](docs/screenshot-6-seguimiento.jpg) |

More screenshots: [CV and honesty note, PDF/Word download](docs/screenshot-4-cv.jpg) · [Mis ofertas tracker](docs/screenshot-5-mis-ofertas.jpg) · [support-mode notice](docs/screenshot-7-soporte.jpg).

> **About these screenshots.** They use a *fictional* CV (`data/fixture_cvs/petro_produccion_co.pdf`, "Laura Ospina Restrepo") and no JSearch key, so the postings come from **Remotive**, which is almost all tech jobs. That is why an oil-and-gas engineer scores about 10 on the best of them: the low scores are the agent being right, not a bug. With a JSearch key the same CV gets real petroleum postings.

## How it works

![Flow diagram (labels in Spanish)](docs/flujo.png)

The agent is a [LangGraph](https://github.com/langchain-ai/langgraph) graph (extract profile → search → rank → tailor → validate), wrapped by a daily runner and a Gradio app with three tabs: **Buscar** (search), **Mis ofertas** (saved and ready to apply) and **Seguimiento** (follow-ups).

## Design decisions

- **Runs on your own Claude subscription, no API key.** `LLM_PROVIDER=claude_cli` (default) sends every LLM call through `claude -p` (Claude Code in non-interactive mode, Haiku by default) using the login the PC already has. There is no API bill and no key to leak. `anthropic_api` is still available. It is a personal-use setup: it relies on your own Claude Code login, so check Anthropic's current terms before you let other people use it through your account.
- **It never sends anything.** Emails are only ever created as **Gmail drafts** (OAuth scope `gmail.compose`); you read them and press Send yourself. Applications are not automated either: LinkedIn, Indeed and Upwork forbid it in their terms, and a CV nobody reviewed is a bad first impression. *Human-in-the-loop by design.*
- **A validator against invented facts: strict on what cannot be invented, soft on wording.** Every number and capitalized name in a tailored CV bullet or cover-letter sentence (35, 20%, BES, ISO 45001, a company, a tool) must exist in the CV, and the figures must come from *that* bullet, so a number moved from one achievement to another is flagged too. How the sentence is worded, or in which language, is not what is checked: numbers and names survive translation, and "seven years" is read as 7. Anything that does not trace is shown in an orange warning before you send. *A deterministic grounding check first, free and the same every time.* **A lesson from the first demo:** the first version judged bullets by text similarity to the original line. With a Spanish CV and an English letter it flagged 6 sentences that were all true (similarity 0.47-0.55), and a warning that is wrong every time teaches people to ignore it. The check was rebuilt around figures and names; a regression test replays that exact case (0 false alarms) next to cases that must be flagged (a changed figure, a moved figure, an invented tool, "ten years"). **A second reading for what is left.** Words cannot be compared across languages ("Nodal analysis" is "Análisis nodal"), so anything the word check flags gets one extra model call that judges the *meaning*, under three guards: a statement with a figure that is not in the CV is never sent (figures are not up for discussion); "supported" only counts with a passage the model must copy from the CV word for word, which the code then checks is really there and carries the figures; and if the call fails the flags stay as they were. A clean application costs no extra call. **Known limit:** an invented claim with no numbers or names (for example "led the department") can still pass the word check.
- **The CV is adapted to each posting, within the facts.** The tailor writes the posting's own wording where the CV says the same thing (the posting asks for "field crews", the CV says "team of 6 field technicians": it writes "coordinated field crews (6 technicians)"), puts the bullets and skills that answer the requirements first, and writes the summary for that role. It never uses a posting term for something the CV does not back, and gaps go to a separate honesty note, never into the CV. The first version of this prompt had been tuned only against the invention check, so it copied the CV almost word for word: `scripts/run_tailoring_gain.py` measured the share of the posting's terms present in the CV at **0.89 before and 0.89 after**, with the order of bullets unchanged. With the two new rules it is **0.89 before and 1.00 after** (two runs, the same on the strong-fit posting), with no term the CV does not back and no validator flag on that posting. One fictional CV, three postings and term lists written by hand: an indication, not a benchmark.
- **The language of the CV or of the postings must not change the outcome.** Instead of letting the model pick a language each time (it did, differently on every run), the code decides it: text *for the candidate* (fit explanation, gaps, honesty note) is always in the interface language (`UI_LANGUAGE`, Spanish by default); documents *for the employer* (cover letter, CV headline, summary, bullets) are in the language of the posting, whatever the CV's language; names, acronyms, tools and employers are copied exactly as in the CV, never translated. `scripts/run_language_matrix.py` checks it end to end (see *Evaluation*).
- **Scores remember which CV made them.** Each saved score stores a fingerprint of the CV it was computed from. Upload a different CV and *Mis ofertas* warns you the scores are stale and offers **Re-puntuar** (re-score) with the agent's own ranker, keeping your progress. *Cache invalidation, applied to model outputs.*
- **Failures are never silent.** If a run fails, the app shows it in red with the reason. If tracing breaks, the search still works.
- **Your data stays on your PC.** CV, tracker database and generated packs are git-ignored and never leave the machine, except for the text sent to the model. The one exception is opt-in and never silent: see *The owner's side* below.

## Evaluation

Run with `uv run python scripts/run_local_eval.py --yes` **twice on 18 Dec 2026** (provider `claude_cli`, judge `claude-cli:haiku`, 8 Claude calls each). It scores the real agent nodes with the same metrics the project's Opik experiments use, on **one fictional CV and three fictional postings**. Run 1 used the earlier similarity-based validator; run 2, a few hours later, the current one.

| Stage | Run 1 | Run 2 |
|---|---|---|
| Profile extraction (field accuracy vs a hand-checked label) | 0.76 (`seniority` = 0.00, `locations` = 0.33) | **0.99** (weakest: `skills` = 0.96) |
| Ranking: score inside the expected band | 3 of 3 (84, 42, 3) | 3 of 3 (85, 50, 3) |
| Ranking: quality of the explanation (LLM judge, 0-1) | 0.80 / 0.80 / 0.60 | 0.70 / 0.80 / 0.70 |
| Tailoring: fabrication rate (deterministic validator) | 0.00 (0 of 23 claims) | 0.00 (0 of 21 claims) |
| Tailoring: hallucination on the cover letter (LLM judge) | 0.02 | 0.03 |
| Tokens (input / output) | 77,411 / 19,925 | 75,260 / 17,700 |

The extraction score moved from 0.76 to 0.99 between two runs of the same code on the same CV: **the model is not deterministic**, so a single run proves little. Treat every number here as one sample.

Read it with care: it is a **small smoke test, not a benchmark**. Three postings and one CV cannot rank models; they catch regressions in the wiring and in the prompts. The full report is written to `reports/local_eval_petro.json` when you run it.

### Does language change the result?

`uv run python scripts/run_language_matrix.py --yes --repeats 3` runs the real steps on the same facts in two languages: the fictional CV in Spanish and in English, against the same three postings in Spanish and in English (4 combinations, 3 repeats each, about 22 Claude calls). Last run, 19 Dec 2026:

| CV | Postings | Fit score: strong / medium / weak (mean of 3) | Seniority extracted (3 runs) | Texts for the candidate | Letter and CV | Validator flags |
|---|---|---|---|---|---|---|
| ES | ES | 88.0 / 42.3 / 2.7 | senior ×3 | Spanish | Spanish | 0 |
| ES | EN | 85.0 / 50.7 / 2.7 | senior ×3 | Spanish | English | 1 |
| EN | ES | 87.3 / 41.7 / 2.7 | senior ×3 | Spanish | Spanish | 0 |
| EN | EN | 86.0 / 41.7 / 3.0 | senior ×3 | Spanish | English | 0 |

- **Scores:** the gap between languages is 3, 9 and 0.3 points. The run-to-run noise of the *same* combination is up to 20 points on the borderline posting, so a difference of that size cannot be blamed on language. A small run is evidence of no *detectable* effect, not a proof of none.
- **Languages:** all 4 combinations follow the rule.
- **Made-up claims:** three lies injected into a real application (an invented skill, a sentence with a false figure, an invented tool) were still flagged after the second reading, in both languages.
- **The one flag** is a sentence claiming availability "including in Yopal", which the CV does not say: a legitimate flag, not a language artifact.

What this run found and fixed, in the order it happened: the model chose the language of every text at random; a Spanish letter written from an English CV was flagged because it translated acronyms ("ESP" became "BES"); the model translated skill names that the word check then could not find; and the extracted seniority of the same 7-year CV flipped between `senior` and `mid` about half the time in *both* languages (moving some scores by up to 15 points), until the extraction prompt got an explicit years-based rule.

## Tracing with Opik

If you set `OPIK_API_KEY`, every run is traced in [Opik](https://www.comet.com/docs/opik) (per-source spans, the `claude -p` calls with model and tokens, cost where the provider reports one). Tracing with `claude -p` was verified end to end against Opik's cloud on 19 Dec 2026 (traces of two simulated installations, one project each, with model, tokens and duration per step). The app passes the key and project to the SDK through the process environment only, so it never writes anyone's `~/.opik.config`. Opik is optional: without keys the app works the same.

## The owner's side: seeing your users' runs

The product has two sides: the person who **uses** the app and the person who **built and supports** it. For the second one there is a **support mode**: when you install the app on someone else's PC, their runs go to *your* Opik workspace, one project per person (`wellmatch-<name>`), so you can see what happened when something fails, which step was slow and how many tokens it cost. The installer enables it with `-SupportProject <name>` and you paste your Opik key by hand (the script never asks for or stores keys).

Because the traces include the text sent to the model (the CV and the postings), it is **informed and visible by design**: the app shows a permanent notice, "Modo soporte activo", saying the installer can see their searches and texts and how to turn it off (`OPIK_ENABLED=false`). It is meant to be used only with the person's permission. Details and the open questions (retention, and a separate workspace for the key) are in [`docs/SOPORTE.md`](docs/SOPORTE.md). Your evaluation work, independent of any user, is the local evaluation and the language matrix above, an Opik experiment that compares the same CV in both languages (`scripts/log_language_eval_to_opik.py`), and the original experiment suite in `scripts/run_evals.py`. In a real check of this setup, one traced run showed a step that took 174 s against about 20 s in the others, and the trace pointed at the model call, not at the code.

## Quick start (Windows)

You need: **Windows 10/11**, a paid **Claude plan with Claude Code installed and logged in**, and optionally a free-tier JSearch (OpenWeb Ninja) key. Full step-by-step guide for non-technical people (Spanish): [INSTALAR.md](INSTALAR.md).

```powershell
git clone <this repo>; cd job-wellmatch
.\scripts\install_windows.ps1 -Schedule   # installs uv + dependencies, creates .env, schedules the 7:30 run
```

Then double-click `Abrir Job WellMatch.bat` (or run `uv run python -m job_scout.app`), upload a CV, tick your cities and press **Buscar ofertas**.

**Works with no key at all:** the app, CV reading, scoring, tailoring, PDF/Word files, tracker and follow-up text (needs only the Claude login). **Needs a key or setup:** real local job postings (JSearch key; without it you only get Remotive and a small offline sample), Gmail drafts (Google OAuth client), Opik traces (Opik key).

## Tests

`uv run pytest` → **256 passed, 1 skipped** (the skip is the optional LaTeX renderer). No network or keys needed: LLM steps are faked, so the tests check the wiring (idempotent recording, cost cap, visible failures, never touching the real data folder), not the model.

## Honest limits

- **No auto-apply**, on purpose (see above).
- **Spanish and English only.** Language detection counts common words of those two languages; other languages are not supported yet.
- **The ranker is noisy on borderline postings** (up to 20 points between repeats of the same input), and the language check ran on one fictional CV and three postings.
- **No official LinkedIn job search** exists for individuals; coverage comes from aggregators. How well they cover a profession in a given country must be checked with a real search (JSearch found real oil-and-gas jobs in Colombia in Spanish and returned 0 for the same query in English).
- **Gmail drafts** are covered by unit tests with a stub; they have not yet been exercised against a live Gmail account.
- **Windows only** for now (the installer and launcher). The Python code itself is portable.
- It does not read your inbox to detect replies: you change an application's status with one click.

## Credits and license

Forked from [observable-job-agent](https://github.com/jamwithai/observable-job-agent) by **Jam with AI** (MIT), release `part3.0`: the LangGraph agent, ranking, tailoring, fabrication validator and Opik instrumentation come from there. Its original README is kept in [`docs/UPSTREAM_README.md`](docs/UPSTREAM_README.md). Added here: the tracker, daily run, three-tab app, PDF/Word CVs, Gmail follow-up drafts, the `claude -p` provider, local evaluation, and the Windows installer.

MIT. Original work © 2026 Jam with AI; additions © 2026 Rafael Gonzalez. See [LICENSE](LICENSE).
