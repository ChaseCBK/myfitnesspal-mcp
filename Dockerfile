FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml README.md NOTICE LICENSE ./
COPY src ./src
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/* \
    && uv pip install --system --no-cache '.[autorefresh]' \
    && playwright install --with-deps chromium

ENV MFP_MCP_DATA_DIR=/data \
    XDG_CONFIG_HOME=/data/config \
    PYTHONUNBUFFERED=1

EXPOSE 8080
CMD ["mfp-mcp", "--http", "--host", "0.0.0.0", "--port", "8080"]
