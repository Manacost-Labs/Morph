FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MORPH_STATE=/state
WORKDIR /app
COPY archetype_engine ./archetype_engine
COPY data ./data

RUN useradd --system --uid 10001 --no-create-home morph \
    && install -d -o morph -g morph /state
USER morph
VOLUME /state
EXPOSE 8090

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8090/health', timeout=4)"]

ENTRYPOINT ["python", "-m", "archetype_engine"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8090", "--queue", "/state/queue.jsonl"]
