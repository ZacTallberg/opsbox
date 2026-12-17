# The operator console app. Built on the box from a clean export of a commit (tools/check-console.sh)
# and handed to dokku with `dokku git:from-image ops ops:<sha>` (tools/ship-console.sh app).
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=5000 DJANGO_SETTINGS_MODULE=project_site.settings
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . /app
RUN DEBUG=1 python manage.py collectstatic --noinput
EXPOSE 5000
# Migrating on boot guarantees the tables exist before the first request. One worker: the app is a
# sign-in and a page shell; the agent, its terminal bridge and its control plane run on the host.
CMD ["sh", "-c", "python manage.py migrate --noinput && exec uvicorn project_site.asgi:application --host 0.0.0.0 --port ${PORT} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]
