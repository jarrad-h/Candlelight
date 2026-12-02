# Candlelight — Claude Code workflow setup (Windows)

About 20 minutes per machine, once. After this, design, build, test and playtest notes all happen in Claude Code against the repo.

## 1. Install the prerequisites

PowerShell:

```powershell
winget install Python.Python.3.12       # tools/check.py and the edit hook
winget install astral-sh.uv              # backend environment and lockfile
winget install OpenJS.NodeJS.LTS         # frontend (Node 24 LTS)
winget install Git.Git GitHub.cli
python --version; uv --version; node --version   # reopen PowerShell first if not found
```

Claude Code CLI, if `claude --version` isn't recognised:

```powershell
irm https://claude.ai/install.ps1 | iex
# installed but not found? add it to PATH, then reopen PowerShell:
$p = [Environment]::GetEnvironmentVariable('PATH', 'User')
[Environment]::SetEnvironmentVariable('PATH', "$p;$env:USERPROFILE\.local\bin", 'User')
```

## 2. Clone and install

Clone outside OneDrive to `C:\Dev\Candlelight`:

```powershell
gh repo clone jarrad-h/Candlelight C:\Dev\Candlelight
cd C:\Dev\Candlelight
uv sync                          # once the backend exists (m1)
npm --prefix frontend ci         # once the frontend exists (m2); after pulls that change frontend/package-lock.json
```

If PowerShell says `npm.ps1 cannot be loaded because running scripts is disabled on this system`, either use `npm.cmd` in place of `npm` (no settings change), or allow local scripts once for your user: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` (answer `Y`).

## 3. API keys (local only, never committed)

Create `C:\Dev\Candlelight\.env` (git-ignored):

```
ANTHROPIC_API_KEY=...
GEMINI_API_KEY=...        # needed from m6 (asset pipeline)
```

Claude API usage is billed per token on the Anthropic Console account, separately from a claude.ai plan. For Gemini, activate the Google AI Pro developer benefits (Google Developer Program, linked billing) and check that the credits apply to API-key usage before m6.

## 4. Your books

Put your own PDFs in `library/sources/` (git-ignored), e.g. `library/sources/mothership_core.pdf` and `library/sources/another_bug_hunt.pdf`. Copy this folder to each machine yourself; it never goes through GitHub. Cloud sessions don't have it, and work against `data/scenarios/` and test fixtures instead.

## 5. First check

Open Claude Code in the repo and say **"start"**. It runs `python tools/check.py`; stages skip until their files exist.

If this is a brand-new repo, the first milestone session also: creates the uv project and lockfile, the pytest layout and the `debug_commands` module; makes a deliberate JSON typo under `data/` to confirm the edit hook rejects it, then deletes it.

## 6. Turn on Remote Control

In Claude Code: `/config` → enable Remote Control for all sessions. PC sessions then show in the Claude phone app, so playtest notes typed from the couch land in the session that has the repo, tests and running app.

## 7. Other machines

Repeat steps 1–4 and 6 with the same Python and Node versions, clone, say "start". Skills, hooks, tests and docs arrive with the clone; `library/` and `.env` don't.

## Daily loop

| You want to… | Say in Claude Code |
|---|---|
| Begin a session (any PC) | "start" |
| Talk design / change scope | "design: should panic checks interrupt narration?" |
| Build | "/milestone 3" → plan, you approve, it builds, tests, hands you a checklist |
| Report a playtest | "playtest: Narrator too wordy, rolls fine, map didn't update" |
| Ship it | "milestone 3 is good" → check, merge, push, spec ticked |
| Stop / switch PCs | "wrap up" |
