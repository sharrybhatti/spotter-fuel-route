FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_DEBUG=0

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN python manage.py collectstatic --noinput

EXPOSE 8000
# One process keeps a single in-memory cache and station index; threads handle concurrency.
CMD ["sh", "-c", "python manage.py migrate --noinput && gunicorn fuelroute.wsgi:application --bind 0.0.0.0:8000 --workers 1 --threads 8 --timeout 60"]
