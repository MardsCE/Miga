# Connecting an agent

The service has one address, `http://127.0.0.1:8890`, and speaks four formats on it: MCP, SearXNG, Firecrawl and plain HTTP. Whatever your
agent accepts, one of them usually fits without installing anything in the agent.

## With the installer
`install.sh NAME` (several names at once, or `all` for every agent it finds). `install.sh remove NAME` undoes it. It lives in `~/.miga`, or in your copy of
the repository, where `./install.sh` runs the code that is there.

| name | what it does | tested with |
|---|---|---|
| `claude` | `claude mcp add`, for your user | Claude Code 2.1.357: connects |
| `claude-desktop` | adds the [command](#mcp-by-command) to `claude_desktop_config.json` | the settings file, and the command with an MCP client; not the app |
| `codex` | `codex mcp add` | Codex CLI 0.180.0: accepted; no conversation tried |
| `opencode` | `opencode mcp add`, global | OpenCode 2.6.7: accepted; no conversation tried |
| `gemini` | `gemini mcp add`, for your user | Gemini CLI: accepted; no conversation tried |
| `cursor` | adds the address to `~/.cursor/mcp.json` | the settings file only |
| `vscode` | `code --add-mcp` | VS Code 1.102: accepted; no conversation tried |
| `hermes` | our plugin becomes the backend of `web_search` and `web_extract` | Hermes 1.0.8, with whole conversations |
| `openclaw` | our plugin becomes the backend of `web_search`, and adds `local_web_read` | OpenClaw 2026.12.18 and 2026.2.17, with whole conversations. The older one gets `local_web_search` instead |

Files it edits by itself (Cursor, Claude Desktop, and on removal OpenCode and VS Code) keep everything else they had, and a copy stays
next to them as `*.before-miga`.

**Many agents have a web search of their own** and may keep choosing it. If you want only this one, turn the other off in the agent's settings, or
say so in its instructions. The installer does that only in these two, because there it would go around this service without you noticing.
`remove` puts them back:
- **Hermes** sends whatever a backend could not find or read to hosted services (Exa, Parallel, Firecrawl, Keenable): `web.keyless_rescue`.
- **OpenClaw**'s `web_fetch` always downloads the page by itself first, whatever is installed: `tools.web.fetch.enabled`.

## Anything with MCP
Address: `http://127.0.0.1:8890/mcp` (streamable HTTP, no key). Tools: `web_search` and `web_read`. Most programs take this, sometimes with
`"type": "http"` as well:

```json
{ "mcpServers": { "miga": { "url": "http://127.0.0.1:8890/mcp" } } }
```

### MCP by command
For programs that can only start a command. It goes into the container that is already running, so there is nothing else to install:

```json
{ "mcpServers": { "miga": {
    "command": "docker",
    "args": ["exec", "-i", "miga-server-1", ".venv/bin/python", "-m", "miga", "stdio"] } } }
```

## Anything that takes a SearXNG address
Give it `http://127.0.0.1:8890`: general web search answers with the same JSON, plus a cache and clear errors. If every engine fails it answers
503, so a program with a second provider moves on to it. Images, news and videos are not supported.

There are two addresses, because these programs do different things with what they get:

| Address | What each result brings | For programs that |
|---|---|---|
| `http://127.0.0.1:8890` | the snippet of the search engine | open the pages themselves, or only want links |
| `http://127.0.0.1:8890/passages` | the snippet and what the page says about the query, for the first 6 pages; slower, because it reads them | hand the agent the results as they come |

- **Open WebUI:** Admin settings → Web Search → engine `searxng`, address `http://miga:8890/search`, after
  [joining the network](#from-another-container). It opens the pages itself and ignores the snippets, so `/passages` would only make it
  slower, unless you turn on its *Bypass Web Loader*: then use `http://miga:8890/passages`. Its request was tested, not its screen.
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

## From another container
On Linux, `127.0.0.1` inside a container is that container. Join it to the network and use the name:

```bash
docker network connect miga_default YOUR_CONTAINER      # then: http://miga:8890
```

With Docker Desktop, `http://host.docker.internal:8890` also works.

## From another machine
In `~/.miga/.env`, set `MIGA_BIND=0.0.0.0`, and in `MIGA_HOSTS` the name or address you will call it by; then run `~/.miga/install.sh` again. All the settings:
[.env.example](../.env.example). On Windows they are environment variables (`setx MIGA_BIND 0.0.0.0`). **There is no password:**
trusted networks only. In Hermes the address goes in `MIGA_URL`, and in OpenClaw in `plugins.entries.miga.config.baseUrl`.

## If it does not work
1. Open http://127.0.0.1:8890: it says whether it can search, and which engines are resting.
2. `docker compose -p miga logs server`.
3. "host not allowed": the name you call it by is missing from [`MIGA_HOSTS`](#from-another-machine).
