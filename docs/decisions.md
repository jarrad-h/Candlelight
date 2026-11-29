# Decisions

Append-only. Newest at the bottom. Each entry: date, decision, why, alternatives rejected. Cite requirement IDs in the heading where they apply.
The spec says *what*; this file says *why*, so nobody (human or Claude) re-litigates a settled call. When a decision is replaced, add a new entry and mark the old heading "— superseded by <date/title>"; don't delete it.

## YYYY-MM-DD — Engine and language: Godot {{ENGINE_VERSION}}, GDScript throughout
Why: free, light, good 2D; one language keeps Claude's output consistent.
Rejected: C# (heavier tooling, split language).

## YYYY-MM-DD — Data format: JSON definitions with readable string IDs
Why: hand-editable, diffable, hot-reloadable; explicit references. Later files with the same ID override earlier ones (base → mods), from day one.

## YYYY-MM-DD — Workflow: repo is the single source of truth; Claude Code is the primary surface
Why: design, build, test and playtest notes all land against the repo, so any machine or session can resume from it. Chat-only agreements get lost.

## YYYY-MM-DD — Pin Godot {{ENGINE_VERSION}} and GUT <version>
Why: different engine versions rewrite project and scene files; every machine must match.

<!-- Template:
## YYYY-MM-DD — <Decision in one line> (IDs)
<What was decided, in a sentence or two.>
Why: <reason>.
Rejected: <alternative> (<why not>).
-->
