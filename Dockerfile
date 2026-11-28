FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir --requirement requirements.txt \
    && groupadd --system --gid 10001 tradedesk \
    && useradd --system --uid 10001 --gid tradedesk --create-home tradedesk

COPY --chown=tradedesk:tradedesk app.py gunicorn.conf.py docker-entrypoint.sh ./
COPY --chown=tradedesk:tradedesk static ./static
COPY --chown=tradedesk:tradedesk templates ./templates
RUN mkdir -p /app/data && chown tradedesk:tradedesk /app/data \
    && chmod 755 /app/docker-entrypoint.sh

USER tradedesk
EXPOSE 5050

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5050/healthz', timeout=3)"

ENTRYPOINT ["/app/docker-entrypoint.sh"]
CMD ["gunicorn", "--config", "gunicorn.conf.py", "app:app"]
