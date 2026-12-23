<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/banner-dark.es.svg">
  <img alt="Miga: busca y lee la web para tus agentes de IA. En tu máquina, sin claves y, si falla, lo dice." src="docs/img/banner-light.es.svg">
</picture>

[English](README.md) · **Español** · [Conectar un agente](docs/connect.md) · [Cómo funciona](docs/how-it-works.md) · [Alternativas](docs/landscape.md) (las guías están en inglés)

La parte de un agente de IA que busca en la web y lee páginas, por separado: corre en tu máquina y funciona con el agente que ya usas.
Se llama Miga porque sigue el rastro hasta la página que pidió tu agente y, si al final no hay pan, lo dice.

- **Busca** en Yahoo, Yandex, DuckDuckGo y Brave a través de SearXNG, con caché y un ritmo prudente, para evitar bloqueos.
- **Lee** páginas y PDF como texto limpio. Cada búsqueda ya trae los fragmentos de las primeras páginas que tocan la pregunta.
- **Si falla, lo dice.** Una comprobación de robots, un inicio de sesión o una página vacía llegan como error con el
  motivo, no como si fueran la página. Alguna todavía se cuela: mira los [resultados](#resultados).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/check-dark.es.svg">
  <img alt="El mismo artículo de PubMed pedido a dos lectores. Uno entrega un enlace del pie de página como si fuera el artículo; Miga responde que el sitio mandó una comprobación de robots." src="docs/img/check-light.es.svg">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/crumbs-dark.svg">
  <img alt="" src="docs/img/crumbs-light.svg">
</picture>

## Instalar
Necesitas Docker (Linux, o Docker Desktop en macOS y en Windows con WSL; por ahora probado en Linux). Ocupa unos 530 MB de disco y unos
300 MB de memoria en reposo.

```console
$ ./install.sh
✓ Miga is searching at http://127.0.0.1:8890
  Agents found here: claude codex opencode cursor vscode hermes
  Connect one with ./install.sh claude, or all of them with ./install.sh all
```

Eso es todo. Para actualizar: `git pull` y otra vez `./install.sh`. Para deshacer: `./install.sh remove claude` le devuelve a ese agente lo que
tenía, y `./install.sh remove` detiene el servicio. Abre http://127.0.0.1:8890 para ver si está funcionando.

## Funciona con
| | |
|---|---|
| **Un comando:** `./install.sh NOMBRE` | `claude` · `claude-desktop` · `codex` · `opencode` · `gemini` · `cursor` · `vscode` · `hermes` · `openclaw` |
| **Cualquiera con MCP** | `http://127.0.0.1:8890/mcp`, o un [comando](docs/connect.md#mcp-by-command) si solo acepta comandos |
| **Cualquiera que permita poner un SearXNG** (Open WebUI, LangChain...) | `http://127.0.0.1:8890` |
| **Cualquiera que permita poner un Firecrawl** (sus clientes oficiales de Python y JavaScript...) | `http://127.0.0.1:8890` y cualquier clave |
| **Tu propio código** | `GET /search?q=` y `GET /read?url=`, en JSON ([API](docs/how-it-works.md#http-api)) |

Qué se probó y cómo, agentes en contenedores o en otra máquina, y qué cambia el instalador: [docs/connect.md](docs/connect.md).

## Cómo funciona
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/flow-dark.es.svg">
  <img alt="Tus agentes preguntan por MCP, SearXNG, Firecrawl o HTTP. Miga busca, lee y comprueba, todo en tu máquina; solo salen las búsquedas y las descargas de páginas." src="docs/img/flow-light.es.svg">
</picture>

## Resultados
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/results-dark.es.svg">
  <img alt="100 páginas reales. Dio otra cosa como si fuera la página: Miga 7, wigolo 11, web_fetch de OpenClaw 12. Perdió una página buena, de 72: 15, 13, 20. Segundos en leerlas todas: 20, 120, 50." src="docs/img/results-light.es.svg">
</picture>

100 direcciones sacadas al azar de Hacker News y Wikipedia, leídas una vez por cada herramienta el 22 de diciembre de 2026 y juzgadas sin
saber quién había leído cada una. **No es la mejor en todo:** [wigolo](https://github.com/KnockOutEZ/wigolo) abre un navegador cuando hace falta
y por eso perdió menos páginas buenas. Y 7 contra 11 es una diferencia pequeña, que puede ser casualidad.

¿Los agentes responden mejor con ella? Aún no se ha medido. Cómo se hizo la prueba, sus límites y cada veredicto: [evals/README.md](evals/README.md).

## Qué esperar
- **Privado, no anónimo.** De tu máquina salen la consulta a buscadores públicos y la descarga de las páginas que lee. No se contacta con nadie
  más. Esos sitios ven tu dirección IP, como con un navegador.
- **Los buscadores pueden bloquearte.** Los consulta sin API, con cuidado, pero pueden cambiar o negarse, y puede ir contra sus condiciones de
  uso: revísalas antes de usarlo en un producto. Si fallan, el agente se entera; no recibe «0 resultados».
- **No abre** páginas que necesitan JavaScript o protegidas por Cloudflare, y lo dice.
- **No le pide nada a Reddit,** cuyo `robots.txt` excluye a los programas. Los fragmentos que muestran los buscadores sí llegan. De X lee, como
  experimento, el texto de un solo mensaje. [Detalles](docs/how-it-works.md#reddit-and-x)
- **Solo web general:** sin búsqueda de imágenes, noticias ni vídeos.

Quizá te convenga más otra cosa: [docs/landscape.md](docs/landscape.md).

<details>
<summary><b>Qué hay en este repositorio y de qué depende</b></summary>

| | |
|---|---|
| `miga/` | El servicio: búsqueda, lectura, API HTTP y MCP |
| `searxng/` | La configuración de SearXNG |
| `plugins/` | Los plugins de Hermes y OpenClaw |
| `evals/` | Las pruebas comparativas y cómo repetirlas |
| `tests/` | `uv sync && .venv/bin/python -m unittest discover -t . tests` |
| `docs/img/make.py` | Dibuja las imágenes de esta página |

| pieza | para qué | licencia |
|---|---|---|
| [SearXNG](https://github.com/searxng/searxng) | consultar los buscadores; corre sin modificar en su propio contenedor | AGPL-3.0 |
| `trafilatura`, `lxml` | sacar el texto limpio de una página | Apache-2.0, BSD |
| `pypdf` | leer PDF | BSD |
| `httpx`, `httpcore` | descargar por HTTP/2 y comprobar a qué dirección se conecta | BSD |
| `mcp`, `pydantic` | servidor MCP | MIT |
| `starlette`, `uvicorn` | servidor HTTP | BSD |

Nueve directas, 47 paquetes en total, fijados en `uv.lock`. La caché, el ritmo por buscador y la selección de fragmentos (BM25) son código propio.
Los plugins no instalan nada.
</details>

## Licencia
[MIT](LICENSE). SearXNG es AGPL-3.0; corre sin modificar en su propio contenedor. Sin relación con SearXNG ni con Firecrawl: solo habla los
mismos formatos.
