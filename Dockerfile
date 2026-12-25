FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AUTOHEAL_DB=/data/autoheal.db
WORKDIR /app
COPY requirements.txt requirements-postgres.txt requirements-deploy.txt ./
RUN pip install --no-cache-dir -r requirements-deploy.txt && useradd -m autoheal && mkdir /data && chown autoheal:autoheal /data
COPY code_repair_lab.py oidc.py app.py intelligence.py sandbox_service.py storage.py advisor.py process_lab.py lab_worker.py measured_model.py wsgi.py ./
COPY static ./static
COPY models/measured_latency.json ./models/measured_latency.json
COPY models/advanced/advanced_model_report.json ./models/advanced/advanced_model_report.json
USER autoheal
EXPOSE 5050
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5050/healthz?ready=1',timeout=3)"
CMD ["gunicorn","--bind","0.0.0.0:5050","--workers","1","--threads","4","wsgi:app"]

