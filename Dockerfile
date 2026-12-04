FROM python:3.13.6-slim
COPY --from=ghcr.io/astral-sh/uv:0.7.12 /uv /uvx /bin/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 VOICEGUARD_DB=sqlite:////data/voiceguard.db
WORKDIR /srv/voiceguard
COPY pyproject.toml uv.lock README.md ./
COPY app ./app
COPY config ./config
COPY policies ./policies
COPY static ./static
RUN uv sync --frozen --no-dev && useradd --create-home --uid 10001 voiceguard && mkdir -p /data && chown -R voiceguard:voiceguard /data /srv/voiceguard
USER 10001:10001
VOLUME ["/data"]
EXPOSE 8000
CMD ["/srv/voiceguard/.venv/bin/uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
