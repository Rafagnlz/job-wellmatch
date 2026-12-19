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

More screenshots: [validator warning](docs/screenshot-2-validador.jpg) · [CV and honesty note, PDF/Word download](docs/screenshot-4-cv.jpg) · [Mis ofertas tracker](docs/screenshot-5-mis-ofertas.jpg).

> **About these screenshots.** They use a *fictional* CV (`data/fixture_cvs/petro_produccion_co.pdf`, "Laura Ospina Restrepo") and no JSearch key, so the postings come from **Remotive**, which is almost all tech jobs. That is why an oil-and-gas engineer scores about 10 on the best of them: the low scores are the agent being right, not a bug. With a JSearch key the same CV gets real petroleum postings.

## How it works

![Flow diagram (labels in Spanish)](docs/flujo.png)

The agent is a [LangGraph](https://github.com/langchain-ai/langgraph) graph (extract profile → search → rank → tailor → validate), wrapped by a daily runner and a Gradio app with three tabs: **Buscar** (search), **Mis ofertas** (saved and ready to apply) and **Seguimiento** (follow-ups).

## Design decisions

- **Runs on your own Claude subscription, no API key.** `LLM_PROVIDER=claude_cli` (default) sends every LLM call through `claude -p` (Claude Code in non-interactive mode, Haiku by default) using the login the PC already has. There is no API bill and no key to leak. `anthropic_api` is still available. It is a personal-use setup: it relies on your own Claude Code login, so check Anthropic's current terms before you let other people use it through your account.
- **It never sends anything.** Emails are only ever created as **Gmail drafts** (OAuth scope `gmail.compose`); you read them and press Send yourself. Applications are not automated either: LinkedIn, Indeed and Upwork forbid it in their terms, and a CV nobody reviewed is a bad first impression. *Human-in-the-loop by design.*
- **A validator against invented facts.** Every claim in the tailored CV and letter is matched against the CV text; anything that cannot be traced is shown in an orange warning before you send. It is deliberately strict: in the screenshot above it flagged 6 sentences that were *true* but rewritten too far from the original wording (similarity below 0.65). It is better to over-warn than to let a made-up number reach a recruiter.
- **Scores remember which CV made them.** Each saved score stores a fingerprint of the CV it was computed from. Upload a different CV and *Mis ofertas* warns you the scores are stale and offers **Re-puntuar** (re-score) with the agent's own ranker, keeping your progress. *Cache invalidation, applied to model outputs.*
- **Failures are never silent.** If a run fails, the app shows it in red with the reason. If tracing breaks, the search still works.
- **Your data stays on your PC.** CV, tracker database and generated packs are git-ignored and never leave the machine, except for the text sent to the model.

## Evaluation

Run with `uv run python scripts/run_local_eval.py --yes` on **18 Dec 2026** (provider `claude_cli`, judge `claude-cli:haiku`, 8 Claude calls, 77,411 input / 19,925 output tokens). It scores the real agent nodes with the same metrics the project's Opik experiments use, on **one fictional CV and three fictional postings**:

| Stage | Result |
|---|---|
| Profile extraction (field accuracy vs a hand-checked label) | **0.76** (7 fields; weakest: `seniority` = 0.00, `locations` = 0.33) |
| Ranking: score inside the expected band | **3 of 3** (84 in [70,100], 42 in [40,75], 3 in [0,20]) |
| Ranking: quality of the explanation (LLM judge, 0-1) | 0.80 / 0.80 / 0.60 |
| Tailoring: fabrication rate (deterministic validator) | **0.00** (0 of 23 claims could not be grounded) |
| Tailoring: hallucination on the cover letter (LLM judge) | **0.02** |

Read it with care: it is a **small smoke test, not a benchmark**. Three postings and one CV cannot rank models; they catch regressions in the wiring and in the prompts. The full report is written to `reports/local_eval_petro.json` when you run it.

## Tracing with Opik

If you set `OPIK_API_KEY`, every run is traced in [Opik](https://www.comet.com/docs/opik) (per-source spans, the `claude -p` calls with model and tokens, cost where the provider reports one). The `claude -p` tracing was verified against a local stand-in server; no cloud Opik screenshot is included yet. Opik is optional: without keys the app works the same.

## Quick start (Windows)

You need: **Windows 10/11**, a paid **Claude plan with Claude Code installed and logged in**, and optionally a free-tier JSearch (OpenWeb Ninja) key. Full step-by-step guide for non-technical people (Spanish): [INSTALAR.md](INSTALAR.md).

```powershell
git clone <this repo>; cd job-wellmatch
.\scripts\install_windows.ps1 -Schedule   # installs uv + dependencies, creates .env, schedules the 7:30 run
```

Then double-click `Abrir Job WellMatch.bat` (or run `uv run python -m job_scout.app`), upload a CV, tick your cities and press **Buscar ofertas**.

**Works with no key at all:** the app, CV reading, scoring, tailoring, PDF/Word files, tracker and follow-up text (needs only the Claude login). **Needs a key or setup:** real local job postings (JSearch key; without it you only get Remotive and a small offline sample), Gmail drafts (Google OAuth client), Opik traces (Opik key).

## Tests

`uv run pytest` → **224 passed, 1 skipped** (the skip is the optional LaTeX renderer). No network or keys needed: LLM steps are faked, so the tests check the wiring (idempotent recording, cost cap, visible failures, never touching the real data folder), not the model.

## Honest limits

- **No auto-apply**, on purpose (see above).
- **No official LinkedIn job search** exists for individuals; coverage comes from aggregators. How well they cover a profession in a given country must be checked with a real search (JSearch found real oil-and-gas jobs in Colombia in Spanish and returned 0 for the same query in English).
- **Gmail drafts** are covered by unit tests with a stub; they have not yet been exercised against a live Gmail account.
- **Windows only** for now (the installer and launcher). The Python code itself is portable.
- It does not read your inbox to detect replies: you change an application's status with one click.

## Credits and license

Forked from [observable-job-agent](https://github.com/jamwithai/observable-job-agent) by **Jam with AI** (MIT), release `part3.0`: the LangGraph agent, ranking, tailoring, fabrication validator and Opik instrumentation come from there. Its original README is kept in [`docs/UPSTREAM_README.md`](docs/UPSTREAM_README.md). Added here: the tracker, daily run, three-tab app, PDF/Word CVs, Gmail follow-up drafts, the `claude -p` provider, local evaluation, and the Windows installer.

MIT. Original work © 2026 Jam with AI; additions © 2026 Rafael Gonzalez. See [LICENSE](LICENSE).
