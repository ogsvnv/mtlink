FROM python:3.12-slim AS sandbox

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /opt/mtlink
RUN useradd --system --uid 10001 --create-home --shell /usr/sbin/nologin advisor
COPY mtlink_sdk.py worker.py ./
USER 10001:10001
ENTRYPOINT ["python", "/opt/mtlink/worker.py"]


FROM python:3.12-slim AS runner

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY --from=docker:27-cli /usr/local/bin/docker /usr/local/bin/docker
WORKDIR /app
COPY strategy_runner.py worker.py mtlink_sdk.py ./
COPY tests ./tests
CMD ["python", "/app/strategy_runner.py"]
