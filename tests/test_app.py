from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def create_order(table=3, items=("adana_kebab", "ayran")):
    response = client.post("/orders", json={"table": table, "items": list(items)})
    assert response.status_code == 201, response.text
    return response.json()


def test_health_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_create_order_calculates_total_and_starts_as_received():
    order = create_order(items=("adana_kebab", "ayran"))
    assert order["status"] == "received"
    assert order["total_price"] == 340 + 45


def test_unknown_menu_item_is_rejected():
    response = client.post("/orders", json={"table": 1, "items": ["pizza"]})
    assert response.status_code == 422
    assert "pizza" in response.json()["detail"]["unknown_items"]


def test_full_order_lifecycle_records_prep_time():
    order = create_order()
    for status in ("preparing", "ready", "served"):
        response = client.patch(f"/orders/{order['id']}/status", json={"status": status})
        assert response.status_code == 200
        assert response.json()["status"] == status
    assert response.json()["prep_seconds"] is not None


def test_invalid_transition_is_rejected():
    order = create_order()
    response = client.patch(f"/orders/{order['id']}/status", json={"status": "served"})
    assert response.status_code == 409


def test_missing_order_returns_404():
    response = client.patch("/orders/999999/status", json={"status": "preparing"})
    assert response.status_code == 404


def test_list_orders_can_filter_by_status():
    order = create_order()
    client.patch(f"/orders/{order['id']}/status", json={"status": "preparing"})
    response = client.get("/orders", params={"status": "preparing"})
    assert response.status_code == 200
    assert all(o["status"] == "preparing" for o in response.json()["orders"])
    assert order["id"] in [o["id"] for o in response.json()["orders"]]


def test_metrics_endpoint_exposes_business_metrics():
    create_order()
    body = client.get("/metrics").text
    assert "orders_created_total" in body
    assert "http_request_duration_seconds_bucket" in body
