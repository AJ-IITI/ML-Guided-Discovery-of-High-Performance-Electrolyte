FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
WORKDIR /srv
COPY website/requirements.txt website/requirements-coordination.txt /srv/website/
RUN python -m pip install --no-cache-dir -r /srv/website/requirements-coordination.txt
COPY website/app /srv/website/app
COPY website/static /srv/website/static
COPY data/raw/oedb_electrolytes_v2026_05_11.csv /srv/data/raw/oedb_electrolytes_v2026_05_11.csv
USER 10001
WORKDIR /srv/website
CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
