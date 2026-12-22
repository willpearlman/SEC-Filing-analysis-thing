FROM node:24-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOST=0.0.0.0 PORT=8010
WORKDIR /srv/backend
COPY backend/pyproject.toml ./
COPY backend/app ./app
RUN pip install --no-cache-dir -e .
COPY backend/alembic.ini ./
COPY backend/migrations ./migrations
COPY data /srv/data
COPY --from=web /web/dist /srv/frontend/dist
RUN useradd --system app
USER app
EXPOSE 8010
CMD ["python", "-m", "app.start"]
