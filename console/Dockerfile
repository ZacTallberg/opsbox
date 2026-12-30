# The operator console app. Built on the box from a clean export of a commit (tools/check-console.sh)
# and handed to dokku with `dokku git:from-image ops ops:<sha>` (tools/ship-console.sh app).
# The base image by the digest pinned in install/pins.lock, and every package by the sha256 of its wheel
# (requirements.lock, made from requirements.txt by bin/opsbox-pin-requirements; docs/ADR/K010).
FROM docker.io/library/python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=5000 DJANGO_SETTINGS_MODULE=project_site.settings
WORKDIR /app
COPY requirements.txt requirements.lock ./
RUN grep -qx "# requirements.txt sha256 $(sha256sum requirements.txt | cut -d' ' -f1)" requirements.lock \
 || { echo "requirements.txt has changed since requirements.lock was made: run opsbox-pin-requirements requirements.txt" >&2; exit 1; }; \
 pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.lock
COPY . /app
RUN DEBUG=1 python manage.py collectstatic --noinput
EXPOSE 5000
# Migrating on boot guarantees the tables exist before the first request. One worker: the app is a
# sign-in and a page shell; the agent, its terminal bridge and its control plane run on the host.
CMD ["sh", "-c", "python manage.py migrate --noinput && exec uvicorn project_site.asgi:application --host 0.0.0.0 --port ${PORT} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
