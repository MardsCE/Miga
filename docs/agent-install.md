# Installing Miga: instructions for an AI agent

Your user asked you to install Miga: web search and page reading that run on their machine, in Docker, with no API keys. Follow the steps in
order. If something is not as described, stop and tell the user instead of improvising.

1. **Check Docker:** `docker version` has to show a server, version 25 or newer. If Docker is missing or stopped, ask the user to install or start
   it (on Windows and macOS, [Docker Desktop](https://docs.docker.com/get-started/get-docker/)); do not install it on your own.
2. **Install and connect yourself**, and no other agent. It downloads two images, Miga's from ghcr.io and SearXNG's from Docker Hub, about 200 MB
   in all: allow several minutes.
   - **Linux, macOS or WSL.** Your NAME is one of `claude`, `claude-desktop`, `codex`, `opencode`, `gemini`, `cursor`, `vscode`, `hermes`,
     `openclaw`. If you are none of these, leave NAME out and connect yourself with the commands below.
     ```bash
     curl -fsSL https://github.com/MardsCE/miga/releases/latest/download/install.sh | bash -s NAME
     ```
   - **Windows, in PowerShell.** Then connect yourself with the commands below.
     ```powershell
     irm https://github.com/MardsCE/miga/releases/latest/download/compose.yml | docker compose -f - up -d --wait
     ```
     If it says that the port is already allocated, another program uses it: run `setx MIGA_PORT 8891` and `$env:MIGA_PORT = 8891`, repeat, and
     use that port in everything below.
3. **Check it:** the address http://127.0.0.1:8890/search?q=wikipedia has to return results (if the installer printed another port, use that
   one). If it returns an error, tell the user what it says.
4. **Tell the user**, briefly: what you changed; that they have to restart you to see the new tools (do not restart yourself); that updating is
   running the same command again; and how to undo it: `~/.miga/install.sh remove NAME`, and `~/.miga/install.sh remove` to stop the service. On
   Windows, that is reverting the commands below and `docker compose -p miga down`.

## Commands by agent
The same on every system. If Miga took another port, write that one instead of 8890.

| agent | command |
|---|---|
| Claude Code | `claude mcp add --scope user --transport http miga http://127.0.0.1:8890/mcp` |
| Codex | `codex mcp add miga --url http://127.0.0.1:8890/mcp` |
| Gemini CLI | `gemini mcp add --scope user --transport http miga http://127.0.0.1:8890/mcp` |
| OpenCode | `opencode mcp add --global miga --url http://127.0.0.1:8890/mcp` |
| VS Code | `code --add-mcp '{"name":"miga","type":"http","url":"http://127.0.0.1:8890/mcp"}'` |
| Any other | its MCP settings, with the address `http://127.0.0.1:8890/mcp`. If it only accepts commands, or runs in a container: [connect.md](https://github.com/MardsCE/miga/blob/HEAD/docs/connect.md) |

**Hermes.** Its home is `~/.hermes`, or `%LOCALAPPDATA%\hermes` on Windows. Create the folder `plugins/miga` in it, and then:

```
docker cp miga-server-1:/app/plugins/hermes/. HERMES_HOME/plugins/miga
hermes plugins enable miga --no-allow-tool-override
hermes config set web.search_backend miga
hermes config set web.extract_backend miga
hermes config set web.keyless_rescue false
```

**OpenClaw** (an old version may not know the two options of the second line: leave them out):

```
docker cp miga-server-1:/app/plugins/openclaw miga-openclaw
openclaw plugins install ./miga-openclaw --force --accept-capabilities
openclaw config set tools.web.search.provider miga
openclaw config set tools.web.fetch.enabled false
```

Before changing a setting of these two, read its value (`hermes config get`, `openclaw config get`) and give it to the user: it is what they
need to undo it. The last line of each turns off something that would go around Miga unnoticed
([why](https://github.com/MardsCE/miga/blob/HEAD/docs/connect.md#with-the-installer)). Tell the user that too.
