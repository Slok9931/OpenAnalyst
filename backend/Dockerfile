FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv

# The libraries first, so that changing the code does not download them again.
COPY pyproject.toml ./
RUN mkdir app && touch app/__init__.py \
    && pip install . && pip uninstall --yes openanalyst-backend && rm -r app

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
# Made-up data and answers, used only with DEMO_MODE.
COPY demo ./demo

RUN useradd --uid 10001 --no-create-home analyst \
    && mkdir -p /data/uploads && chown -R analyst /data
USER analyst
EXPOSE 8000

# One process: rate limits and the limit on running queries are kept in memory.
# The proxy headers are safe to trust, because only the proxy can reach this port.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*' --timeout-graceful-shutdown 20"]
