FROM node:22-bookworm-slim AS node
WORKDIR /report
COPY report/package*.json ./
RUN npm ci --omit=dev

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=node /usr/local/bin/node /usr/local/bin/node
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
COPY pyproject.toml ./
COPY quality_platform ./quality_platform
RUN pip install --no-cache-dir --no-deps .
COPY --from=node /report/node_modules ./report/node_modules
COPY report/*.mjs ./report/
COPY alembic.ini ./
COPY migrations ./migrations
RUN useradd --uid 10001 --create-home worker && mkdir /work && chown worker /work
USER 10001
ENV WORK_DIR=/work
CMD ["uvicorn", "quality_platform.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
