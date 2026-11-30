"""Order confirmations: project/customer cross-check, sanity warnings, duplicate-number startup check."""

import logging
from datetime import date, timedelta

from permita38.api.deps import log_duplicate_numbers

TODAY = date.today()


def _setup(c):
    a = c.post("/api/customers", json={"name": "Alpha Demo"}).json()
    b = c.post("/api/customers", json={"name": "Beta Demo"}).json()
    pb = c.post("/api/projects", json={"name": "PB", "customer_id": b["id"]}).json()
    return a, b, pb


def test_project_of_other_customer_is_refused(boss_client):
    c = boss_client
    a, b, pb = _setup(c)
    r = c.post("/api/order_confirmations", json={"customer_id": a["id"], "project_id": pb["id"]})
    assert r.status_code == 422
    ok = c.post("/api/order_confirmations", json={"customer_id": b["id"], "project_id": pb["id"]})
    assert ok.status_code == 200, ok.text
    r = c.put(f"/api/order_confirmations/{ok.json()['id']}", json={"customer_id": a["id"], "project_id": pb["id"]})
    assert r.status_code == 422


def test_internal_project_is_refused(boss_client):
    c = boss_client
    mine = c.post("/api/projects", json={"name": "Own", "kind": "internal"}).json()
    r = c.post("/api/order_confirmations", json={"project_id": mine["id"]})
    assert r.status_code == 409


def test_sanity_warnings_name_the_kind(boss_client):
    c = boss_client
    a, _, _ = _setup(c)
    far = (TODAY + timedelta(days=400)).isoformat()
    r = c.post(
        "/api/order_confirmations",
        json={"customer_id": a["id"], "date": far, "lines": [{"description": "x", "qty": 1, "price": 0}]},
    )
    assert r.status_code == 200, r.text
    warns = {w["code"]: w for w in r.json()["sanity_warnings"]}
    assert "order_confirmation.date.far_future" in warns
    assert "order_confirmation.total_zero" in warns
    assert "order confirmation" in warns["order_confirmation.total_zero"]["message"]


def test_duplicate_number_check_includes_order_confirmations(caplog):
    class Store:
        def settings(self):
            return {}

        def list(self, coll):
            if coll == "order_confirmations":
                return [{"id": "a", "number": "AB-1"}, {"id": "b", "number": "AB-1"}]
            return []

    with caplog.at_level(logging.ERROR):
        log_duplicate_numbers(Store())
    assert "AB-1" in caplog.text
