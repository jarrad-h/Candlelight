# {{GAME_NAME}} — Claude Code workflow setup (Windows)

About 20 minutes per machine, once. After this, design, build, test and playtest notes all happen in Claude Code against the repo.

## 1. Install the prerequisites

PowerShell:

```powershell
winget install OpenJS.NodeJS.LTS        # Godot MCP server (Node 18+)
winget install Python.Python.3.12       # tools/check.py and the edit hook
winget install Git.Git GitHub.cli
node --version; python --version        # reopen PowerShell first if not found
```

Claude Code CLI, if `claude --version` isn't recognised:

```powershell
irm https://claude.ai/install.ps1 | iex
# installed but not found? add it to PATH, then reopen PowerShell:
$p = [Environment]::GetEnvironmentVariable('PATH', 'User')
[Environment]::SetEnvironmentVariable('PATH', "$p;$env:USERPROFILE\.local\bin", 'User')
```

## 2. Pin a Godot path Claude can use headless

Use the **console** build (`Godot_v{{ENGINE_VERSION}}_win64_console.exe`, in the same zip as the normal exe). It prints errors to the terminal, which is how Claude reads them.

```powershell
setx GODOT_PATH "C:\Tools\Godot\Godot_v{{ENGINE_VERSION}}_win64_console.exe"
```

Reopen PowerShell, then: `& $env:GODOT_PATH --version` — must match CLAUDE.md's pin.

## 3. Give Claude eyes on the running game (Godot MCP)

```powershell
claude mcp add godot --scope user -e GODOT_PATH="$env:GODOT_PATH" -- npx -y @coding-solo/godot-mcp
claude mcp list        # 'godot' should show as connected
```

Claude can then launch the project in debug mode and read console output and errors itself. (Optional later: a paid MCP with screenshots and simulated input, once describing visual bugs gets tedious.)

## 4. Clone and first run

Clone outside OneDrive to `{{PROJECT_PATH}}`. Open Claude Code in it and say **"start"**. The first `tools/check.py` run imports the project.

If this is a brand-new repo, the first session also: installs GUT (latest for the pinned Godot) into `addons/gut` and enables it; creates `tests/unit/`, `tests/smoke/smoke.tscn` (boot + spawn everything, no ERROR/WARNING) and the `DebugCommands` autoload; makes a deliberate JSON typo under `data/` to confirm the edit hook rejects it, then deletes it.

## 5. Turn on Remote Control

In Claude Code: `/config` → enable Remote Control for all sessions. PC sessions then show in the Claude phone app, so playtest notes typed from the couch land in the session that has the repo, tests and running game.

## 6. Other machines

Repeat steps 1–3 and 5 with the **same Godot version**, clone, say "start". Skills, hooks, tests and docs arrive with the clone.

## Daily loop

| You want to… | Say in Claude Code |
|---|---|
| Begin a session (any PC) | "start" |
| Talk design / change scope | "design: should X cost time?" |
| Build | "/milestone 3" → plan, you approve, it builds, tests, hands you a checklist |
| Report a playtest | "playtest: X too slow, Y fine, Z got stuck" |
| Ship it | "milestone 3 is good" → check, merge, push, spec ticked |
| Stop / switch PCs | "wrap up" |
