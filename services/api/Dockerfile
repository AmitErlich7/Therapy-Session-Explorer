# Build from the repo root:  docker build -f services/api/Dockerfile .
FROM python:3.12-slim
WORKDIR /app
COPY common/requirements.txt common-requirements.txt
COPY services/api/requirements.txt api-requirements.txt
RUN pip install --no-cache-dir -r common-requirements.txt -r api-requirements.txt
COPY common/therapy_common /app/therapy_common
COPY services/__init__.py /app/services/__init__.py
COPY services/api /app/services/api
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["uvicorn", "services.api.app.asgi:build", "--factory", "--host", "0.0.0.0", "--port", "8000"]
