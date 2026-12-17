from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

TOKENS = {"alpha": "alpha-operator-demo", "beta": "beta-operator-demo", "viewer": "alpha-viewer-demo"}


class Clock:
    now = 1800000000.0

    def __call__(self):
        return self.now


@pytest.fixture
def setup(tmp_path):
    clock = Clock()
    path = tmp_path / "synthetic.sqlite"
    with TestClient(create_app(path, clock=clock)) as client:
        yield client, path, clock


def headers(actor="alpha", key="request-0001", outcome="success"):
    return {"X-Demo-Token": TOKENS[actor], "Idempotency-Key": key, "X-Demo-Outcome": outcome}


def propose(client, tool="add_item", *, actor="alpha", key="request-0001", outcome="success", **args):
    cart = "beta-cart" if actor == "beta" else "alpha-cart"
    return client.post("/api/proposals", headers=headers(actor, key, outcome), json={"tool": tool, "arguments": {"cart_id": cart, **args}})


def state(client, actor="alpha"):
    r = client.get("/api/state", headers=headers(actor))
    assert r.status_code == 200
    return r.json()


def add(client, actor="alpha", key="add-item-0001", quantity=2):
    r = propose(client, actor=actor, key=key, product_id="coffee", quantity=quantity)
    assert r.status_code == 200, r.text
    return r.json()


def confirm(client, actor="alpha"):
    cart = "beta-cart" if actor == "beta" else "alpha-cart"
    r = client.post("/api/confirmations", headers=headers(actor), json={"cart_id": cart, "confirmed": True})
    assert r.status_code == 201, r.text
    return r.json()["confirmation_id"]


def test_authentication_is_required(setup):
    c, _, _ = setup
    assert c.get("/api/state").status_code == 401
    assert c.get("/api/state", headers={"X-Demo-Token": "not-a-token"}).status_code == 401


def test_read_only_identity_cannot_write_or_replay_operator_result(setup):
    c, _, _ = setup
    add(c)
    r = propose(c, actor="viewer", key="add-item-0001", product_id="coffee", quantity=2)
    assert r.status_code == 403
    assert state(c)["cart"]["quantity"] == 2


def test_cross_tenant_cart_is_not_found_and_has_no_effect(setup):
    c, _, _ = setup
    r = propose(c, cart_id="beta-cart", product_id="coffee", quantity=2)
    assert r.status_code == 404
    assert state(c, "beta")["cart"]["quantity"] == 0


def test_model_cannot_supply_prices_or_add_unknown_tools(setup):
    c, _, _ = setup
    assert propose(c, product_id="coffee", quantity=2, price_cents=1).status_code == 422
    assert propose(c, tool="delete_all").status_code == 422
    assert state(c)["orders"] == []


@pytest.mark.parametrize("quantity,expected", [(0, 422), (-1, 422), (True, 422), (100, 422), (21, 409)])
def test_quantity_and_stock_limits(setup, quantity, expected):
    c, _, _ = setup
    assert propose(c, product_id="coffee", quantity=quantity).status_code == expected
    assert state(c)["cart"]["quantity"] == 0


def test_checkout_uses_catalog_prices_and_explicit_confirmation(setup):
    c, _, _ = setup
    add(c)
    ticket = confirm(c)
    r = propose(c, "checkout", key="checkout-0001", confirmation_id=ticket)
    assert r.status_code == 200
    assert r.json()["order"]["total_cents"] == 1200
    assert len(state(c)["orders"]) == 1


def test_repeating_add_does_not_increment_twice_and_changed_payload_conflicts(setup):
    c, _, _ = setup
    add(c)
    r = propose(c, key="add-item-0001", product_id="coffee", quantity=2)
    assert r.status_code == 200 and r.json()["replayed"] is True
    assert state(c)["cart"]["quantity"] == 2
    assert propose(c, key="add-item-0001", product_id="coffee", quantity=3).status_code == 409


def test_confirmation_is_required_and_bound_to_cart_version(setup):
    c, _, _ = setup
    add(c)
    assert propose(c, "checkout", key="checkout-0000", confirmation_id="invented-ticket").status_code == 409
    ticket = confirm(c)
    add(c, key="add-item-0002", quantity=1)
    assert propose(c, "checkout", key="checkout-0001", confirmation_id=ticket).status_code == 409
    assert state(c)["orders"] == []


def test_expired_confirmation_does_not_create_an_order(setup):
    c, _, clock = setup
    add(c)
    ticket = confirm(c)
    clock.now += 301
    assert propose(c, "checkout", key="checkout-0001", confirmation_id=ticket).status_code == 409
    assert state(c)["orders"] == []


def test_idempotency_survives_application_restart(setup):
    c, path, clock = setup
    add(c)
    ticket = confirm(c)
    first = propose(c, "checkout", key="checkout-0001", confirmation_id=ticket).json()
    with TestClient(create_app(path, clock=clock)) as restarted:
        replay = propose(restarted, "checkout", key="checkout-0001", confirmation_id=ticket)
        assert replay.status_code == 200
        assert replay.json()["order"]["id"] == first["order"]["id"]
        assert replay.json()["replayed"] is True
        assert len(state(restarted)["orders"]) == 1


def test_concurrent_distinct_keys_cannot_duplicate_the_business_operation(setup):
    c, _, _ = setup
    add(c)
    ticket = confirm(c)
    def checkout(i):
        return propose(c, "checkout", key=f"checkout-{i:04}", confirmation_id=ticket)
    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(checkout, range(8)))
    assert all(r.status_code == 200 for r in responses)
    assert len({r.json()["order"]["id"] for r in responses}) == 1
    assert len(state(c)["orders"]) == 1
    assert state(c)["simulated_gateway_attempts"] == 1


def test_uncertain_result_is_preserved_and_not_automatically_retried(setup):
    c, _, _ = setup
    add(c)
    ticket = confirm(c)
    first = propose(c, "checkout", key="checkout-0001", outcome="uncertain", confirmation_id=ticket)
    assert first.status_code == 202
    for key in ["checkout-0001", "checkout-0002"]:
        assert propose(c, "checkout", key=key, outcome="success", confirmation_id=ticket).status_code == 202
    s = state(c)
    assert s["cart"]["status"] == "needs_review"
    assert s["simulated_gateway_attempts"] == 1
    assert len(s["handoffs"]) == 1
    assert s["orders"] == []


def test_same_key_is_scoped_to_tenant_and_actor(setup):
    c, _, _ = setup
    add(c, "alpha", key="shared-key-0001")
    add(c, "beta", key="shared-key-0001")
    assert state(c, "alpha")["cart"]["total_cents"] == 1200
    assert state(c, "beta")["cart"]["total_cents"] == 1800


def test_two_writers_in_same_tenant_have_independent_replays(setup, monkeypatch):
    from app.engine import IDENTITIES, Principal

    c, _, _ = setup
    monkeypatch.setitem(IDENTITIES, "second-writer-demo", Principal("alpha", "operator-a2", True))
    first = add(c, key="same-key-two-actors", quantity=1)
    other_headers = {"X-Demo-Token": "second-writer-demo", "Idempotency-Key": "same-key-two-actors"}
    proposal = {"tool": "add_item", "arguments": {"cart_id": "alpha-cart", "product_id": "coffee", "quantity": 2}}
    second = c.post("/api/proposals", headers=other_headers, json=proposal)
    assert second.status_code == 200
    assert first["replayed"] is False and second.json()["replayed"] is False
    assert state(c)["cart"]["quantity"] == 3
    replay = c.post("/api/proposals", headers=other_headers, json=proposal)
    assert replay.status_code == 200 and replay.json()["replayed"] is True
    assert state(c)["cart"]["quantity"] == 3


def test_empty_cart_and_missing_idempotency_key_are_rejected(setup):
    c, _, _ = setup
    assert c.post("/api/confirmations", headers=headers(), json={"cart_id": "alpha-cart", "confirmed": True}).status_code == 409
    assert c.post("/api/proposals", headers={"X-Demo-Token": TOKENS["alpha"]}, json={"tool": "add_item", "arguments": {"cart_id": "alpha-cart", "product_id": "coffee", "quantity": 1}}).status_code == 422
