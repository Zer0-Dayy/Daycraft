FROM python:3.12-slim-bookworm
LABEL org.opencontainers.image.source="https://github.com/Zer0-Dayy/Daycraft"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DAYCRAFT_DB=/data/daycraft.sqlite3
WORKDIR /app

COPY requirements.txt .
RUN --mount=type=secret,id=pypi_ca,target=/etc/ssl/certs/ca-certificates.crt \
    PIP_CERT=/etc/ssl/certs/ca-certificates.crt pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 daycraft \
    && useradd --uid 10001 --gid daycraft --no-create-home daycraft \
    && install -d -o daycraft -g daycraft /data \
    && install -o daycraft -g daycraft /dev/null /data/.daycraft
COPY daycraft ./daycraft
RUN chmod -R a+rX ./daycraft

USER daycraft
EXPOSE 3003
HEALTHCHECK --interval=30s --timeout=4s --start-period=10s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:3003/health', timeout=3).close()"]
CMD ["gunicorn", "--bind", "0.0.0.0:3003", "--threads", "4", "daycraft:create_app()"]
