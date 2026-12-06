# Build from the repo root:  docker build -f services/transcription/Dockerfile .
FROM python:3.12-slim
WORKDIR /app
COPY common/requirements.txt common-requirements.txt
COPY services/transcription/requirements.txt transcription-requirements.txt
RUN pip install --no-cache-dir -r common-requirements.txt -r transcription-requirements.txt
COPY common/therapy_common /app/therapy_common
COPY services/__init__.py /app/services/__init__.py
COPY services/transcription /app/services/transcription
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1
CMD ["python", "-m", "services.transcription.app.worker"]
