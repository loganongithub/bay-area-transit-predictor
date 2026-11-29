# The realtime logger (and the daily static-schedule archiver), standard library only.
#   docker build -f docker/logger.Dockerfile -t transit-logger .
#   docker run --env-file .env -v transit-raw:/data transit-logger                       # poll feeds
#   docker run --env-file .env -v transit-raw:/data transit-logger python fetch_static.py # archive schedules
FROM python:3.14-slim

# Run as an unprivileged user: a bug in the logger can't touch the rest of the container.
RUN useradd --system --uid 10001 --create-home transit \
 && mkdir /data && chown transit /data

WORKDIR /app
COPY logger/logger.py logger/fetch_static.py ./

# Unbuffered output so logs show up in `docker logs` / `kubectl logs` immediately.
ENV DATA_DIR=/data PYTHONUNBUFFERED=1
VOLUME /data
USER transit
CMD ["python", "logger.py"]
