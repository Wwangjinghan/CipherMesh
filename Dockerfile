FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CIPHERMESH_PROFILE=demo-offline \
    DATABASE_URL=sqlite+aiosqlite:////app/.runtime/ciphermesh-demo.db

WORKDIR /app
COPY requirements-demo.txt .
RUN python -m pip install --no-cache-dir -r requirements-demo.txt

COPY alembic.ini .
COPY migrations migrations
COPY config config
COPY benchmarks benchmarks
COPY src src

RUN addgroup --system ciphermesh \
    && adduser --system --ingroup ciphermesh ciphermesh \
    && mkdir -p /app/.runtime \
    && chown -R ciphermesh:ciphermesh /app/.runtime

USER ciphermesh
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=4 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2)"

CMD ["python", "-m", "src.cli", "--profile", "demo-offline", "api", "--host", "0.0.0.0", "--port", "8000"]
