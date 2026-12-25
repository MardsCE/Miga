# Installing Miga: instructions for an AI agent

Your user asked you to install Miga: web search and page reading that run on their machine, with no API keys. It needs no Docker, no Python and no
administrator, and everything goes into one folder, `~/.miga`. Follow the steps in order. If something is not as described, stop and tell the
user instead of improvising.

1. **Install it and connect yourself**, and no other agent. Your NAME is one of `claude`, `claude-desktop`, `codex`, `opencode`, `gemini`, `cursor`,
   `vscode`, `hermes`, `openclaw`. If you are none of these, leave NAME out and use the [addresses below](#if-your-name-is-not-in-the-list).
   It downloads about 120 MB: allow several minutes. It has to run on the user's own machine and as their user, with internet access; if your commands run in a sandbox
   or a container, ask the user to run it.
   - **Linux, macOS or WSL:**
     ```bash
     curl -fsSL https://github.com/MardsCE/miga/releases/latest/download/install.sh | sh -s NAME
     ```
   - **Windows, in PowerShell:**
     ```powershell
     $env:MIGA_AGENTS = "NAME"; irm https://github.com/MardsCE/miga/releases/latest/download/install.ps1 | iex
     ```
2. **Check it:** `~/.miga/bin/miga` (on Windows, `~\.miga\bin\miga`) has to say that Miga is running and can search. If it says that it cannot search, tell the user
   what it says about each engine.
3. **Tell the user**, briefly:
   - what the installer said that it changed. In Hermes and OpenClaw it also turns off something that would go around Miga unnoticed
     ([why](https://github.com/MardsCE/miga/blob/HEAD/docs/connect.md#with-one-command));
   - that they have to restart you to see the new tools. Do not restart yourself;
   - that running the same command again updates it;
   - how to undo it: `~/.miga/bin/miga disconnect NAME` gives you back what you had, and `~/.miga/bin/miga uninstall` deletes Miga.

## If your name is not in the list
Add an MCP server to your settings, called `miga`, with the address `http://127.0.0.1:8890/mcp` (streamable HTTP, no key). If the installer printed another
port, use that one. If you only accept commands, run in a container, or prefer Docker: [connect.md](https://github.com/MardsCE/miga/blob/HEAD/docs/connect.md).
