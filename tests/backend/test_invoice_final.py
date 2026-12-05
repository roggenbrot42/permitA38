"""Invoice status "final" (finalized, not sent yet): finalize, PUT transitions and reopen (spec alpha9-fixes B1)."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from .conftest import PASSWORD, _login

REOPEN_PATH = "/api/invoices/{}/reopen"


@pytest.fixture
def make(boss_client):
    c = boss_client
    cust = c.post("/api/customers", json={"name": "Alpha Demo", "rate": 80}).json()

    def invoice(finalize=True):
        inv = c.post(
            "/api/invoices",
            json={"customer_id": cust["id"], "lines": [{"description": "Work", "qty": 1, "price": 100}]},
        )
        assert inv.status_code == 200, inv.text
        rid = inv.json()["id"]
        if finalize:
            f = c.post(f"/api/invoices/{rid}/finalize")
            assert f.status_code == 200, f.text
        return rid

    return invoice


def _put_status(c, rid, status):
    inv = c.get(f"/api/invoices/{rid}").json()
    inv["status"] = status
    if status == "paid":
        inv["paid_date"] = date.today().isoformat()
    return c.put(f"/api/invoices/{rid}", json=inv)


def _set(c, rid, status):
    r = _put_status(c, rid, status)
    assert r.status_code == 200, r.text
    return r.json()


def _log(c):
    return [r for r in c.get("/api/numbering/log").json() if r["action"] == "reopen"]


def test_finalize_gives_final_for_invoices_and_sent_for_offers(boss_client, make):
    rid = make()
    inv = boss_client.get(f"/api/invoices/{rid}").json()
    assert inv["status"] == "final" and inv["number"]
    cust = boss_client.get("/api/customers").json()[0]
    off = boss_client.post(
        "/api/offers", json={"customer_id": cust["id"], "lines": [{"description": "x", "qty": 1, "price": 10}]}
    ).json()
    done = boss_client.post(f"/api/offers/{off['id']}/finalize").json()
    assert done["status"] == "sent"


def test_final_can_be_edited_and_keeps_number(boss_client, make):
    rid = make()
    inv = boss_client.get(f"/api/invoices/{rid}").json()
    inv["title"] = "Changed"
    r = boss_client.put(f"/api/invoices/{rid}", json=inv)
    assert r.status_code == 200 and r.json()["status"] == "final" and r.json()["number"] == inv["number"]


REOPEN_FIRST = "The invoice is cancelled. Reopen it first."


@pytest.mark.parametrize("target", ["sent", "paid", "cancelled"])
def test_final_to_issued_statuses_is_allowed(boss_client, make, target):
    rid = make()
    assert _set(boss_client, rid, target)["status"] == target


ISSUED_MSG = "The invoice is issued and cannot be changed; issue a credit note"
CANCEL_MSG = "The invoice is issued; issue a cancellation (credit note) instead"


@pytest.mark.parametrize(
    ("start", "target", "detail"),
    [
        ("sent", "paid", None),
        ("paid", "paid", None),
        ("cancelled", "cancelled", None),
        ("cancelled", "sent", REOPEN_FIRST),  # never issued: only reopen brings it back (alpha9-merge.md 3)
        ("cancelled", "paid", REOPEN_FIRST),
        ("paid", "sent", "The invoice is paid; reverse the payment instead"),
        ("sent", "cancelled", CANCEL_MSG),  # issued: only a credit note cancels (alpha9-merge.md 1)
        ("paid", "cancelled", CANCEL_MSG),
    ],
)
def test_issued_statuses_move_between_each_other(boss_client, make, start, target, detail):
    rid = make()
    _set(boss_client, rid, start)
    r = _put_status(boss_client, rid, target)
    if detail is None:
        assert r.status_code == 200 and r.json()["status"] == target, r.text
    else:
        assert r.status_code == 409 and r.json()["detail"] == detail


@pytest.mark.parametrize(
    ("start", "detail"),
    [
        ("sent", ISSUED_MSG),
        ("paid", ISSUED_MSG),
        ("cancelled", REOPEN_FIRST),
    ],
)
def test_put_to_final_from_issued_is_refused(boss_client, make, start, detail):
    rid = make()
    _set(boss_client, rid, start)
    r = _put_status(boss_client, rid, "final")
    assert r.status_code == 409
    assert r.json()["detail"] == detail


@pytest.mark.parametrize("start", ["final", "sent", "paid", "cancelled"])
def test_put_to_draft_of_numbered_invoice_is_refused(boss_client, make, start):
    rid = make()
    if start != "final":
        _set(boss_client, rid, start)
    r = _put_status(boss_client, rid, "draft")
    expected = (
        ISSUED_MSG
        if start in ("sent", "paid")
        else REOPEN_FIRST
        if start == "cancelled"
        else "A numbered invoice cannot go back to draft."
    )
    assert r.status_code == 409 and r.json()["detail"] == expected


def test_put_without_status_keeps_old_status(boss_client, make):
    rid = make()
    inv = boss_client.get(f"/api/invoices/{rid}").json()
    del inv["status"]
    r = boss_client.put(f"/api/invoices/{rid}", json=inv)
    assert r.status_code == 200 and r.json()["status"] == "final"


def test_unnumbered_invoice_is_forced_to_draft(boss_client, make):
    rid = make(finalize=False)
    # alpha9-merge.md 1: a draft takes no other status through PUT; it is finalized instead
    for target in ("paid", "final"):
        r = _put_status(boss_client, rid, target)
        assert r.status_code == 409
        assert r.json()["detail"] == "A draft cannot get another status; finalize the draft instead"
    assert boss_client.get(f"/api/invoices/{rid}").json()["status"] == "draft"


def test_final_invoice_cannot_be_deleted(boss_client, make):
    rid = make()
    resp = boss_client.delete(f"/api/invoices/{rid}")
    assert resp.status_code == 409


# ------------------------------------------------------------------ reopen
@pytest.mark.parametrize("start", ["sent", "cancelled"])
def test_reopen_from_sent_or_cancelled(boss_client, make, start):
    rid = make()
    before = _set(boss_client, rid, start)
    r = boss_client.post(REOPEN_PATH.format(rid), json={"reason": "  Never left my hands  "})
    assert r.status_code == 200, r.text
    after = r.json()
    assert after["status"] == "final"
    for k in ("number", "date", "due_date", "lines", "customer_id"):
        assert after[k] == before[k]
    rows = _log(boss_client)
    assert len(rows) == 1
    row = rows[0]
    assert row["doc_type"] == "invoices" and row["action"] == "reopen"
    assert row["before"] == {
        "number": before["number"],
        "status": start,
        **({"issued": True} if start == "sent" else {}),
    }
    assert row["after"] == {"status": "final"}
    assert row["warnings"] == [] and row["reason"] == "Never left my hands"
    assert boss_client.get(f"/api/invoices/{rid}").json()["status"] == "final"


def test_reopen_refusals(boss_client, make):
    rid = make()
    path = REOPEN_PATH.format(rid)
    body = {"reason": "typo"}
    r = boss_client.post(path, json=body)  # final
    assert r.status_code == 409 and r.json()["detail"] == "The invoice is not sent yet."
    _set(boss_client, rid, "paid")
    r = boss_client.post(path, json=body)
    assert (
        r.status_code == 409 and r.json()["detail"] == "The invoice has payments or credit notes; reverse them first."
    )
    draft = make(finalize=False)
    assert boss_client.post(REOPEN_PATH.format(draft), json=body).status_code == 409
    assert boss_client.post(REOPEN_PATH.format("abc123def456"), json=body).status_code == 404
    assert _log(boss_client) == []


def test_reopen_reason_bounds(boss_client, make):
    rid = make()
    _set(boss_client, rid, "sent")
    path = REOPEN_PATH.format(rid)
    for bad in ("", "   ", "x" * 501):
        assert boss_client.post(path, json={"reason": bad}).status_code == 422
    assert boss_client.post(path, json={}).status_code == 422
    assert boss_client.post(path, json={"reason": "x", "extra": 1}).status_code == 422
    assert _log(boss_client) == []
    assert boss_client.post(path, json={"reason": "x" * 500}).status_code == 200


def test_reopen_imported_invoice_is_refused(boss_client, make, app):
    rid = make()
    _set(boss_client, rid, "sent")
    store = app.state.services.store
    doc = store.get("invoices", rid)
    doc["original_pdf"] = "original.pdf"
    store.save("invoices", doc)
    r = boss_client.post(REOPEN_PATH.format(rid), json={"reason": "typo"})
    assert r.status_code == 409
    assert r.json()["detail"] == "An imported invoice is the original record and cannot be reopened."
    assert _log(boss_client) == []


@pytest.mark.parametrize("role", ["employee", "accountant"])
def test_reopen_is_boss_only(app, boss_client, make, role):
    rid = make()
    _set(boss_client, rid, "sent")
    boss_client.post(
        "/api/users", json={"username": "other", "name": "Other", "role": role, "password": PASSWORD}
    ).raise_for_status()
    other = _login(app, "other")
    r = other.post(REOPEN_PATH.format(rid), json={"reason": "typo"})
    assert r.status_code == 403
    assert boss_client.get(f"/api/invoices/{rid}").json()["status"] == "sent"
    assert _log(boss_client) == []


def test_reopen_refused_for_read_only_token(app, boss_client, make):
    rid = make()
    _set(boss_client, rid, "sent")
    made = boss_client.post("/api/tokens", json={"label": "ro", "read_only": True})
    assert made.status_code == 201, made.text
    with TestClient(app) as t:
        t.headers["Authorization"] = "Bearer " + made.json()["token"]
        r = t.post(REOPEN_PATH.format(rid), json={"reason": "typo"})
    assert r.status_code == 403
    assert _log(boss_client) == []


# ------------------------------------------------------------------ review round 1 (spec R1)
@pytest.mark.parametrize("target", ["accepted", "rejected"])
@pytest.mark.parametrize("numbered", [True, False])
def test_invoice_cannot_be_accepted_or_rejected(boss_client, make, target, numbered):
    rid = make(finalize=numbered)
    r = _put_status(boss_client, rid, target)
    if numbered:
        assert r.status_code == 422 and r.json()["detail"] == "Invoices cannot be accepted or rejected."
    else:  # a draft takes no other status at all (alpha9-merge.md 1)
        assert r.status_code == 409
        assert r.json()["detail"] == "A draft cannot get another status; finalize the draft instead"


def test_offer_never_takes_status_final(boss_client):
    c = boss_client
    cust = c.post("/api/customers", json={"name": "Alpha Demo"}).json()
    body = {"customer_id": cust["id"], "status": "final", "lines": [{"description": "Work", "qty": 1, "price": 10}]}
    r = c.post("/api/offers", json=body)
    assert r.status_code == 422 and r.json()["detail"] == "Offers have no status final."
    offer = c.post("/api/offers", json={**body, "status": "draft"}).json()
    r = c.put(f"/api/offers/{offer['id']}", json={**offer, "status": "final"})
    assert r.status_code == 422 and r.json()["detail"] == "Offers have no status final."
    assert c.put(f"/api/offers/{offer['id']}", json={**offer, "status": "sent"}).status_code == 200


def _legacy_status(app, rid, status):
    store = app.state.services.store
    doc = store.get("invoices", rid)
    doc["status"] = status
    store.save("invoices", doc)


def test_legacy_numbered_draft_may_stay_draft_or_go_to_final(app, boss_client, make):
    rid = make()
    _legacy_status(app, rid, "draft")
    assert _set(boss_client, rid, "draft")["status"] == "draft"
    assert _set(boss_client, rid, "final")["status"] == "final"
    _legacy_status(app, rid, "draft")
    assert _set(boss_client, rid, "sent")["status"] == "sent"


def test_legacy_numbered_draft_keeps_draft_on_a_put_without_status(app, boss_client, make):
    rid = make()
    _legacy_status(app, rid, "draft")
    inv = boss_client.get(f"/api/invoices/{rid}").json()
    inv.pop("status", None)
    r = boss_client.put(f"/api/invoices/{rid}", json=inv)
    assert r.status_code == 200 and r.json()["status"] == "draft"


@pytest.mark.parametrize("target", ["paid", "cancelled"])
def test_legacy_numbered_draft_may_go_to_paid_or_cancelled(app, boss_client, make, target):
    rid = make()
    _legacy_status(app, rid, "draft")
    assert _set(boss_client, rid, target)["status"] == target


@pytest.mark.parametrize("old", ["sent", "paid", "cancelled"])
def test_legacy_unnumbered_non_draft_keeps_its_status(app, boss_client, make, old):
    rid = make(finalize=False)
    store = app.state.services.store
    doc = store.get("invoices", rid)
    doc["status"] = old
    store.save("invoices", doc)
    # a legacy sent/paid/cancelled (no marker) invoice counts as issued and is frozen (alpha9-merge.md 1, 8.1)
    assert _set(boss_client, rid, old)["status"] == old  # unchanged status: no-op
    r = _put_status(boss_client, rid, "draft")
    assert r.status_code == 409 and r.json()["detail"] == ISSUED_MSG
    if old == "cancelled":  # and PUT to sent is refused like any issued invoice
        r = _put_status(boss_client, rid, "sent")
        assert r.status_code == 409


def test_date_change_outside_the_period_of_the_number_is_refused(boss_client, make):
    rid = make()
    inv = boss_client.get(f"/api/invoices/{rid}").json()
    year = int(inv["date"][:4])
    assert inv["number"] == f"RE-{year}-0001"
    r = boss_client.put(f"/api/invoices/{rid}", json={**inv, "date": f"{year + 1}-01-02"})
    assert r.status_code == 409
    assert r.json()["detail"] == (
        f"The number RE-{year}-0001 belongs to {year}; keep the date in that period or cancel the invoice."
    )
    assert boss_client.get(f"/api/invoices/{rid}").json()["date"] == inv["date"]
    ok = boss_client.put(f"/api/invoices/{rid}", json={**inv, "date": f"{year}-01-02"})
    assert ok.status_code == 200 and ok.json()["date"] == f"{year}-01-02"


def test_date_change_is_not_checked_for_a_number_outside_the_pattern(app, boss_client, make):
    rid = make()
    store = app.state.services.store
    doc = store.get("invoices", rid)
    doc["number"] = "LEGACY-7"
    store.save("invoices", doc)
    inv = boss_client.get(f"/api/invoices/{rid}").json()
    r = boss_client.put(f"/api/invoices/{rid}", json={**inv, "date": "2001-05-06"})
    assert r.status_code == 200 and r.json()["date"] == "2001-05-06"


def test_monthly_pattern_names_the_month(app, boss_client):
    c = boss_client
    store = app.state.services.store
    store.save_settings({**store.settings(), "invoice_pattern": "{year}{month}-{n:03d}", "invoice_reset": "monthly"})
    cust = c.post("/api/customers", json={"name": "Alpha Demo"}).json()
    rid = c.post(
        "/api/invoices",
        json={"customer_id": cust["id"], "date": "2026-03-10", "lines": [{"description": "W", "qty": 1, "price": 1}]},
    ).json()["id"]
    c.post(f"/api/invoices/{rid}/finalize").raise_for_status()
    inv = c.get(f"/api/invoices/{rid}").json()
    assert inv["number"] == "202603-001"
    r = c.put(f"/api/invoices/{rid}", json={**inv, "date": "2026-04-01"})
    assert r.status_code == 409 and "belongs to 2026-03;" in r.json()["detail"]
    assert c.put(f"/api/invoices/{rid}", json={**inv, "date": "2026-03-31"}).status_code == 200


def test_reopen_refused_for_imported_marker_without_original_pdf(app, boss_client, make):
    rid = make()
    _set(boss_client, rid, "sent")
    store = app.state.services.store
    doc = store.get("invoices", rid)
    doc["imported"] = True
    assert "original_pdf" not in doc
    store.save("invoices", doc)
    r = boss_client.post(REOPEN_PATH.format(rid), json={"reason": "typo"})
    assert r.status_code == 409
    assert r.json()["detail"] == "An imported invoice is the original record and cannot be reopened."
    assert _log(boss_client) == []


def test_reopen_refused_for_a_write_token_of_the_boss(app, boss_client, make):
    rid = make()
    _set(boss_client, rid, "sent")
    made = boss_client.post("/api/tokens", json={"label": "rw", "read_only": False})
    assert made.status_code == 201, made.text
    with TestClient(app) as t:
        t.headers["Authorization"] = "Bearer " + made.json()["token"]
        r = t.post(REOPEN_PATH.format(rid), json={"reason": "typo"})
    assert r.status_code == 403
    assert boss_client.get(f"/api/invoices/{rid}").json()["status"] == "sent"
    assert _log(boss_client) == []


def _numbered(app, c, pattern, reset, day):
    store = app.state.services.store
    store.save_settings({**store.settings(), "invoice_pattern": pattern, "invoice_reset": reset})
    cust = c.post("/api/customers", json={"name": "Alpha Demo"}).json()
    rid = c.post(
        "/api/invoices",
        json={"customer_id": cust["id"], "date": day, "lines": [{"description": "W", "qty": 1, "price": 1}]},
    ).json()["id"]
    c.post(f"/api/invoices/{rid}/finalize").raise_for_status()
    return rid, c.get(f"/api/invoices/{rid}").json()


def test_date_edit_is_allowed_when_the_stored_pattern_is_invalid(app, boss_client):
    rid, inv = _numbered(app, boss_client, "RE-{year}-{n:04d}", "yearly", "2026-03-10")
    store = app.state.services.store
    store.save_settings({**store.settings(), "invoice_pattern": "RE-{bogus}"})
    r = boss_client.put(f"/api/invoices/{rid}", json={**inv, "date": "2027-01-02"})
    assert r.status_code == 200 and r.json()["date"] == "2027-01-02"


def test_yearly_reset_refuses_a_year_change_without_a_date_part(app, boss_client):
    rid, inv = _numbered(app, boss_client, "RE-{n:04d}", "yearly", "2026-03-10")
    assert inv["number"] == "RE-0001"
    r = boss_client.put(f"/api/invoices/{rid}", json={**inv, "date": "2027-01-02"})
    assert r.status_code == 409
    assert (
        r.json()["detail"] == "The number RE-0001 belongs to 2026; keep the date in that period or cancel the invoice."
    )
    assert boss_client.put(f"/api/invoices/{rid}", json={**inv, "date": "2026-12-31"}).status_code == 200


def test_yearly_reset_with_month_pattern_refuses_the_same_month_of_another_year(app, boss_client):
    rid, inv = _numbered(app, boss_client, "{month}-{n}", "yearly", "2026-03-10")
    assert inv["number"] == "03-1"
    r = boss_client.put(f"/api/invoices/{rid}", json={**inv, "date": "2027-03-10"})
    assert r.status_code == 409 and "belongs to 2026;" in r.json()["detail"]
    r = boss_client.put(f"/api/invoices/{rid}", json={**inv, "date": "2026-04-10"})
    assert r.status_code == 409 and "belongs to month 03;" in r.json()["detail"]


def test_monthly_reset_with_year_pattern_refuses_another_month_of_the_year(app, boss_client):
    rid, inv = _numbered(app, boss_client, "RE-{year}-{n}", "monthly", "2026-03-10")
    assert inv["number"] == "RE-2026-1"
    r = boss_client.put(f"/api/invoices/{rid}", json={**inv, "date": "2026-04-01"})
    assert r.status_code == 409 and "belongs to 2026-03;" in r.json()["detail"]
    assert boss_client.put(f"/api/invoices/{rid}", json={**inv, "date": "2026-03-31"}).status_code == 200
