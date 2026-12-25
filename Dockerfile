FROM python:3.14-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache --compile-bytecode

FROM python:3.14-slim
WORKDIR /app
COPY --from=build /app/.venv ./.venv
COPY miga ./miga
COPY miga/plugins ./plugins
RUN useradd -r -u 10001 app && mkdir /data && chown app /data
# The base image comes without the compiled form of Python's own modules, and the container cannot write it: every process compiled them again.
RUN .venv/bin/python -c "import miga.server, miga.stdio, miga.extract, pypdf, multiprocessing.popen_forkserver, multiprocessing.resource_tracker"
USER app
ENV LISTEN=0.0.0.0 DATA_DIR=/data SEARXNG_URL=http://searxng:8080
VOLUME /data
EXPOSE 8890
CMD [".venv/bin/python", "-m", "miga", "serve"]
