# Build from the repo root:  docker build -f services/media/Dockerfile .
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY common/requirements.txt common-requirements.txt
RUN pip install --no-cache-dir -r common-requirements.txt
COPY common/therapy_common /app/therapy_common
COPY services/__init__.py /app/services/__init__.py
COPY services/media /app/services/media
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1
CMD ["python", "-m", "services.media.app.worker"]
