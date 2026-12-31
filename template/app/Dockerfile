# __APP__. Built on the box from a clean export of a commit and handed to dokku (`ship __APP__`).
# The base image by its digest, and every package by the sha256 of its wheel: requirements.lock, which
# `opsbox-pin-requirements` makes from requirements.txt. After changing requirements.txt, run it.
FROM docker.io/library/python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=5000 DJANGO_SETTINGS_MODULE=project_site.settings
WORKDIR /app
COPY requirements.txt requirements.lock ./
RUN grep -qx "# requirements.txt sha256 $(sha256sum requirements.txt | cut -d' ' -f1)" requirements.lock \
 || { echo "requirements.txt has changed since requirements.lock was made: run opsbox-pin-requirements requirements.txt" >&2; exit 1; }; \
 pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.lock
COPY . /app
RUN DEBUG=1 python manage.py collectstatic --noinput
EXPOSE 5000
# Migrating on boot guarantees the tables exist before the first request.
CMD ["sh", "-c", "python manage.py migrate --noinput && exec uvicorn project_site.asgi:application --host 0.0.0.0 --port ${PORT} --workers 2 --proxy-headers --forwarded-allow-ips='*'"]
