FROM node:20-bookworm-slim AS frontend
ENV CYPRESS_INSTALL_BINARY=0
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm install
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
COPY --from=frontend /app/frontend/build ./backend/static
COPY config.yaml ./
COPY .env.default ./
RUN mkdir -p /data
EXPOSE 8000
CMD ["python", "-m", "backend"]
