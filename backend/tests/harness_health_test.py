from pathlib import Path

from fastapi.testclient import TestClient

from pathfinder_harness.api import create_app
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore


def test_healthz_reports_api_liveness_and_harness_version(tmp_path: Path) -> None:
    client = TestClient(create_app(SQLiteStore(tmp_path / "health.db")))

    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "pathfinder-harness-api",
        "harness_version": "1.0.0",
    }


def test_readyz_reports_sqlite_and_optional_adapter_configuration(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "ready.db")
    runtime = HarnessRuntime(store)
    runtime.model_adapter = object()
    runtime.evidence_flow_adapter = object()
    client = TestClient(create_app(store, runtime=runtime))

    response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "harness_version": "1.0.0",
        "checks": {
                "sqlite": {"ok": True},
                "model_adapter": {"configured": True},
                "evidence_adapter": {"configured": True},
                "recommendation_flow": {"configured": False},
            },
    }


def test_readyz_does_not_call_configured_model_adapter(tmp_path: Path) -> None:
    class NoNetworkAdapter:
        def __getattribute__(self, name: str):
            if name not in {"__class__", "__dict__"}:
                raise AssertionError(f"readiness called adapter method: {name}")
            return object.__getattribute__(self, name)

    store = SQLiteStore(tmp_path / "no-network.db")
    runtime = HarnessRuntime(store)
    runtime.model_adapter = NoNetworkAdapter()
    client = TestClient(create_app(store, runtime=runtime))

    response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json()["checks"]["model_adapter"] == {"configured": True}
