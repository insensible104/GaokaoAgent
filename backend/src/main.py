"""Thin compatibility entrypoint exporting the converged GaokaoAgent v2 FastAPI app."""

from gaokao_v2.api.app import app, create_app

__all__ = ["app", "create_app"]


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("gaokao_v2.api.app:app", host="0.0.0.0", port=8000, reload=False)
