FROM python:3.12-slim
WORKDIR /app
COPY requirements.lock.txt ./
RUN pip install --no-cache-dir -r requirements.lock.txt && useradd --uid 10001 --create-home bhoomi && mkdir /data && chown bhoomi:bhoomi /data
COPY app ./app
COPY scripts/backup-database.py ./scripts/backup-database.py
USER bhoomi
ENV DATABASE_PATH=/data/bhoomi.db PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
