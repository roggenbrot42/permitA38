"""Invoice status "final" (not sent yet): money skips it, numbers and billed time keep it (spec alpha9-fixes B2)."""

import pytest

from permita38.core.repository.sqlite import SQLiteRepository
from permita38.core.service.integrity import IntegrityService


def _invoice(c, cust, price, date="2026-03-01"):
    inv = c.post(
        "/api/invoices",
        json={"customer_id": cust["id"], "date": date, "vat_rate": 19, "lines": [{"qty": 1, "price": price}]},
    )
    assert inv.status_code == 200, inv.text
    return c.post(f"/api/invoices/{inv.json()['id']}/finalize").json()


def _status(c, inv, status, **kw):
    inv = {**inv, "status": status, **kw}
    r = c.put(f"/api/invoices/{inv['id']}", json=inv)
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("accounting", ["eur", "accrual"])
def test_final_is_not_receivable_revenue_or_vat(boss_client, accounting):
    c = boss_client
    assert c.put("/api/settings", json={**c.get("/api/settings").json(), "accounting": accounting}).status_code == 200
    cust = c.post("/api/customers", json={"name": "Alpha Demo"}).json()
    sent = _invoice(c, cust, 1000)  # gross 1,190.00
    final = _invoice(c, cust, 500)  # gross 595.00, stays final
    assert final["status"] == "final"
    _status(c, sent, "sent")
    fin = c.get("/api/finance", params={"year": 2026}).json()
    assert fin["open_receivables"] == "1190.00"
    if accounting == "accrual":
        assert fin["totals"]["revenue"] == "1000.00" and fin["totals"]["vat_out"] == "190.00"
    else:
        assert fin["totals"]["revenue"] == "0.00" and fin["totals"]["vat_out"] == "0.00"
        _status(c, sent, "paid", paid_date="2026-03-05")
        fin = c.get("/api/finance", params={"year": 2026}).json()
        assert fin["open_receivables"] == "0.00"
        assert fin["totals"]["revenue"] == "1000.00" and fin["totals"]["vat_out"] == "190.00"


def test_final_invoice_keeps_billed_time(boss_client):
    c = boss_client
    cust = c.post("/api/customers", json={"name": "Alpha Demo", "rate": 100}).json()
    proj = c.post("/api/projects", json={"name": "P", "customer_id": cust["id"]}).json()
    me = c.get("/api/auth/me").json()
    e = c.post(
        "/api/entries", json={"user_id": me["id"], "date": "2026-03-02", "minutes": 60, "project_id": proj["id"]}
    )
    inv = c.post("/api/invoices/from-time", json={"customer_id": cust["id"]}).json()
    fin = c.post(f"/api/invoices/{inv['id']}/finalize").json()
    assert fin["status"] == "final"
    entry = next(x for x in c.get("/api/entries").json() if x["id"] == e.json()["id"])
    assert entry["invoice_id"] == inv["id"]
    assert c.post("/api/invoices/from-time", json={"customer_id": cust["id"]}).status_code == 400


def test_integrity_numbered_final_invoice_is_clean_and_unnumbered_is_reported(tmp_path):
    repo = SQLiteRepository(tmp_path / "data")
    repo.startup()
    try:
        repo.save("users", {"id": "boss01", "username": "boss", "name": "Demo Boss", "role": "boss"})
        repo.save("customers", {"id": "cust01", "name": "Demo Client"})
        base = {"customer_id": "cust01", "date": "2026-03-01", "lines": []}
        repo.save("invoices", {"id": "inv001", **base, "status": "final", "number": "RE-2026-0001"})
        assert [f.code for f in IntegrityService(repo).run(("numbering.",))] == []
        repo.save("invoices", {"id": "inv002", **base, "status": "final"})
        codes = [(f.code, f.id) for f in IntegrityService(repo).run(("numbering.",))]
        assert ("numbering.final_without_number", "inv002") in codes
    finally:
        repo.close()


def test_procurement_customer_dominance_skips_final_invoices(boss_client, app):
    from datetime import date, timedelta

    c = boss_client
    assert c.put("/api/settings", json={**c.get("/api/settings").json(), "accounting": "accrual"}).status_code == 200
    store = app.state.services.store
    a = store.save("customers", {"name": "Demo Customer A"})
    b = store.save("customers", {"name": "Demo Customer B"})
    day = (date.today() - timedelta(days=10)).isoformat()

    def save(customer, status, net, number):
        store.save(
            "invoices",
            {
                "number": number,
                "status": status,
                "date": day,
                "customer_id": customer["id"],
                "lines": [{"qty": 1, "price": net, "vat": 0}],
            },
        )

    save(a, "sent", 40000, "RE-T-1")
    save(b, "sent", 20000, "RE-T-2")  # A has 66.67 %: below the 83 % default
    assert c.get("/api/finance/commitments").json()["hints"] == []
    save(a, "final", 100000, "RE-T-3")  # would be 140000 of 160000 = 87.5 % if final counted
    assert c.get("/api/finance/commitments").json()["hints"] == []
    save(a, "sent", 100000, "RE-T-4")  # the same invoice once sent does count
    hints = c.get("/api/finance/commitments").json()["hints"]
    assert [h["code"] for h in hints] == ["business.customer_dominance"]
    assert (
        hints[0]["details"]["revenue_customer"] == "140000.00" and hints[0]["details"]["revenue_total"] == "160000.00"
    )


def test_open_receivables_of_documents_skips_final_invoices(app):
    from permita38.core.doc_totals import open_receivables_of_documents

    store = app.state.services.store
    cust = store.save("customers", {"name": "Demo Customer"})

    def save(status, number):
        store.save(
            "invoices",
            {
                "number": number,
                "status": status,
                "date": "2026-03-01",
                "customer_id": cust["id"],
                "lines": [{"qty": 1, "price": 100, "vat": 19}],
            },
        )

    save("final", "RE-T-1")
    assert open_receivables_of_documents(store) == 0  # not issued yet: no receivable
    save("sent", "RE-T-2")  # legacy sent counts as issued
    assert str(open_receivables_of_documents(store)) in ("119", "119.00")
