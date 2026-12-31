FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# System packages pinned by base image tag; Python deps locked in
# requirements.txt. Rebuilds are reproducible from these two files.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p staticfiles media \
    && adduser --disabled-password --gecos "" appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# Entrypoint: migrate (idempotent), collect static for Nginx, seed
# demo data (idempotent), then serve. For multi-replica production,
# run migrate/seed as a one-off job instead of in every replica.
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py collectstatic --noinput && python manage.py seed_data && gunicorn config.wsgi:application --config /app/gunicorn.conf.py"]
