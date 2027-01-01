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
    && install -d -o daycraft -g daycraft /data
COPY daycraft ./daycraft
RUN chmod -R a+rX ./daycraft

EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=4s --start-period=10s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:3000/health', timeout=3).close()"]
ENTRYPOINT ["python", "-m", "daycraft.container"]
CMD ["gunicorn", "--no-control-socket", "--bind", "0.0.0.0:3000", "--threads", "4", "daycraft:create_app()"]
