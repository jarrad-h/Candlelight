# Game project starter kit (Claude Code)

Generic versions of the workflow files from Terminal Velocity, ready to drop into a new game repo and tailor. Delete this file once the project is set up.

## What's in here

| Path | What it does |
| --- | --- |
| `CLAUDE.md` | The rules Claude reads every session: sources of truth, how we work, hard rules, layout, conventions, checking work |
| `README.md` | Player-facing readme (how to run, controls) |
| `SETUP.md` | One-off machine setup: engine, console exe, MCP, Remote Control, second PC |
| `.claude/settings.json` | Edit hook + pre-approved safe commands |
| `.claude/skills/kickoff/` | **New.** Turns a pitch into the first spec, decisions and milestone list, and fills in the `{{placeholders}}` |
| `.claude/skills/start/` | Begin a session: sync, check the machine, health check, read back where you stopped |
| `.claude/skills/wrap-up/` | End a session: handover note in the devlog, commit, push |
| `.claude/skills/design/` | Design talk only; changes land in the spec + decisions log |
| `.claude/skills/milestone/` | Plan → approve → build in slices → test → review → playtest handover |
| `.claude/skills/playtest/` | Sort feedback into bug / tuning / design change |
| `.claude/agents/code-reviewer.md` | Read-only reviewer run before every playtest handover |
| `docs/spec.md` | Requirements with stable IDs, scope table, architecture, milestones |
| `docs/decisions.md` | Append-only "why" log |
| `docs/devlog.md` | Per-milestone log with the "Stopped at / Next step" handover |
| `docs/art/art-direction.md` | Art bible template (style, palette, scale rule, pipeline, handoff) |
| `docs/briefs/tool-brief-template.md` | Template for briefing Claude to build an in-repo tool (editor, designer) |
| `data/README.md` | Data schema doc: units, IDs, mod override, validation, field tables |
| `tools/check.py` | One health check: JSON parses, import, unit tests, smoke, scenario. GREEN/RED |
| `tools/hooks/post_edit.py` | After every edit: JSON must parse; scripts get a parse check |
| `.gitignore`, `.gitattributes` | Godot 4 defaults |

Defaults assume **Godot 4 + GDScript + GUT + JSON data**, because that's what has worked. For another engine, change `CLAUDE.md`, `SETUP.md`, the reviewer's pitfalls list, and the `CONFIG` block at the top of `tools/check.py` and `tools/hooks/post_edit.py`.

## Drop it in

1. Create the repo, then copy everything here into its root (merge `.claude/`, `docs/`, `tools/`, `data/`).
2. Open Claude Code in the repo and paste:

```
New game project. Read KIT_README.md, CLAUDE.md and every file under .claude/.
Run the kickoff skill: interview me about the game, then fill in the {{placeholders}}
across the kit, draft docs/spec.md, seed docs/decisions.md and list the milestones.
Ask your questions in one batch with a proposed default for each. Don't write game code yet.
```

3. After kickoff, run `SETUP.md` steps on each machine, then "/milestone 1".

## Placeholders to fill (kickoff does this)

`{{GAME_NAME}}` · `{{ONE_LINE_PITCH}}` · `{{GENRE_REFERENCE}}` (e.g. "EV Nova") · `{{OWNER}}` (your name) · `{{ENGINE_VERSION}}` (exact pinned build, release-tag form e.g. `4.7.2-stable`) · `{{MS_PREFIX}}` (branch/commit prefix, e.g. `m`) · `{{DATA_TYPES}}` · `{{UNITS}}` · `{{CORE_ARCH_RULES}}` · `{{REQ_GROUPS}}` (ID letters, e.g. F = flight, C = combat) · `{{PROJECT_PATH}}` · `{{CURRENT_PHASE}}` (e.g. "Phase 1 — prototype") · `{{CORE_DECISIONS_SUMMARY}}` (the reviewer's one-line list of settled calls)

Search for any left over: `grep -rn "{{" --include=*.md --include=*.json --include=*.py .`

## Lessons baked in (from Terminal Velocity)

- **Explicit confirmation only.** "I'll go with X unless you say otherwise" is not agreement; open questions block code.
- **Check-in rule.** A fix 30–45 min over plan, a second failed approach, or a cause that's really a design constraint → stop and offer options instead of grinding (one fix once ate 3 hours silently).
- **Tuning is data.** Feel feedback changes JSON, never code; missing field → add field + validation + documented default.
- **Future-proof data shapes.** Simple rule now, structured so a richer rule slots in later without a format change.
- **Nothing lives only in chat.** Design agreed in conversation hits the spec and decisions log the same session.
- **Devlog handover travels between machines;** session history doesn't.
- **Verify, don't guess.** GREEN check plus a clean run, not "it should work". Godot's `--quit` exits 0 after script errors, so the check reads output.
- **Debug tools ship with the milestone that needs them,** through one DebugCommands autoload that tests can drive too.
- **Requirement IDs never renumber;** dropped ones are struck through with a date and reason.
