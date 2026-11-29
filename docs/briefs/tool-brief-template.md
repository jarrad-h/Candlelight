# Build <tool name> for Candlelight

<Why the tool exists, in two sentences: what you're tired of describing to Claude, and what the tool lets you do yourself instead.> Your job is the tool, not <the thing downstream of it>.

## Read first
- <Existing tool or editor to reuse: its marker logic, conventions, keyboard scheme and checks. Don't reinvent them.>
- `data/README.md` and one example definition, for conventions.
- Whatever the game's loader does with the file this tool writes, so the tool's checks stay in step with it.

## Where things go
- Tool: `tools/<tool-name>/`, a standalone browser page. Double-click `index.html` and it works: no install, server or build step. Plain JS and canvas (or a route in the Svelte frontend if it needs backend data). Libraries only as pinned versions. Shared code goes in `tools/shared/`, loaded by every tool that needs it; don't fork it.
- Inputs: <where they live; don't assume a path, open from disk>.
- Work on an `art/*` (or `tools/*`) branch and open a PR. Touch only `tools/` and docs.

## Inputs
<Format of what the tool reads, with a short JSON example.>

## Coordinates and units (important)
<Origin, orientation, units, how they map to game px. One example worked through.>

## Must have
- 
## Exports
- <File name, schema version, a JSON example. Must load in the game without edits.>

## Out of scope
- 

## Open question to raise with me, not decide
- 

## Done when
- <Concrete check: "I can build X from scratch in under N minutes, save, and the game loads it with no errors.">
