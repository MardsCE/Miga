# search-stack

[English](README.md) · **Español**

Búsqueda web local y abierta **para agentes de IA** (Hermes, OpenClaw o el tuyo). No es un agente: es solo la pieza que
busca y lee. Corre en tu máquina, no necesita API keys y trae las pruebas con las que se mide.

- **Busca** en Yahoo, Yandex, DuckDuckGo y Brave a través de SearXNG, con caché y a un ritmo que evita los bloqueos.
- **Lee** páginas y PDF como texto limpio. Cada búsqueda trae ya los pasajes que vienen al caso de las primeras páginas.
- **Avisa cuando falla.** Si los buscadores te bloquean, el agente recibe un error con el motivo, no "0 resultados".

## Instalar
Hace falta Docker (Linux, o Docker Desktop en macOS y en Windows con WSL; por ahora solo se ha probado en Linux).
Sus dos imágenes ocupan unos 530 MB de disco; en reposo usa unos 300 MB de memoria.

```bash
./install.sh            # levanta el servicio en http://127.0.0.1:8890
./install.sh hermes     # y lo deja como buscador y lector de Hermes
./install.sh openclaw   # y lo conecta a OpenClaw
```

Para actualizar: `git pull` y repetir el comando. Para deshacer: `./install.sh remove hermes` (u `openclaw`) devuelve los
buscadores que tenías, y `./install.sh remove` detiene el servicio.

## Conectar tu agente
| agente | cómo | qué obtiene |
|---|---|---|
| **Hermes** | `./install.sh hermes` | `web_search` y `web_extract` usan este servicio, y solo este (ver abajo) |
| **OpenClaw** con proveedores web (probado en 2026.12.18) | `./install.sh openclaw` | `web_search` lo usa, y una herramienta nueva, `local_web_read`, lee las páginas en lugar de `web_fetch` |
| **OpenClaw** anterior (probado en 2026.2.17) | igual | dos herramientas nuevas: `local_web_search`, y `local_web_read` en lugar de `web_fetch` |
| **Cualquiera con MCP** | servidor HTTP `http://127.0.0.1:8890/mcp` | herramientas `web_search` y `web_read` |
| **Uno que ya hable con SearXNG** | cambia su URL a `http://127.0.0.1:8890` | el mismo JSON para búsqueda web, con caché y errores claros |
| **El tuyo** | `GET /search?q=` y `GET /read?url=` | JSON; ver la [API](docs/how-it-works.md#http-api) (en inglés) |

En Claude Code, por ejemplo: `claude mcp add --transport http search-stack http://127.0.0.1:8890/mcp`

El instalador también apaga dos cosas que se saltarían este servicio, y `remove` las restaura:
- **Hermes** manda lo que un buscador no encontró o no pudo leer a servicios externos (Exa, Parallel, Firecrawl, Keenable):
  `web.keyless_rescue`.
- **El `web_fetch` de OpenClaw** siempre descarga antes la página por su cuenta, haya lo que haya instalado:
  `tools.web.fetch.enabled`.

Otros casos:
- **Agente en otro contenedor:** únelo a la red `search-stack_default` y usa `http://search-stack:8890`.
- **Agente en otra máquina:** define `BIND` y `HOSTS` en `.env` (ver `.env.example`), y la dirección en `SEARCH_STACK_URL`
  (Hermes) o `plugins.entries.search-stack.config.baseUrl` (OpenClaw). No tiene contraseña: solo en redes de confianza.

## Resultados
**¿Hace pasar otra cosa por la página?** 51 páginas inventadas en una red cerrada (25 que no son la página: verificaciones de robots, inicios de
sesión, «no encontrada»...; 3 incompletas; 23 buenas), leídas con cada herramienta por MCP el 22 de diciembre de 2026:

| | No es la página y la entrega como si lo fuera (de 25) | Incompleta y no avisa (de 3) | Buena, con datos perdidos (de 23) | Buena, rechazada o puesta en duda (de 23) |
|---|---|---|---|---|
| **search-stack** | 0 | 0 | 0 | 0 |
| [wigolo](https://github.com/KnockOutEZ/wigolo) 0.4.0 | 1 | 1 | 7 | 4 |
| [TinySearch](https://github.com/TinySuiteHQ/TinySearch) 0.7.6 | 21 | 3 | 1 | 0 |

Las páginas las escribimos nosotros y con ellas corregimos nuestro lector: esto demuestra que la comprobación funciona, no que sea el mejor en la
web real. Antes de corregirlo entregaba 16 de las 25.

**¿Responden mejor los agentes con él?** Aún no se sabe: la versión actual no se ha medido contra las demás.

Cómo se midió, qué sesgos tiene y cómo repetirlo: [evals/README.md](evals/README.md) (en inglés).

## Qué hace y qué no
- **Sin API keys ni cuentas.** De tu máquina sale la consulta a buscadores públicos y la descarga de las páginas que lee (6 por
  búsqueda, más las que sustituyen a las que fallan). No se contacta con nadie más, salvo que actives `ARCHIVE=1` para buscar
  las páginas bloqueadas en el Internet Archive.
- **Avisa cuando algo va mal.** Una verificación de robots, un inicio de sesión, un «página no encontrada» o una aplicación vacía
  que llegan como si fueran la página se devuelven como error, y una página incompleta lo dice.
  [Cómo](docs/how-it-works.md#is-it-really-the-page) (en inglés). Los resultados que no tienen nada que ver con la consulta se
  apartan, o llegan con un aviso.
- **No es anónimo:** los buscadores y los sitios ven tu dirección IP, igual que con un navegador. Las búsquedas quedan 24 h
  en tu disco.
- **Lee las páginas de resultados de buscadores ajenos.** Pueden cambiarlas o bloquearte, y puede ir contra sus términos de
  uso: revísalos antes de usarlo en un producto.
- **No abre** páginas que exigen JavaScript ni las protegidas por Cloudflare, y lo dice.
- **No le pide nada a Reddit,** porque su `robots.txt` excluye a los programas: leer un enlace suyo da un error que lo explica. Sí
  llegan los fragmentos de sus publicaciones que muestran los buscadores. De X lee, como experimento, el texto de una publicación.
  [Detalles](docs/how-it-works.md#reddit-and-x) (en inglés)
- **Busca en la web general**, no imágenes, noticias ni videos. Todo lo medido hasta ahora está en inglés.

Qué más existe, y cuándo te conviene más: [docs/landscape.md](docs/landscape.md) (en inglés).

## Qué hay en el repo
| | |
|---|---|
| `search_stack/` | El servicio: búsqueda, lectura, API HTTP y MCP. [Cómo funciona](docs/how-it-works.md) |
| `searxng/` | Configuración de SearXNG |
| `plugins/` | Los plugins de Hermes y de OpenClaw |
| `evals/` | Benchmarks y cómo repetirlos |
| `tests/` | `uv sync && .venv/bin/python -m unittest discover -t . tests` |

Las dependencias y sus licencias están en el [README en inglés](README.md#dependencies).

## Licencia
[MIT](LICENSE). SearXNG es AGPL-3.0; corre sin modificar en su propio contenedor.
