FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /bin/uv

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    AGENT_WORKSPACE_ROOT=/app/workspace

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ripgrep \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt pyproject.toml ./

RUN uv pip install --system --no-cache -r requirements.txt

COPY . .

RUN mkdir -p /app/workspace /app/logs

EXPOSE 8501

CMD ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0"]
