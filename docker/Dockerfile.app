FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl gnupg2 unixodbc-dev libgomp1 ca-certificates \
    && curl -fsSL https://packages.microsoft.com/keys/microsoft.asc | gpg --dearmor -o /usr/share/keyrings/microsoft-prod.gpg \
    && echo "deb [arch=amd64,arm64 signed-by=/usr/share/keyrings/microsoft-prod.gpg] https://packages.microsoft.com/debian/12/prod bookworm main" > /etc/apt/sources.list.d/mssql-release.list \
    && apt-get update \
    && ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql18 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    fastapi>=0.110 uvicorn[standard]>=0.27 httpx>=0.27 \
    sqlalchemy>=2.0 pyodbc>=5.1 numpy>=1.26 \
    scikit-learn>=1.4 xgboost>=2.0 joblib>=1.3

COPY config /app/config
COPY database /app/database
COPY etl /app/etl
COPY dashboard /app/dashboard
COPY ml_service /app/ml_service
COPY ml_training/*.json /app/ml_training/

EXPOSE 8050
