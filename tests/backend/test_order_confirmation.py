"""Order confirmations: PO route, offer -> order confirmation, finalize, transitions, delete (spec order-confirmation 3)."""

import pytest

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@pytest.fixture
def cust(boss_client):
    return boss_client.post("/api/customers", json={"name": "Alpha Demo", "rate": 80}).json()


@pytest.fixture
def sent_offer(boss_client, cust):
    """A numbered, sent offer with one line, a title and a plan."""

    def make(**extra):
        body = {
            "customer_id": cust["id"],
            "title": "Demo job",
            "reference": "REF-1",
            "lines": [{"description": "Work", "qty": 10, "unit": "h", "price": 100}],
            "plan": {"start": "2026-03-02", "end": "2026-03-27", "total_hours": 10, "rate": 100},
            **extra,
        }
        o = boss_client.post("/api/offers", json=body)
        assert o.status_code == 200, o.text
        f = boss_client.post(f"/api/offers/{o.json()['id']}/finalize")
        assert f.status_code == 200, f.text
        return f.json()

    return make


def po(c, oid, **kw):
    body = {"po_number": "PO-4711", "po_date": "2026-03-01", **kw}
    return c.post(f"/api/offers/{oid}/order", json=body)


def upload(c):
    r = c.post("/api/attachments", files={"file": ("po.pdf", PDF, "application/pdf")})
    assert r.status_code == 200, r.text
    return r.json()["name"]


@pytest.fixture
def make_oc(boss_client, sent_offer):
    def make(finalize=True, day="2026-03-05"):
        off = sent_offer()
        assert po(boss_client, off["id"]).status_code == 200
        r = boss_client.post(f"/api/offers/{off['id']}/to-order-confirmation")
        assert r.status_code == 200, r.text
        oc = r.json()
        if day:
            body = boss_client.get(f"/api/order_confirmations/{oc['id']}").json()
            body["date"] = day
            assert boss_client.put(f"/api/order_confirmations/{oc['id']}", json=body).status_code == 200
        if finalize:
            f = boss_client.post(f"/api/order_confirmations/{oc['id']}/finalize")
            assert f.status_code == 200, f.text
            return off, f.json()
        return off, boss_client.get(f"/api/order_confirmations/{oc['id']}").json()

    return make


def put_status(c, rid, status):
    oc = c.get(f"/api/order_confirmations/{rid}").json()
    oc["status"] = status
    return c.put(f"/api/order_confirmations/{rid}", json=oc)


# -- PO route ---------------------------------------------------------------------------------------------------


def test_po_is_stored_and_a_sent_offer_becomes_accepted(boss_client, sent_offer):
    off = sent_offer()
    assert off["status"] == "sent"
    att = upload(boss_client)
    r = po(boss_client, off["id"], po_attachment=att)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["po_number"], body["po_date"], body["po_attachment"], body["status"]) == (
        "PO-4711",
        "2026-03-01",
        att,
        "accepted",
    )
    assert boss_client.get(f"/api/offers/{off['id']}").json()["po_number"] == "PO-4711"


def test_po_needs_a_numbered_sent_or_accepted_offer(boss_client, cust):
    draft = boss_client.post("/api/offers", json={"customer_id": cust["id"], "lines": []}).json()
    r = po(boss_client, draft["id"])
    assert r.status_code == 409 and r.json()["detail"] == "Finalize and send the offer first."
    assert po(boss_client, "nope0000").status_code == 404


def test_po_attachment_must_exist_and_body_is_strict(boss_client, sent_offer):
    off = sent_offer()
    assert po(boss_client, off["id"], po_attachment="abcdef12.pdf").status_code == 422
    assert po(boss_client, off["id"], po_number="").status_code == 422
    assert po(boss_client, off["id"], po_date="31.03.2026").status_code == 422
    assert boss_client.post(f"/api/offers/{off['id']}/order", json={"po_number": "X"}).status_code == 422
    assert po(boss_client, off["id"], bogus=1).status_code == 422


def test_po_can_be_overwritten_until_a_numbered_confirmation_quotes_it(boss_client, sent_offer):
    off = sent_offer()
    assert po(boss_client, off["id"]).status_code == 200
    assert po(boss_client, off["id"], po_number="PO-2").json()["po_number"] == "PO-2"
    oc = boss_client.post(f"/api/offers/{off['id']}/to-order-confirmation").json()
    assert po(boss_client, off["id"], po_number="PO-3").status_code == 200  # a draft does not block
    fin = boss_client.post(f"/api/order_confirmations/{oc['id']}/finalize").json()
    r = po(boss_client, off["id"], po_number="PO-4")
    assert r.status_code == 409
    assert r.json()["detail"] == f"The order confirmation {fin['number']} quotes this PO; cancel it first."
    assert put_status(boss_client, oc["id"], "cancelled").status_code == 200
    assert po(boss_client, off["id"], po_number="PO-4").status_code == 200


def test_po_route_is_denied_without_offer_write(member_client):
    assert (
        member_client.post("/api/offers/x/order", json={"po_number": "A", "po_date": "2026-03-01"}).status_code == 403
    )


# -- to-order-confirmation --------------------------------------------------------------------------------------


def test_to_order_confirmation_copies_the_offer(boss_client, sent_offer, cust):
    off = sent_offer()
    r = boss_client.post(f"/api/offers/{off['id']}/to-order-confirmation")
    assert r.status_code == 409 and r.json()["detail"] == "Record the customer's order (PO) first."
    att = upload(boss_client)
    po(boss_client, off["id"], po_attachment=att)
    r = boss_client.post(f"/api/offers/{off['id']}/to-order-confirmation")
    assert r.status_code == 200, r.text
    oc = r.json()
    assert oc["status"] == "draft" and not oc.get("number") and oc["offer_id"] == off["id"]
    assert oc["customer_id"] == cust["id"]
    assert (oc["title"], oc["reference"]) == ("Demo job", "REF-1")
    assert (oc["po_number"], oc["po_date"], oc["po_attachment"]) == ("PO-4711", "2026-03-01", att)
    assert (oc["service_from"], oc["service_to"]) == ("2026-03-02", "2026-03-27")
    assert oc["lines"][0]["description"] == "Work" and oc["lines"][0]["amount"] == 1000
    assert boss_client.get("/api/order_confirmations").json()[0]["id"] == oc["id"]


def test_only_one_live_order_confirmation_per_offer(boss_client, sent_offer):
    off = sent_offer()
    po(boss_client, off["id"])
    oc = boss_client.post(f"/api/offers/{off['id']}/to-order-confirmation").json()
    r = boss_client.post(f"/api/offers/{off['id']}/to-order-confirmation")
    assert r.status_code == 409 and r.json()["detail"] == "The order confirmation draft already exists."
    fin = boss_client.post(f"/api/order_confirmations/{oc['id']}/finalize").json()
    r = boss_client.post(f"/api/offers/{off['id']}/to-order-confirmation")
    assert r.status_code == 409 and r.json()["detail"] == f"The order confirmation {fin['number']} already exists."
    assert put_status(boss_client, oc["id"], "cancelled").status_code == 200
    assert boss_client.post(f"/api/offers/{off['id']}/to-order-confirmation").status_code == 200


# -- finalize and numbering -------------------------------------------------------------------------------------


def test_finalize_allocates_ab_number_and_status_final(make_oc):
    _, oc = make_oc()
    assert oc["number"] == "AB-2026-0001" and oc["status"] == "final"


def test_order_confirmation_counter_is_its_own_even_with_numbering_shared(boss_client, make_oc, sent_offer):
    settings = boss_client.get("/api/settings").json()
    settings["numbering_shared"] = True
    boss_client.put("/api/settings", json=settings)
    off, oc = make_oc()
    assert oc["number"] == "AB-2026-0001"
    assert off["number"] and not off["number"].startswith("AB-")
    _, oc2 = make_oc()
    assert oc2["number"] == "AB-2026-0002"


def test_finalize_needs_customer_and_lines(boss_client):
    oc = boss_client.post("/api/order_confirmations", json={"lines": []}).json()
    assert boss_client.post(f"/api/order_confirmations/{oc['id']}/finalize").status_code == 400
    assert boss_client.post("/api/order_confirmations/nope0000/finalize").status_code == 404


def test_pdf_of_an_order_confirmation(boss_client, make_oc):
    _, oc = make_oc()
    r = boss_client.get(f"/api/order_confirmations/{oc['id']}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert "AB-2026-0001" in r.headers["content-disposition"]


# -- transitions ------------------------------------------------------------------------------------------------


def test_transitions_follow_the_invoice_rules_without_paid_and_reopen(boss_client, make_oc):
    _, oc = make_oc()
    rid = oc["id"]
    assert put_status(boss_client, rid, "sent").json()["status"] == "sent"
    assert put_status(boss_client, rid, "cancelled").json()["status"] == "cancelled"
    assert put_status(boss_client, rid, "sent").json()["status"] == "sent"
    for bad in ("paid", "accepted", "rejected"):
        assert put_status(boss_client, rid, bad).status_code == 422, bad
    r = put_status(boss_client, rid, "final")
    assert r.status_code == 409
    r = put_status(boss_client, rid, "draft")
    assert r.status_code == 409 and "draft" in r.json()["detail"]
    assert boss_client.get(f"/api/order_confirmations/{rid}").json()["status"] == "sent"


def test_final_can_be_edited_and_sent_directly(boss_client, make_oc):
    _, oc = make_oc()
    assert put_status(boss_client, oc["id"], "final").status_code == 200
    assert put_status(boss_client, oc["id"], "sent").status_code == 200
    got = boss_client.get(f"/api/order_confirmations/{oc['id']}").json()
    assert got["number"] == "AB-2026-0001"  # a PUT never changes the number


def test_unnumbered_draft_stays_draft_and_rejects_paid(boss_client, make_oc):
    _, oc = make_oc(finalize=False)
    assert put_status(boss_client, oc["id"], "sent").json()["status"] == "draft"
    assert put_status(boss_client, oc["id"], "paid").status_code == 422


def test_date_may_move_within_the_number_period_in_any_order(boss_client, make_oc):
    _, a = make_oc(day="2026-03-05")
    _, b = make_oc(day="2026-03-06")
    body = boss_client.get(f"/api/order_confirmations/{b['id']}").json()
    body["date"] = "2026-03-02"  # before the predecessor: rule N is for invoices only
    assert boss_client.put(f"/api/order_confirmations/{b['id']}", json=body).status_code == 200
    body["date"] = "2027-01-02"  # out of the number's year
    r = boss_client.put(f"/api/order_confirmations/{b['id']}", json=body)
    assert r.status_code == 409 and "order confirmation" in r.json()["detail"]
    assert a["number"] == "AB-2026-0001"


# -- delete -----------------------------------------------------------------------------------------------------


def test_draft_can_be_deleted_numbered_cannot(boss_client, make_oc):
    _, draft = make_oc(finalize=False)
    assert boss_client.delete(f"/api/order_confirmations/{draft['id']}").status_code == 204
    assert boss_client.get(f"/api/order_confirmations/{draft['id']}").status_code == 404
    _, fin = make_oc()
    r = boss_client.delete(f"/api/order_confirmations/{fin['id']}")
    assert r.status_code == 409 and "cancel it instead" in r.json()["detail"]
    assert put_status(boss_client, fin["id"], "cancelled").status_code == 200
    assert boss_client.delete(f"/api/order_confirmations/{fin['id']}").status_code == 409


def test_project_with_an_order_confirmation_cannot_be_deleted(boss_client, cust, make_oc):
    proj = boss_client.post("/api/projects", json={"name": "P", "customer_id": cust["id"]}).json()
    oc = boss_client.post(
        "/api/order_confirmations",
        json={
            "customer_id": cust["id"],
            "project_id": proj["id"],
            "lines": [{"description": "x", "qty": 1, "price": 1}],
        },
    )
    assert oc.status_code == 200, oc.text
    r = boss_client.delete(f"/api/projects/{proj['id']}")
    assert r.status_code == 409 and "1 order confirmation" in r.json()["detail"]


# -- no money ---------------------------------------------------------------------------------------------------


def test_order_confirmations_are_not_revenue(boss_client, cust, make_oc):
    before = boss_client.get("/api/finance").json()["totals"]
    make_oc()
    after = boss_client.get("/api/finance").json()["totals"]
    assert after == before


# -- PO copied to invoices --------------------------------------------------------------------------------------


def test_offer_to_invoice_copies_po_number_and_date_only(boss_client, sent_offer):
    off = sent_offer()
    po(boss_client, off["id"], po_attachment=upload(boss_client))
    inv = boss_client.post(f"/api/offers/{off['id']}/to-invoice")
    assert inv.status_code == 200, inv.text
    body = inv.json()
    assert (body["po_number"], body["po_date"]) == ("PO-4711", "2026-03-01")
    assert "po_attachment" not in body


def test_invoice_from_time_copies_the_po_of_the_project_offer(boss_client, sent_offer, cust):
    off = sent_offer()
    po(boss_client, off["id"])
    acc = boss_client.post(f"/api/offers/{off['id']}/accept")
    assert acc.status_code == 200, acc.text
    proj = acc.json()["project"]
    boss_client.post(
        "/api/entries", json={"project_id": proj["id"], "date": "2026-03-03", "minutes": 120, "user_id": None}
    )
    inv = boss_client.post("/api/invoices/from-time", json={"project_id": proj["id"]})
    assert inv.status_code == 200, inv.text
    assert (inv.json()["po_number"], inv.json()["po_date"]) == ("PO-4711", "2026-03-01")


def test_invoice_refuses_a_po_attachment(boss_client, cust):
    body = {"customer_id": cust["id"], "lines": [], "po_number": "P1", "po_attachment": upload(boss_client)}
    r = boss_client.post("/api/invoices", json=body)
    assert r.status_code == 422 and r.json()["detail"] == "Invoices carry the PO number only."
    ok = boss_client.post("/api/invoices", json={"customer_id": cust["id"], "lines": [], "po_number": "P1"})
    assert ok.status_code == 200 and ok.json()["po_number"] == "P1"
    put = {**ok.json(), "po_attachment": body["po_attachment"]}
    assert boss_client.put(f"/api/invoices/{ok.json()['id']}", json=put).status_code == 422


# -- accept -----------------------------------------------------------------------------------------------------


def test_accept_works_on_an_accepted_offer_but_not_twice(boss_client, sent_offer):
    off = sent_offer()
    po(boss_client, off["id"])  # the offer is accepted now
    first = boss_client.post(f"/api/offers/{off['id']}/accept")
    assert first.status_code == 200 and first.json()["contract"]
    again = boss_client.post(f"/api/offers/{off['id']}/accept")
    assert again.status_code == 409
    assert again.json()["detail"] == "The contract for this offer already exists."
    assert len(boss_client.get("/api/projects").json()) == 1


def test_order_confirmations_change_neither_vat_nor_open_receivables(boss_client, cust, make_oc):
    def invoice(status, **extra):
        body = {
            "customer_id": cust["id"],
            "date": "2026-03-10",
            "lines": [{"description": "Work", "qty": 1, "unit": "h", "price": 1000}],
        }
        inv = boss_client.post("/api/invoices", json=body)
        assert inv.status_code == 200, inv.text
        fin = boss_client.post(f"/api/invoices/{inv.json()['id']}/finalize")
        assert fin.status_code == 200, fin.text
        upd = boss_client.put(f"/api/invoices/{inv.json()['id']}", json={**fin.json(), "status": status, **extra})
        assert upd.status_code == 200, upd.text

    invoice("sent")  # open: 1190 gross
    invoice("paid", paid_date="2026-03-20")  # paid: 190 VAT out
    before = boss_client.get("/api/finance?year=2026").json()
    assert before["open_receivables"] == 1190.0 and before["totals"]["vat_out"] == 190.0
    make_oc()  # a numbered confirmation (lines worth 1000 net) dated in the same year
    make_oc(finalize=False)
    after = boss_client.get("/api/finance?year=2026").json()
    assert after["open_receivables"] == 1190.0 and after["totals"]["vat_out"] == 190.0
    assert after == before
