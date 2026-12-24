FROM docker.io/library/python:3.12-slim

ENV APP_ENV=production PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8000
WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Run without administrator rights inside the container.
RUN useradd --system --no-create-home mediconnect
USER mediconnect

EXPOSE 8000
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT} --workers 2 --threads 8 --worker-tmp-dir /dev/shm --no-control-socket --access-logfile - 'app:create_app()'"]
