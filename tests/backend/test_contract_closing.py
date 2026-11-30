"""GET /api/contracts/closing (docs/specs/order-confirmation.md 3.6). Invented data only."""

import pytest

CUST, PRJ = "custaaaa01", "projaaaa01"


@pytest.fixture
def store(app, boss_client):
    s = app.state.services.store
    s.save_settings({**s.settings(), "state": "BY"})
    s.save("customers", {"id": CUST, "name": "Orchard Demo"})
    s.save("projects", {"id": PRJ, "name": "Orchard", "customer_id": CUST, "kind": "customer", "status": "active"})
    return s


def contract(store, cid="contr00001", **kw):
    row = {"id": cid, "title": cid, "project_id": PRJ, "customer_id": CUST, "status": "confirmed",
           "start": "2026-11-01", "end": "2026-11-30", "total_hours": 40, "rate": 100, **kw}  # fmt: skip
    store.save("contracts", {k: v for k, v in row.items() if v is not None})


def invoice(store, iid, price, status="sent", day="2026-11-10", project=PRJ):
    store.save("invoices", {"id": iid, "status": status, "date": day, "project_id": project, "customer_id": CUST,
                            "vat_rate": 19, "lines": [{"description": "x", "qty": 1, "price": price}]})  # fmt: skip


def closing(boss_client):
    r = boss_client.get("/api/contracts/closing")
    assert r.status_code == 200, r.text
    return r.json()


def test_oracle_40h_at_100_with_two_invoices(store, boss_client):
    contract(store)
    invoice(store, "inv0000001", 2500, "paid")
    invoice(store, "inv0000002", 1500, "sent")
    assert closing(boss_client) == {
        "contr00001": {"value": "4000.00", "invoiced": "4000.00", "open": "0.00", "all_paid": False, "ready": False}
    }
    invoice(store, "inv0000002", 1500, "paid")
    got = closing(boss_client)["contr00001"]
    assert got["all_paid"] is True and got["ready"] is True


def test_invoice_outside_the_period_is_not_counted(store, boss_client):
    contract(store)
    invoice(store, "inv0000001", 2500, "paid")
    invoice(store, "inv0000002", 1500, "paid", day="2026-12-05")
    assert closing(boss_client)["contr00001"] == {
        "value": "4000.00", "invoiced": "2500.00", "open": "1500.00", "all_paid": True, "ready": False,
    }  # fmt: skip


def test_draft_invoice_is_ignored_and_no_invoice_is_never_ready(store, boss_client):
    contract(store, total_hours=0.5, rate=100)
    invoice(store, "inv0000001", 100, "draft")
    got = closing(boss_client)["contr00001"]
    assert got == {"value": "50.00", "invoiced": "0.00", "open": "50.00", "all_paid": False, "ready": False}


def test_contract_without_rate_is_never_ready(store, boss_client):
    store.save_settings({**store.settings(), "default_rate": 0})  # no contract, project, customer or default rate
    contract(store, rate=None)
    invoice(store, "inv0000001", 100, "paid")
    got = closing(boss_client)["contr00001"]
    assert got["value"] == "0.00" and got["all_paid"] is True and got["ready"] is False


def test_weekly_contract_value_uses_the_overview_demand(store, boss_client):
    # Mon 2026-11-02 .. Fri 2026-11-13: two full weeks, 10 h per week = 20 h x 100.00
    contract(store, total_hours=None, hours_per_week=10, start="2026-11-02", end="2026-11-13")
    invoice(store, "inv0000001", 2000, "paid")
    assert closing(boss_client)["contr00001"] == {
        "value": "2000.00", "invoiced": "2000.00", "open": "0.00", "all_paid": True, "ready": True,
    }  # fmt: skip


def test_done_project_is_listed_and_other_statuses_are_not(store, boss_client):
    store.save("projects", {"id": PRJ, "name": "Orchard", "customer_id": CUST, "kind": "customer", "status": "done"})
    contract(store)
    contract(store, "contr00002", status="done")
    assert list(closing(boss_client)) == ["contr00001"]
