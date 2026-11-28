FROM python:3.12-slim

WORKDIR /app/ml_service

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*

COPY ml_service/requirements.txt /tmp/requirements.txt
RUN grep -viE '^(pyodbc|sqlalchemy)' /tmp/requirements.txt > /tmp/ml-req.txt \
    && pip install --no-cache-dir -r /tmp/ml-req.txt

COPY config /app/config
COPY ml_service /app/ml_service

EXPOSE 8000

HEALTHCHECK --interval=20s --timeout=5s --retries=5 \
    CMD curl -fsS http://localhost:8000/health || exit 1

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
