"""Invoice status "final" (finalized, not sent yet): finalize, PUT transitions and reopen (spec alpha9-fixes B1)."""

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


@pytest.mark.parametrize("target", ["sent", "paid", "cancelled"])
def test_final_to_issued_statuses_is_allowed(boss_client, make, target):
    rid = make()
    assert _set(boss_client, rid, target)["status"] == target


@pytest.mark.parametrize("start", ["sent", "paid", "cancelled"])
@pytest.mark.parametrize("target", ["sent", "paid", "cancelled"])
def test_issued_statuses_move_between_each_other(boss_client, make, start, target):
    rid = make()
    _set(boss_client, rid, start)
    assert _set(boss_client, rid, target)["status"] == target


@pytest.mark.parametrize("start", ["sent", "paid", "cancelled"])
def test_put_to_final_from_issued_is_refused(boss_client, make, start):
    rid = make()
    _set(boss_client, rid, start)
    r = _put_status(boss_client, rid, "final")
    assert r.status_code == 409
    assert r.json()["detail"] == 'Use "Back to not sent" (POST /api/invoices/{id}/reopen).'


@pytest.mark.parametrize("start", ["final", "sent", "paid", "cancelled"])
def test_put_to_draft_of_numbered_invoice_is_refused(boss_client, make, start):
    rid = make()
    if start != "final":
        _set(boss_client, rid, start)
    r = _put_status(boss_client, rid, "draft")
    assert r.status_code == 409 and r.json()["detail"] == "A numbered invoice cannot go back to draft."


def test_put_without_status_keeps_old_status(boss_client, make):
    rid = make()
    inv = boss_client.get(f"/api/invoices/{rid}").json()
    del inv["status"]
    r = boss_client.put(f"/api/invoices/{rid}", json=inv)
    assert r.status_code == 200 and r.json()["status"] == "final"


def test_unnumbered_invoice_is_forced_to_draft(boss_client, make):
    rid = make(finalize=False)
    assert _set(boss_client, rid, "paid")["status"] == "draft"
    assert _set(boss_client, rid, "final")["status"] == "draft"


def test_final_invoice_cannot_be_deleted(boss_client, make):
    rid = make()
    assert boss_client.delete(f"/api/invoices/{rid}").status_code == 409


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
    assert row["before"] == {"number": before["number"], "status": start}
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
    assert r.status_code == 409 and r.json()["detail"] == "Reverse the payment first: set the status to sent."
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
