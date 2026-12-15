"""GET /api/contracts/closing (docs/specs/order-confirmation.md 3.6). Invented data only."""

import pytest

from permita38.core import rights

from .conftest import PASSWORD, _login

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


def invoice(store, iid, price, status="sent", day="2026-11-10", project=PRJ, **extra):
    row = {"id": iid, "status": status, "date": day, "project_id": project, "customer_id": CUST, "vat_rate": 19,
           "lines": [{"description": "x", "qty": 1, "price": price}], **extra}  # fmt: skip
    store.save("invoices", row)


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
    invoice(store, "inv0000002", 1500, "paid", day="2027-02-05")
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


def test_draft_or_cancelled_next_to_a_paid_invoice_do_not_block_ready(store, boss_client):
    contract(store)
    invoice(store, "inv0000001", 4000, "paid")
    invoice(store, "inv0000002", 900, "draft")
    invoice(store, "inv0000003", 900, "cancelled")
    assert closing(boss_client)["contr00001"] == {
        "value": "4000.00", "invoiced": "4000.00", "open": "0.00", "all_paid": True, "ready": True,
    }  # fmt: skip


def test_over_invoiced_is_ready_with_negative_open(store, boss_client):
    contract(store)
    invoice(store, "inv0000001", 5000, "paid")
    assert closing(boss_client)["contr00001"] == {
        "value": "4000.00", "invoiced": "5000.00", "open": "-1000.00", "all_paid": True, "ready": True,
    }  # fmt: skip


def test_invoice_of_another_project_is_ignored(store, boss_client):
    store.save("projects", {"id": "projaaaa02", "name": "Other", "customer_id": CUST, "kind": "customer"})
    contract(store)
    invoice(store, "inv0000001", 4000, "paid", project="projaaaa02")
    assert closing(boss_client)["contr00001"] == {
        "value": "4000.00", "invoiced": "0.00", "open": "4000.00", "all_paid": False, "ready": False,
    }  # fmt: skip


def test_rate_falls_back_from_contract_to_project_to_customer(store, boss_client):
    store.save_settings({**store.settings(), "default_rate": 0})
    contract(store, rate=None)
    assert closing(boss_client)["contr00001"]["value"] == "0.00"
    store.save("customers", {"id": CUST, "name": "Orchard Demo", "rate": 50})
    assert closing(boss_client)["contr00001"]["value"] == "2000.00"
    store.save("projects", {"id": PRJ, "name": "Orchard", "customer_id": CUST, "kind": "customer", "rate": 80})
    assert closing(boss_client)["contr00001"]["value"] == "3200.00"
    contract(store, rate=100)
    assert closing(boss_client)["contr00001"]["value"] == "4000.00"


def test_invoice_30_days_after_the_end_counts_and_61_days_does_not(store, boss_client):
    contract(store)  # ends 2026-11-30
    invoice(store, "inv0000001", 1000, "paid", day="2026-12-30")  # +30
    invoice(store, "inv0000002", 500, "paid", day="2027-01-30")  # +61
    invoice(store, "inv0000003", 200, "paid", day="2027-01-29")  # +60 counts
    got = closing(boss_client)["contr00001"]
    assert got["invoiced"] == "1200.00" and got["open"] == "2800.00"


def test_service_to_decides_before_the_invoice_date(store, boss_client):
    contract(store)
    invoice(store, "inv0000001", 1000, "paid", day="2027-03-01", service_to="2026-11-20")
    invoice(store, "inv0000002", 700, "paid", day="2026-11-20", service_to="2027-03-01")
    assert closing(boss_client)["contr00001"]["invoiced"] == "1000.00"


def test_offer_id_attribution_beats_project_and_date(store, boss_client):
    contract(store, offer_id="offeraaaa01")
    invoice(store, "inv0000001", 1000, "paid", day="2027-06-01", project=None, offer_id="offeraaaa01")
    invoice(
        store, "inv0000002", 500, "paid", offer_id="offeraaaa99"
    )  # names an offer without contract (R2.2): no count
    got = closing(boss_client)["contr00001"]
    assert got["invoiced"] == "1000.00" and got["all_paid"] is True


def test_offer_id_invoice_does_not_count_for_other_contracts(store, boss_client):
    contract(store, "contr00001", offer_id="offeraaaa01", end="2026-11-30")
    contract(store, "contr00002", offer_id="offeraaaa02", end="2026-12-31", start="2026-12-01")
    invoice(store, "inv0000001", 1000, "paid", day="2026-11-10", offer_id="offeraaaa02")
    got = closing(boss_client)
    assert got["contr00001"]["invoiced"] == "0.00" and got["contr00002"]["invoiced"] == "1000.00"


def test_earliest_ending_contract_wins_in_the_grace_window(store, boss_client):
    contract(store, "contr00001", start="2026-11-01", end="2026-11-30")
    contract(store, "contr00002", start="2026-12-01", end="2026-12-31")
    invoice(store, "inv0000001", 1000, "paid", day="2026-12-05")  # in c1's grace and in c2's period
    got = closing(boss_client)
    assert got["contr00001"]["invoiced"] == "1000.00" and got["contr00002"]["invoiced"] == "0.00"


def test_closing_without_invoices_read_is_403(app, store, boss_client, monkeypatch):
    r = boss_client.post(
        "/api/users", json={"username": "accx", "name": "Acc", "role": "accountant", "password": PASSWORD}
    )
    assert r.status_code == 200, r.text
    acc = _login(app, "accx")
    assert acc.get("/api/contracts/closing").status_code == 200
    monkeypatch.setitem(rights.MATRIX["accountant"], "invoices", (rights.Scope.NONE, rights.Scope.NONE))
    assert acc.get("/api/contracts/closing").status_code == 403


def test_invoice_naming_another_offer_on_the_same_project_does_not_count(store, boss_client):
    contract(store, offer_id="offeraaaa01")
    invoice(store, "inv0000001", 1000, "paid", offer_id="offeraaaa02")  # same project and period, other offer
    invoice(store, "inv0000002", 400, "paid")  # no offer: project and date
    got = closing(boss_client)["contr00001"]
    assert got["invoiced"] == "400.00" and got["ready"] is False


def pay(store, iid, cents, pid, day="2026-11-12"):
    store.save("payments", {"id": pid, "document_id": iid, "date": day, "amount_cents": cents, "method": "bank",
                            "kind": "payment", "created_at": 1, "created_by": "userxxxx01"})  # fmt: skip


def test_a_final_invoice_next_to_a_paid_one_is_not_paid(store, boss_client):
    contract(store)
    invoice(store, "inv0000001", 2500, "paid")
    invoice(store, "inv0000002", 1500, "final")
    got = closing(boss_client)["contr00001"]
    assert got["all_paid"] is False and got["ready"] is False and got["invoiced"] == "4000.00"


def test_a_sent_invoice_covered_by_payment_rows_is_paid(store, boss_client):
    contract(store)
    invoice(store, "inv0000001", 4000, "sent", vat_rate=0)
    pay(store, "inv0000001", 300000, "pay0000001")
    pay(store, "inv0000001", 100000, "pay0000002")
    assert closing(boss_client)["contr00001"] == {
        "value": "4000.00", "invoiced": "4000.00", "open": "0.00", "all_paid": True, "ready": True,
    }  # fmt: skip


def test_a_stornoed_invoice_is_excluded_like_a_cancelled_one(store, boss_client):
    contract(store)
    invoice(store, "inv0000001", 4000, "paid")
    invoice(store, "inv0000002", 100, "sent")  # gross 119.00, fully credited by a storno credit note
    store.save("invoices", {"id": "cn00000001", "kind": "credit_note", "credit_kind": "storno", "status": "sent",
                            "corrects_id": "inv0000002", "date": "2026-11-11", "number": "G-1",
                            "issued": {"gross": 11900, "net": 10000, "vat": 1900}})  # fmt: skip
    assert closing(boss_client)["contr00001"] == {
        "value": "4000.00", "invoiced": "4000.00", "open": "0.00", "all_paid": True, "ready": True,
    }  # fmt: skip


def test_a_raw_paid_status_with_an_open_amount_is_not_paid(store, boss_client):
    contract(store)
    invoice(store, "inv0000001", 4000, "paid", vat_rate=0)
    pay(store, "inv0000001", 100000, "pay0000001")  # 1000.00 of 4000.00: partial payment rows
    got = closing(boss_client)["contr00001"]
    assert got["all_paid"] is False and got["ready"] is False
