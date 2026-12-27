<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/banner-dark.es.svg">
  <img alt="Miga: busca y lee la web para tus agentes de IA. En tu máquina, sin claves y, si falla, lo dice." src="docs/img/banner-light.es.svg">
</picture>

[English](README.md) · **Español** · [Conectar un agente](docs/connect.md) · [Cómo funciona](docs/how-it-works.md) · [Alternativas](docs/landscape.md) (las guías están en inglés)

La parte de un agente de IA que busca en la web y lee páginas, por separado: corre en tu máquina y funciona con el agente que ya usas.
Se llama Miga porque sigue el rastro hasta la página que pidió tu agente y, si al final no hay pan, lo dice.

- **Busca** en Yahoo, Yandex, DuckDuckGo y Brave a través de SearXNG, con caché y un ritmo prudente, para evitar bloqueos.
- **Lee** páginas y PDF como texto limpio. Cada búsqueda ya trae los fragmentos de las primeras páginas que tocan la pregunta.
  De arXiv toma la versión web de cada paper, que conserva las tablas y fórmulas que un PDF pierde.
- **Si falla, lo dice.** Una comprobación de robots, un inicio de sesión o una página vacía llegan como error con el
  motivo, no como si fueran la página. Si de un paper solo llegó el resumen, avisa y, cuando la página lo indica, dice dónde está el PDF.
  Alguna todavía se cuela: mira los [resultados](#resultados).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/check-dark.es.svg">
  <img alt="El mismo artículo de PubMed pedido a dos lectores. Uno entrega un enlace del pie de página como si fuera el artículo; Miga responde que el sitio mandó una comprobación de robots." src="docs/img/check-light.es.svg">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/crumbs-dark.svg">
  <img alt="" src="docs/img/crumbs-light.svg">
</picture>

## Instalar
No hace falta nada antes: ni Docker, ni Python, ni ser administrador. Descarga unos 120 MB, ocupa 220 MB de disco, todo en una carpeta (`~/.miga`), y unos 120 MB de
memoria en reposo, o 45 si lleva un cuarto de hora sin buscar (en Linux: [comparado con otros](evals/README.md#memory-and-processor)).

### Que lo haga tu agente
Pega esto en Hermes, OpenClaw, Claude Code, Codex o cualquier otro agente que pueda ejecutar comandos:

```text
Instálate Miga siguiendo esta guía:
https://raw.githubusercontent.com/MardsCE/miga/HEAD/docs/agent-install.md
```

### O con un comando
Cambia `hermes` por [tu agente](#funciona-con), por varios o por `all` (todos).

**Linux, macOS o Windows con WSL:**

```bash
curl -fsSL https://github.com/MardsCE/miga/releases/latest/download/install.sh | sh -s hermes
```

**Windows, en PowerShell:**

```powershell
$env:MIGA_AGENTS = "hermes"; irm https://github.com/MardsCE/miga/releases/latest/download/install.ps1 | iex
```

Desde ese momento arranca con tu computadora. El mismo comando la actualiza y, si la versión nueva no funciona en tu equipo, se queda la que tenías.

Lo que puede hacer desde una terminal. En Windows, escribe `~\.miga\bin\miga` en su lugar:

```bash
~/.miga/bin/miga                      # ¿está funcionando? También en http://127.0.0.1:8890
~/.miga/bin/miga connect claude       # se la da a otro agente
~/.miga/bin/miga disconnect claude    # se la quita y le devuelve lo que tenía
~/.miga/bin/miga browser on           # lee también las páginas que necesitan JavaScript, con el navegador que tengas
~/.miga/bin/miga uninstall            # la desconecta de todos y borra todo
```

Un programa instala, usa, actualiza y desinstala cada cambio en Windows, macOS y Linux, con procesadores Intel y ARM. Con personas es más nueva:
[cuéntanos](https://github.com/MardsCE/miga/issues) qué tal. ¿La prefieres en Docker? [También se puede](docs/connect.md#with-docker).

## Funciona con
| | |
|---|---|
| **Un comando:** `miga connect NOMBRE` | `claude` · `claude-desktop` · `codex` · `opencode` · `gemini` · `cursor` · `vscode` · `hermes` · `openclaw` |
| **Cualquiera con MCP** | `http://127.0.0.1:8890/mcp`, o un [comando](docs/connect.md#mcp-by-command) si solo acepta comandos |
| **Cualquiera que permita poner un SearXNG** (Open WebUI, LangChain...) | `http://127.0.0.1:8890`, o [`/passages`](docs/connect.md#anything-that-takes-a-searxng-address) si no abre las páginas por su cuenta |
| **Cualquiera que permita poner un Firecrawl** (sus clientes oficiales de Python y JavaScript...) | `http://127.0.0.1:8890` y cualquier clave |
| **Tu propio código** | `GET /search?q=` y `GET /read?url=`, en JSON ([API](docs/how-it-works.md#http-api)) |

Qué se probó y cómo, agentes en contenedores o en otra máquina, y qué cambia al conectarlos: [docs/connect.md](docs/connect.md).

## Cómo funciona
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/flow-dark.es.svg">
  <img alt="Tus agentes preguntan por MCP, SearXNG, Firecrawl o HTTP. Miga busca, lee y comprueba, todo en tu máquina; solo salen las búsquedas y las descargas de páginas." src="docs/img/flow-light.es.svg">
</picture>

## Resultados
### Lo que cuesta tenerla
<picture>
  <source media="(min-width: 641px) and (prefers-color-scheme: dark)" srcset="docs/img/weight-dark.es.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/weight-narrow-dark.es.svg">
  <source media="(max-width: 640px)" srcset="docs/img/weight-narrow-light.es.svg">
  <img alt="Las mismas 12 páginas y 4 búsquedas. Memoria al trabajar, en MB: Miga 270, wigolo 1,624, TinySearch 1,365. Memoria en reposo cinco minutos después: 149, 788, 967. Segundos de procesador para leer las 12 páginas: 6, 341, 65." src="docs/img/weight-light.es.svg">
</picture>

Lo de Miga incluye su SearXNG. Los otros hacen más con lo suyo: un modelo propio que compara textos y un navegador para las páginas que lo necesitan. Se midieron en contenedores, y
Miga como se instala ahora, sin contenedor. Son de la 0.3.0: la 0.5.0 gasta menos ([todas las cifras](evals/README.md#memory-and-processor)).

### Encontrar la respuesta
Las mismas 30 preguntas de datos a Miga y a [wigolo](https://github.com/KnockOutEZ/wigolo), por MCP, el 23 de diciembre de 2026. Una miga llena es una pregunta cuya respuesta
venía en el texto que devolvió:

<picture>
  <source media="(min-width: 641px) and (prefers-color-scheme: dark)" srcset="docs/img/answers-dark.es.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/answers-narrow-dark.es.svg">
  <source media="(max-width: 640px)" srcset="docs/img/answers-narrow-light.es.svg">
  <img alt="30 preguntas, una miga por cada una. Leyendo páginas, Miga trajo 25 respuestas sin búsquedas fallidas, en 1.8 segundos y 1,586 tokens; wigolo 20, con 5 fallidas, en 3.9 segundos y 3,222 tokens. Sin abrir páginas, Miga trajo 24 y ninguna fallida, en 0.9 segundos y 784 tokens; wigolo 17, con 5 fallidas, en 0.9 segundos y 1,785 tokens." src="docs/img/answers-light.es.svg">
</picture>

<details>
<summary>Lo mismo, en una tabla</summary>

| | La respuesta venía en el texto | Búsquedas fallidas | Segundos (mediana) | Tokens (mediana) |
|---|---|---|---|---|
| **Miga**, leyendo hasta 6 páginas (como viene) | **25** | **0** | 1.8 | 1,586 |
| wigolo, leyendo 3 páginas | 20 | 5 | 3.9 | 3,222 |
| **Miga**, sin abrir páginas | 24 | **0** | **0.9** | **784** |
| wigolo, sin abrir páginas (como viene) | 17 | 5 | **0.9** | 1,785 |
</details>

Es la última de cinco rondas, con preguntas nuevas cada vez. En la primera a Miga le fue peor, 19 respuestas contra 21 y 9 búsquedas fallidas, y lo que
falló se corrigió. [Las cinco](evals/README.md#searching-against-wigolo) (en inglés).

### Leer la página correcta
<picture>
  <source media="(min-width: 641px) and (prefers-color-scheme: dark)" srcset="docs/img/results-dark.es.svg">
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/results-narrow-dark.es.svg">
  <source media="(max-width: 640px)" srcset="docs/img/results-narrow-light.es.svg">
  <img alt="100 páginas reales. Entregó otra cosa como si fuera la página: Miga 7, wigolo 11, web_fetch de OpenClaw 12. Perdió una página buena, de 72: 15, 13, 20. Segundos en leerlas todas: 20, 120, 50." src="docs/img/results-light.es.svg">
</picture>

100 direcciones sacadas al azar de Hacker News y Wikipedia, leídas una vez por cada herramienta el 22 de diciembre de 2026 y juzgadas sin
saber quién había leído cada una. **No es la mejor en todo:** wigolo abre un navegador cuando hace falta
y por eso perdió menos páginas buenas. Y 7 contra 11 es una diferencia pequeña, que puede ser casualidad.

¿Los agentes responden mejor con ella? Aún no se ha medido. Cómo se hizo la prueba, sus límites y cada veredicto: [evals/README.md](evals/README.md).

## Qué esperar
- **Privado, no anónimo.** De tu máquina salen la consulta a buscadores públicos y la descarga de las páginas que lee. No se contacta con nadie
  más. Esos sitios ven tu dirección IP, como con un navegador.
- **Corre con tu usuario, no en un contenedor,** pero lo que analiza las páginas renuncia antes a sus permisos. En Windows conserva una parte: [qué
  impide cada sistema](docs/how-it-works.md#if-a-page-takes-over-what-reads-it).
- **Los buscadores pueden bloquearte.** Los consulta sin API, con cuidado, pero pueden cambiar o negarse, y puede ir contra sus condiciones de
  uso: revísalas antes de usarlo en un producto. Si fallan, el agente se entera; no recibe «0 resultados».
- **Las páginas que necesitan JavaScript** solo las lee si se lo pides: `miga browser on` las dibuja con el Chrome, Edge o Brave que tengas, [aparte del
  tuyo](docs/how-it-works.md#pages-drawn-by-a-browser) (en inglés). Las protegidas por Cloudflare no las abre. En los dos casos lo dice.
- **Papers: sobre todo los abiertos.** Muchas editoriales no dejan entrar a programas (Elsevier, IEEE, ACM, Science), y lo dice. No busca una
  copia en otro sitio. [Detalles](docs/how-it-works.md#papers)
- **No le pide nada a Reddit,** cuyo `robots.txt` excluye a los programas. Los fragmentos que muestran los buscadores sí llegan. De X lee, como
  experimento, el texto de un solo mensaje. [Detalles](docs/how-it-works.md#reddit-and-x)
- **Solo web general:** sin búsqueda de imágenes, noticias ni vídeos.

Quizá te convenga más otra cosa: [docs/landscape.md](docs/landscape.md).

<details>
<summary><b>Qué hay en este repositorio y de qué depende</b></summary>

| | |
|---|---|
| `miga/` | El servicio: búsqueda, lectura, API HTTP y MCP |
| `packaging/` | Los instaladores y lo que lleva cada versión |
| `compose.yml`, `Dockerfile` | Lo mismo, en Docker |
| `.github/` | Prueba cada cambio y publica una versión solo después de instalarla |
| `miga/plugins/` | Los plugins de Hermes y OpenClaw |
| `evals/` | Las pruebas comparativas y cómo repetirlas |
| `CHANGELOG.md` | Qué cambia en cada versión (en inglés) |
| `tests/` | `uv sync && .venv/bin/python -m tests` |
| `docs/img/make.py` | Dibuja las imágenes de esta página |

| pieza | para qué | licencia |
|---|---|---|
| [SearXNG](https://github.com/searxng/searxng) | consultar los buscadores; corre sin modificar, como programa aparte | AGPL-3.0 |
| `trafilatura`, `lxml` | sacar el texto limpio de una página | Apache-2.0, BSD |
| `pypdf` | leer PDF | BSD |
| `httpx`, `httpcore` | descargar por HTTP/2 y comprobar a qué dirección se conecta | BSD |
| `starlette`, `uvicorn` | servidor HTTP | BSD |

Siete directas, 29 paquetes en total y 26 más para SearXNG, fijados en `uv.lock`. La caché, el ritmo por buscador y la selección de fragmentos (BM25) son código propio.
Los plugins no instalan nada.
</details>

## Licencia
[MIT](LICENSE). SearXNG es AGPL-3.0; se descarga de sus autores y corre sin modificar, como programa aparte. Sin relación con SearXNG ni con Firecrawl: solo habla los
mismos formatos.
