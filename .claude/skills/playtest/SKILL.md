---
name: playtest
description: Use when Jarrad reports how Candlelight played, felt or broke (playtest notes, bugs, "X is too slow", "Y feels weak"), including rough notes typed from a phone, or says a milestone is good.
---

# Process playtest notes

1. Sort each note into one of:
   - **Bug** — behaviour contradicts the spec. Fix it on the current branch (the `milestone` skill's build steps, with a regression test where the logic is testable).
   - **Tuning** — a number, budget, tier or prompt feels wrong. Change `data/` or `prompts/` only, never code, and say which file and value changed and by how much (old → new). If the value isn't in data yet, that's a small code change to add the field (validation + `data/README.md` default), then tune it.
   - **Design change** — the spec itself should change. Don't implement yet; hand over to the `design` skill. Never build an option Jarrad hasn't explicitly picked.
2. Repeat back the sorted list before acting if any note is ambiguous.
   - Fix the quick notes first and commit them.
   - If a note turns out not to be quick, follow the check-in rule in the `start` skill: offer fix now, polish pass or a different approach, with a recommendation, instead of iterating silently.
3. Log the session in `docs/devlog.md` under today's date: notes received, what was fixed/tuned (with values), what became a spec change.
4. When Jarrad says the milestone is good: `python tools/check.py` GREEN, merge the branch into `main` with a merge commit, push, and tick the milestone in the spec with the merge date (`✅ (merged YYYY-MM-DD)`).
