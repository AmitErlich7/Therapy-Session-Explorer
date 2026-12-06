# Build from the repo root:  docker build -f services/analysis/Dockerfile .
FROM python:3.12-slim
WORKDIR /app
COPY common/requirements.txt common-requirements.txt
COPY services/analysis/requirements.txt analysis-requirements.txt
RUN pip install --no-cache-dir -r common-requirements.txt -r analysis-requirements.txt
COPY common/therapy_common /app/therapy_common
COPY services/__init__.py /app/services/__init__.py
COPY services/analysis /app/services/analysis
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1
CMD ["python", "-m", "services.analysis.app.worker"]
