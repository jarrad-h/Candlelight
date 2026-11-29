---
name: design
description: Use when Jarrad wants to discuss, change or add game design for Candlelight (new features, requirement changes, scope questions, "should X work like Y?"), before any code is written.
---

# Design session

Design lives in `docs/spec.md` (add `docs/phaseN-spec.md` files as phases grow; the newest is current). Decisions live in `docs/decisions.md`.

1. Read the current spec, any earlier phase specs it builds on, and `docs/decisions.md` in full before answering.
2. Talk it through. Offer options with trade-offs when the choice is genuinely open; recommend one. Reference a good human GM at the table where it helps, but Candlelight is not a 1:1 copy.
3. Don't edit code in this skill. If the conversation drifts into implementation, finish the design point first.
4. Only an explicit answer counts as agreement. If any question is still open, including one he asked you to explain, lay out the options with a recommendation and wait; don't proceed on "unless you say otherwise".
5. When Jarrad agrees to a change:
   - Edit the spec that owns the requirement, using the existing ID scheme (C, E, H, N, V, A, K, S, D). New IDs take the next number in their group. Never renumber or reuse an ID; mark dropped ones `~~X7~~ (dropped YYYY-MM-DD: reason)`.
   - If it moves work between milestones, update the Milestones section.
   - If it changes a data shape, note the new fields for `data/README.md` (the build adds validation and defaults).
   - Append to `docs/decisions.md`: date, decision, why, alternatives rejected. Mark superseded entries rather than deleting them.
6. Show a short diff summary of what changed in the spec, then commit `spec: <summary>`.
