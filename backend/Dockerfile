FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
RUN useradd --uid 1000 --user-group --create-home appuser \
    && mkdir -p /data /var/lib/cos-secrets/credentials /run/cos-key \
    && chown -R appuser:appuser /data /var/lib/cos-secrets /run/cos-key \
    && chmod 0700 /data /var/lib/cos-secrets /var/lib/cos-secrets/credentials /run/cos-key
USER appuser
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
