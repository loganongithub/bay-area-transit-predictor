# The daily job: fetch a day from S3, infer arrivals, score predictors, load Postgres.
#   docker build -f docker/pipeline.Dockerfile -t transit-pipeline --build-arg CODE_VERSION=$(git describe --always --dirty) .
#   docker run -e DATABASE_URL=... -e S3_BUCKET=... transit-pipeline              # yesterday, from S3
#   docker run -e DATABASE_URL=... -v ./data:/data transit-pipeline 2026-11-27    # local data
FROM python:3.14-slim

RUN useradd --system --uid 10001 --create-home transit \
 && mkdir /data && chown transit /data

WORKDIR /app

# Dependencies first, code second: editing code then rebuilds only the cheap
# layers below; the slow pip install is reused from cache until requirements change.
COPY requirements-pipeline.txt .
RUN pip install --no-cache-dir -r requirements-pipeline.txt

COPY groundtruth/ groundtruth/
COPY scoring/ scoring/
COPY pipeline/ pipeline/
COPY db/ db/
COPY tools/extract.py tools/
COPY logger/logger.py logger/

# No git inside the image, so the commit is baked in at build time and recorded on each run.
ARG CODE_VERSION=unknown
ENV CODE_VERSION=$CODE_VERSION DATA_DIR=/data PYTHONUNBUFFERED=1
USER transit
ENTRYPOINT ["python", "-m", "pipeline.daily"]
CMD ["--from-s3"]
