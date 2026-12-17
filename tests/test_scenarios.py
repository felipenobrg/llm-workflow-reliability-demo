import pytest
from fastapi.testclient import TestClient
from app.main import create_app


@pytest.mark.parametrize("case,orders,attempts,status", [
    ("confirmed-order", 1, 1, "ordered"),
    ("repeated-request", 1, 1, "ordered"),
    ("tenant-boundary", 0, 0, "open"),
    ("uncertain-result", 0, 1, "needs_review"),
    ("changed-cart", 0, 0, "open"),
    ("read-only-identity", 0, 0, "open"),
])
def test_isolated_scenario_checks_persisted_state(tmp_path, case, orders, attempts, status):
    with TestClient(create_app(tmp_path / "main.sqlite")) as client:
        response = client.post(f"/api/scenarios/{case}/run")
        assert response.status_code == 200
        data = response.json()
        assert data["passed"] is True
        assert all(check["passed"] for check in data["checks"])
        assert len(data["state"]["orders"]) == orders
        assert data["state"]["simulated_gateway_attempts"] == attempts
        assert data["state"]["cart"]["status"] == status
        assert data["live_model_calls"] == 0
        assert all(step["duration_ms"] >= 0 for step in data["steps"])
        # Running the scenario must not mutate the persistent API fixture database.
        state = client.get("/api/state", headers={"X-Demo-Token": "alpha-operator-demo"}).json()
        assert state["orders"] == []
        assert state["cart"]["quantity"] == 0


def test_unknown_scenario_is_not_executed(tmp_path):
    with TestClient(create_app(tmp_path / "main.sqlite")) as client:
        assert client.post("/api/scenarios/not-a-case/run").status_code == 404
