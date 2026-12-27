# Connecting an agent

The service has one address, `http://127.0.0.1:8890`, and speaks four formats on it: MCP, SearXNG, Firecrawl and plain HTTP. Whatever your
agent accepts, one of them usually fits without installing anything in the agent.

## With one command
`~/.miga/bin/miga connect NAME` (on Windows, `~\.miga\bin\miga`). Several names at once, or `all` for every agent it finds; the names can also go in the
[command that installs it](../README.md#or-with-one-command). `miga agents` lists the agents of this machine and says which ones are connected, and
`miga disconnect NAME` gives back what that agent had.

| name | what it does | tested with |
|---|---|---|
| `claude` | `claude mcp add`, for your user | Claude Code 2.1.357: connects |
| `claude-desktop` | adds the [command](#mcp-by-command) to `claude_desktop_config.json` | the settings file, and the command as an agent would start it; not the app |
| `codex` | `codex mcp add` | Codex CLI 0.180.0: accepted; no conversation tried |
| `opencode` | `opencode mcp add`, global | OpenCode 2.6.7: accepted; no conversation tried |
| `gemini` | `gemini mcp add`, for your user | Gemini CLI: accepted; no conversation tried |
| `cursor` | adds the address to `~/.cursor/mcp.json` | the settings file only |
| `vscode` | adds the address to the `mcp.json` of your user | the settings file only |
| `hermes` | our plugin becomes the backend of `web_search` and `web_extract` | Hermes 1.0.8, with whole conversations |
| `openclaw` | our plugin becomes the backend of `web_search`, and adds `local_web_read` | OpenClaw 2026.12.18 and 2026.2.17, with whole conversations. The older one gets `local_web_search` instead |

Files it edits by itself (Claude Desktop, Cursor, VS Code, and OpenCode when it disconnects) keep everything else they had, comments included, and a copy stays
next to them as `*.before-miga`.

**Many agents have a web search of their own** and may keep choosing it. If you want only this one, turn the other off in the agent's settings, or
say so in its instructions. Miga does that only in these two, because there it would go around this service without you noticing.
`disconnect` puts them back:
- **Hermes** sends whatever a backend could not find or read to hosted services (Exa, Parallel, Firecrawl, Keenable): `web.keyless_rescue`.
- **OpenClaw**'s `web_fetch` always downloads the page by itself first, whatever is installed: `tools.web.fetch.enabled`.

## Anything with MCP
Address: `http://127.0.0.1:8890/mcp` (streamable HTTP, no key). Tools: `web_search` and `web_read`. Most programs take this, sometimes with
`"type": "http"` as well:

```json
{ "mcpServers": { "miga": { "url": "http://127.0.0.1:8890/mcp" } } }
```

### MCP by command
For programs that can only start a command. It talks to the Miga that is already running, or starts it. Write the whole path, because most of them do not
understand `~`:

```json
{ "mcpServers": { "miga": { "command": "/home/YOU/.miga/bin/miga", "args": ["stdio"] } } }
```

On Windows it is `C:\\Users\\YOU\\.miga\\bin\\miga.exe`, with every backslash twice.

## Anything that takes a SearXNG address
Give it `http://127.0.0.1:8890`: general web search answers with the same JSON, plus a cache and clear errors. If every engine fails it answers
503, so a program with a second provider moves on to it. Images, news and videos are not supported.

There are two addresses, because these programs do different things with what they get:

| Address | What each result brings | For programs that |
|---|---|---|
| `http://127.0.0.1:8890` | the snippet of the search engine | open the pages themselves, or only want links |
| `http://127.0.0.1:8890/passages` | the snippet and what the page says about the query, for the first 6 pages; slower, because it reads them | hand the agent the results as they come |

- **Open WebUI:** Admin settings → Web Search → engine `searxng`, address `http://127.0.0.1:8890/search`, or `http://host.docker.internal:8890/search` if it runs
  [in a container](#from-a-container). It opens the pages itself and ignores the snippets, so `/passages` would only make it
  slower, unless you turn on its *Bypass Web Loader*: then put `/passages` instead of `/search`. Its request was tested, not its screen.
- **LangChain:** `SearxSearchWrapper(searx_host="http://127.0.0.1:8890/passages")`. It never opens a page. Tested with langchain-community 0.4.2.

## Anything that takes a Firecrawl address
Give it `http://127.0.0.1:8890` and any key: the key is ignored and nothing goes to Firecrawl. Only the two calls agents use are there: `scrape` (Markdown
only) and `search`, in versions 1 and 2. Crawling, maps, screenshots and JSON extraction are not. Tested with the official clients for Python
(4.63.0) and JavaScript.

```python
from firecrawl import Firecrawl
Firecrawl(api_key="any", api_url="http://127.0.0.1:8890").scrape("https://example.org")
```

A search brings what the first pages say about the query in `description`; with `scrapeOptions` it brings every page whole, which can be a lot of
text. A page that cannot be read is an error with the reason. When the reader doubts what arrived, the first line of the text says so.

## Your own code
`GET /search?q=...&passages=6` and `GET /read?url=...`. All the options: [HTTP API](how-it-works.md#http-api).

## From a container
With Docker Desktop, `http://host.docker.internal:8890` works as it is.

On Linux, a container does not see this machine at `127.0.0.1`, but at the address of Docker's own network. Tell Miga to listen there too, which opens it to your
containers and to nobody else:

```bash
echo "MIGA_BIND=127.0.0.1,$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')" >> ~/.miga/.env
~/.miga/bin/miga restart
```

Then start the container with `--add-host host.docker.internal:host-gateway` (in Compose, `extra_hosts: ["host.docker.internal:host-gateway"]`), and its address is
`http://host.docker.internal:8890` too. If you have a firewall, it has to let that network in.

## From another machine
In `~/.miga/.env`, set `MIGA_BIND=0.0.0.0`, and in `MIGA_HOSTS` the name or address you will call it by; then run `~/.miga/bin/miga restart`. **There is no password:**
trusted networks only. In Hermes the address goes in `MIGA_URL`, and in OpenClaw in `plugins.entries.miga.config.baseUrl`.

## Settings
None is needed. They go in `~/.miga/.env`, one per line, and count after `~/.miga/bin/miga restart`: [.env.example](../.env.example) has them all.

**Pages that need JavaScript** are not read, and Miga says so. If you have Chrome, Edge or Brave, it can draw them with it: `~/.miga/bin/miga browser on`, and `off` to go back.
It tries the browser first, and if it does not work it changes nothing. Another one of the same family goes with its path: `miga browser on PATH`; those from Snap and Flatpak do not
work. [What it can touch](how-it-works.md#pages-drawn-by-a-browser).

## With Docker
Miga also runs in containers, if you would rather keep it there: it takes more disk and memory, and `miga connect` is not included. The same command starts it and updates it:

```bash
curl -fsSL https://github.com/MardsCE/miga/releases/latest/download/compose.yml | docker compose -f - up -d --wait        # Linux, macOS
```
```powershell
irm https://github.com/MardsCE/miga/releases/latest/download/compose.yml | docker compose -f - up -d --wait               # Windows
```

- **Settings** are variables of the terminal where you run it, with the same names.
- **Other containers** join its network, and then its address is `http://miga:8890`: `docker network connect miga_default YOUR_CONTAINER`.
- **By command:** `docker exec -i miga-server-1 .venv/bin/python -m miga stdio`.
- **To see what it says,** `docker compose -p miga logs server`. **To delete it,** `docker compose -p miga down --volumes --rmi all`.
- **To leave Docker,** [install Miga](../README.md#install) without it. It stops the one in Docker, and deletes it once the new one works.

### Commands by agent
What `miga connect` does, by hand. It also works for a Miga on another machine, with its address.

| agent | command |
|---|---|
| Claude Code | `claude mcp add --scope user --transport http miga http://127.0.0.1:8890/mcp` |
| Codex | `codex mcp add miga --url http://127.0.0.1:8890/mcp` |
| Gemini CLI | `gemini mcp add --scope user --transport http miga http://127.0.0.1:8890/mcp` |
| OpenCode | `opencode mcp add --global miga --url http://127.0.0.1:8890/mcp` |
| VS Code | `code --add-mcp '{"name":"miga","type":"http","url":"http://127.0.0.1:8890/mcp"}'` |
| Any other | its MCP settings, with the address `http://127.0.0.1:8890/mcp` |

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

Before changing a setting of these two, write down its value (`hermes config get`, `openclaw config get`): it is what you need to undo it.

## If it does not work
1. `~/.miga/bin/miga` says whether it is running, whether it can search, and which engines are resting. So does http://127.0.0.1:8890.
2. `~/.miga/bin/miga log` shows the last things it said.
3. "host not allowed": the name you call it by is missing from [`MIGA_HOSTS`](#from-another-machine).
4. Running the installer again repairs it and keeps your settings.
