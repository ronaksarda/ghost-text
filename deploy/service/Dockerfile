# Build from the repository root: docker build -f deploy/service/Dockerfile .
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 GHOST_TEXT_MODEL_DIR=/opt/ghost-text-model GHOST_TEXT_LOG=/log/ghost.jsonl
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY ghost_text ghost_text
COPY hooks hooks
RUN pip install --no-cache-dir ".[server,local]"
WORKDIR /
# The small model is part of the image, so the service needs no internet. Scoring one line proves that it loads.
RUN rm -rf /src && python -c "from ghost_text.judge import local; local.download(); local.score('does the model load')"
RUN useradd --no-create-home ghost && mkdir /log && chown ghost /log
USER ghost
EXPOSE 8484
HEALTHCHECK --start-period=20s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8484/health', timeout=5)"]
CMD ["ghost-text", "serve", "--host", "0.0.0.0"]
