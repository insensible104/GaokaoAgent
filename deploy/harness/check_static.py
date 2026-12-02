"""Static checks for the Harness Compose deployment assets.

This checker intentionally does not call Docker or start containers. It catches
missing service wiring, accidental secret bundling, and broken build/runtime
entrypoints without pretending to prove image or network health.
"""

from __future__ import annotations

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "docker-compose.harness.yml"
ASSET_DIR = ROOT / "deploy" / "harness"


def require_text(path: Path, *needles: str) -> None:
    text = path.read_text(encoding="utf-8")
    missing = [needle for needle in needles if needle not in text]
    if missing:
        raise AssertionError(f"{path.relative_to(ROOT)} is missing: {missing}")


def check_no_bundled_secret(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    forbidden = ["COPY .env", "COPY backend/.env", "DEEPSEEK_API_KEY=sk-", "api_key: sk-"]
    found = [value for value in forbidden if value in text]
    if found:
        raise AssertionError(f"{path.relative_to(ROOT)} bundles a secret pattern: {found}")


def check_compose() -> None:
    text = COMPOSE.read_text(encoding="utf-8")
    require_text(
        COMPOSE,
        "services:",
        "  api:",
        "  worker:",
        "  frontend:",
        "pathfinder_harness.api:app",
        "pathfinder_harness.worker",
        "/healthz",
        "/readyz",
        "harness-data:",
        "DEEPSEEK_API_KEY: ${DEEPSEEK_API_KEY:-}",
    )
    if len(re.findall(r"^  (api|worker|frontend):$", text, re.MULTILINE)) != 3:
        raise AssertionError("compose must define exactly the three Harness services")
    if text.count("harness-data:/data") < 2:
        raise AssertionError("SQLite volume must be mounted by both API and Worker")
    if 'test: ["CMD", "python", "-c", "import os; os.kill(1, 0)"]' not in text:
        raise AssertionError("Worker must override the API image healthcheck")
    check_no_bundled_secret(COMPOSE)


def check_backend_image() -> None:
    path = ASSET_DIR / "Dockerfile.backend"
    require_text(
        path,
        "FROM python:3.11-slim",
        "COPY backend/src /app/backend/src",
        "PYTHONPATH=/app/backend/src",
        "CMD [\"uvicorn\", \"pathfinder_harness.api:app\"",
        "INSTALL_LEGACY_DEPS=1",
        "USER harness",
    )
    check_no_bundled_secret(path)


def check_frontend_image() -> None:
    path = ASSET_DIR / "Dockerfile.frontend"
    require_text(
        path,
        "FROM node:22-alpine AS build",
        "RUN npm ci",
        "COPY frontend/src ./src",
        "COPY frontend/public ./public",
        "COPY data/evidence_autopilot/real_case_v0.json /data/evidence_autopilot/real_case_v0.json",
        "RUN npm run build",
        "FROM nginx:1.27-alpine",
        "COPY deploy/harness/nginx.conf",
    )
    if "COPY frontend ./" in path.read_text(encoding="utf-8"):
        raise AssertionError("frontend image must not copy local node_modules or test artifacts")
    fixture = ROOT / "data" / "evidence_autopilot" / "real_case_v0.json"
    if not fixture.is_file():
        raise AssertionError(f"missing frontend build fixture: {fixture.relative_to(ROOT)}")
    check_no_bundled_secret(path)
    require_text(
        ASSET_DIR / "nginx.conf",
        "proxy_pass http://api:8001",
        "proxy_buffering off",
        "try_files $uri $uri/ /index.html",
    )


def main() -> None:
    for path in (COMPOSE, ASSET_DIR / "Dockerfile.backend", ASSET_DIR / "Dockerfile.frontend", ASSET_DIR / "nginx.conf"):
        if not path.is_file():
            raise AssertionError(f"missing deployment asset: {path.relative_to(ROOT)}")
    check_compose()
    check_backend_image()
    check_frontend_image()
    print("Harness deployment static checks: PASS")


if __name__ == "__main__":
    main()
