FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --uid 10001 --no-create-home lms
COPY app.py core.py db.py engine.py ./
COPY web ./web
USER 10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=6s --start-period=30s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/health', timeout=5)"]
# Secrets come from mounted files, so they do not show in "docker inspect". libpq reads PGPASSWORD.
CMD ["sh", "-c", "set -e; LMS_SECRET=$(cat /run/secrets/lms_secret); PGPASSWORD=$(cat /run/secrets/db_app_password); LMS_ADMIN_PASSWORD=$(cat /run/secrets/admin_password); export LMS_SECRET PGPASSWORD LMS_ADMIN_PASSWORD; exec waitress-serve --listen=0.0.0.0:8080 --threads=8 --max-request-body-size=9000000 --call app:build"]
