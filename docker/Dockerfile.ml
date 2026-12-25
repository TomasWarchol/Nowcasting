FROM python:3.12-slim

WORKDIR /app/ml_service

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*

COPY ml_service/requirements.txt /tmp/requirements.txt
# pandas: trening modelu v1 w jednorazowym serwisie model_init (ten sam obraz = te same wersje bibliotek)
RUN grep -viE '^(pyodbc|sqlalchemy)' /tmp/requirements.txt > /tmp/ml-req.txt \
    && pip install --no-cache-dir -r /tmp/ml-req.txt "pandas>=2.1"

COPY config /app/config
COPY ml_service /app/ml_service
COPY ml_training /app/ml_training

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=5s --retries=6 --start-period=30s \
    CMD curl -fsS http://localhost:8000/ready || exit 1

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
