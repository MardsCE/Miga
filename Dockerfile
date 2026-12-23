FROM python:3.14-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-cache --compile-bytecode

FROM python:3.14-slim
WORKDIR /app
COPY --from=build /app/.venv ./.venv
COPY miga ./miga
COPY plugins ./plugins
RUN useradd -r -u 10001 app && mkdir /data && chown app /data
USER app
ENV LISTEN=0.0.0.0 DATA_DIR=/data
VOLUME /data
EXPOSE 8890
CMD [".venv/bin/python", "-m", "miga"]
