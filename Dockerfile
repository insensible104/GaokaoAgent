# Stage 1: Build React Frontend
FROM node:20-alpine AS frontend-builder

WORKDIR /app/frontend
COPY frontend/package.json ./
COPY frontend/package-lock.json ./
RUN npm ci
COPY data/evidence_autopilot/real_case_v0.json /app/data/evidence_autopilot/real_case_v0.json
COPY frontend/ ./
RUN npm run build

# Stage 2: FastAPI Backend (Converged GaokaoAgent v2)
FROM python:3.11-slim AS backend

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend/src \
    GAOKAO_V2_DB_PATH=/app/runs/gaokao_v2.db

WORKDIR /app/backend

# Install uv
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && \
    curl -LsSf https://astral.sh/uv/install.sh | sh && \
    rm -rf /var/lib/apt/lists/*
ENV PATH="/root/.local/bin:$PATH"

# Copy backend deps first for better layer caching
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev

# Copy backend source, data, evidence, and built frontend
COPY backend/ ./
COPY data/evidence_autopilot /app/data/evidence_autopilot
COPY --from=frontend-builder /app/frontend/dist /app/frontend/dist

EXPOSE 8000
CMD ["uv", "run", "uvicorn", "gaokao_v2.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
