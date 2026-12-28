FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AUTOHEAL_DB=/data/autoheal.db
WORKDIR /app
COPY requirements.txt requirements-postgres.txt requirements-deploy.txt requirements-advanced.txt ./
ARG AUTOHEAL_ADVANCED=0
RUN pip install --no-cache-dir -r requirements-deploy.txt && useradd -m autoheal && mkdir /data && chown autoheal:autoheal /data
RUN if [ "$AUTOHEAL_ADVANCED" = "1" ]; then pip install --no-cache-dir -r requirements-advanced.txt && pip install --no-cache-dir "torch>=2.6,<3" --index-url https://download.pytorch.org/whl/cpu; fi
COPY advanced_runtime.py temporal_runtime.py local_bert.py advanced_ml.py code_repair_lab.py oidc.py app.py intelligence.py sandbox_service.py storage.py advisor.py process_lab.py lab_worker.py measured_model.py wsgi.py ./
COPY static ./static
COPY models/measured_latency.json ./models/measured_latency.json
COPY models/advanced ./models/advanced
COPY models/bert-temporal ./models/bert-temporal
USER autoheal
EXPOSE 5050
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5050/healthz?ready=1',timeout=3)"
CMD ["gunicorn","--bind","0.0.0.0:5050","--workers","1","--threads","4","wsgi:app"]

