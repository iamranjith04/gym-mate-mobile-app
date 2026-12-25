FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 GYM_MATE_DB=/data/gym-mate.sqlite3
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt \
    && groupadd --gid 10001 gymmate \
    && useradd --uid 10001 --gid gymmate --no-create-home gymmate \
    && mkdir -p /data && chown gymmate:gymmate /data && chmod 700 /data
COPY backend /app/backend
COPY scripts /app/scripts
USER gymmate
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port 8000 --no-access-log --proxy-headers --forwarded-allow-ips \"${GYM_MATE_TRUSTED_PROXIES:-127.0.0.1}\""]
