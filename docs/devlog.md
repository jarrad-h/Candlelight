# Devlog

One entry per milestone: what was built (by requirement ID), deviations from the spec and why, known issues, and the key tuning values at the end of the milestone. Newest first. Session wrap-ups and playtest notes go under the milestone they belong to.

---

## Project kickoff (2026-11-29)

### Stopped at / Next step

Stopped at: spec, decisions, scoping snapshot and workflow files tailored for the web stack on `main`; no game code yet.

Next step: run SETUP.md on the Windows PC (Python 3.12, uv, Node 24 LTS, API keys in `.env`, PDFs into `library/sources/`), then plan Milestone 1 on `m1-codex-v0`.

Open questions carried forward:
- Gemini MCP server choice (decide at the start of m6).
- Whether Google AI Pro Cloud credits cover Gemini API-key usage (check before m6).
- *The Haunting of Ypsilon 14* structure vs solo session length (m3).

<!-- Milestone entry template:

## Milestone N: <Name> (dates, merged YYYY-MM-DD)

### Stopped at / Next step
Stopped at: …
Next step: …
Open questions carried forward:
- …

### Built
- **E1–E3:** …
- **D4:** …
- **Tests:** …

### Deviations and why
- …

### Review (code-reviewer) fixes
- …

### What to look at (playtest)
- E2: start a session, `debug force-roll 05`, expect a critical success.

### Known gaps and questions
- …

### Key tuning values
- …

### Cost (from the cost log)
- Session length, turns, total US$, cost per turn, cache-hit rate, escalations, Top step-ups.

### YYYY-MM-DD — Playtest notes (Jarrad)
- Note → bug / tuning (file: old → new) / design change (spec ID)

### YYYY-MM-DD — session wrap-up (<machine>)
Branch: …
Done: …
Stopped at: …
Next step: …
Open questions: …
Check: GREEN | RED (…)
-->
