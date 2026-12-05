# BIRGSOL Mail Relay — tiny FastAPI service that sends email via Gmail SMTP.
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .

# Render sets $PORT. Shell form so $PORT expands.
EXPOSE 10000
CMD uvicorn app:app --host 0.0.0.0 --port ${PORT:-10000}
