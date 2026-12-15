"""Order confirmations: PO route, offer -> order confirmation, finalize, transitions, delete (spec order-confirmation 3)."""

from datetime import date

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
    blocked = po(boss_client, off["id"], po_number="PO-3")  # a draft blocks too (R1.4)
    assert blocked.status_code == 409
    assert blocked.json()["detail"] == "The order confirmation draft quotes this PO; cancel or delete it first."
    fin = boss_client.post(f"/api/order_confirmations/{oc['id']}/finalize").json()
    r = po(boss_client, off["id"], po_number="PO-4")
    assert r.status_code == 409
    assert r.json()["detail"] == f"The order confirmation {fin['number']} quotes this PO; cancel or delete it first."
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
    assert oc["lines"][0]["description"] == "Work" and oc["lines"][0]["amount"] == "1000.00"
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
    r = boss_client.delete(f"/api/order_confirmations/{draft['id']}")
    assert r.status_code == 204
    assert boss_client.get(f"/api/order_confirmations/{draft['id']}").status_code == 404
    _, fin = make_oc()
    r = boss_client.delete(f"/api/order_confirmations/{fin['id']}")
    assert r.status_code == 409 and "cancel it instead" in r.json()["detail"]
    assert put_status(boss_client, fin["id"], "cancelled").status_code == 200
    r = boss_client.delete(f"/api/order_confirmations/{fin['id']}")
    assert r.status_code == 409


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
    assert again.json()["detail"] == "The contract or project for this offer already exists."
    assert len(boss_client.get("/api/projects").json()) == 1


def mark_sent(client, iid):
    """Mark a finalized invoice as sent (alpha.9's step button: a PUT of the status)."""
    inv = client.get(f"/api/invoices/{iid}").json()
    body = {k: v for k, v in inv.items() if k not in ("id", "created", "updated")}
    r = client.put(f"/api/invoices/{iid}", json={**body, "status": "sent"})
    assert r.status_code == 200, r.text


def mark_paid(client, iid, **extra):
    """Mark an issued invoice as paid the 0.5 way: the server books a payment of the open amount (the legacy
    ``paid`` request, alpha9-merge.md 6)."""
    inv = client.get(f"/api/invoices/{iid}").json()
    body = {k: v for k, v in inv.items() if k not in ("id", "created", "updated")}
    r = client.put(
        f"/api/invoices/{iid}", json={**body, "status": "paid", "paid_date": date.today().isoformat(), **extra}
    )
    assert r.status_code == 200, r.text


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
        mark_sent(boss_client, inv.json()["id"])
        if status == "paid":
            mark_paid(boss_client, inv.json()["id"], **extra)

    invoice("sent")  # open: 1190 gross
    invoice("paid", paid_date="2026-03-20")  # paid: 190 VAT out
    before = boss_client.get("/api/finance?year=2026").json()
    assert before["open_receivables"] == "1190.00" and before["totals"]["vat_out"] == "190.00"
    make_oc()  # a numbered confirmation (lines worth 1000 net) dated in the same year
    make_oc(finalize=False)
    after = boss_client.get("/api/finance?year=2026").json()
    assert after["open_receivables"] == "1190.00" and after["totals"]["vat_out"] == "190.00"
    assert after == before


# -- R1 fixes (round A1) ------------------------------------------------------------------------------------------


def test_main_path_leaves_the_invoice_on_the_contracts_project(boss_client, sent_offer):
    off = sent_offer()
    assert off.get("project_id") is None
    acc = boss_client.post(f"/api/offers/{off['id']}/accept")
    assert acc.status_code == 200, acc.text
    pid = acc.json()["project"]["id"]
    assert acc.json()["contract"]["project_id"] == pid
    assert boss_client.get(f"/api/offers/{off['id']}").json()["project_id"] == pid  # R1.1
    inv = boss_client.post(f"/api/offers/{off['id']}/to-invoice")
    assert inv.status_code == 200, inv.text
    assert inv.json()["project_id"] == pid
    iid = inv.json()["id"]
    fin = boss_client.post(f"/api/invoices/{iid}/finalize")
    assert fin.status_code == 200, fin.text
    mark_sent(boss_client, iid)
    mark_paid(boss_client, iid)
    got = boss_client.get(f"/api/invoices/{iid}").json()
    assert (got["status"], got["project_id"]) == ("paid", pid)


def test_second_accept_of_a_planless_offer_is_refused(boss_client, sent_offer):
    off = sent_offer(plan=None)
    first = boss_client.post(f"/api/offers/{off['id']}/accept")
    assert first.status_code == 200, first.text
    assert first.json()["contract"] is None
    again = boss_client.post(f"/api/offers/{off['id']}/accept")
    assert again.status_code == 409
    assert again.json()["detail"] == "The contract or project for this offer already exists."
    assert len([p for p in boss_client.get("/api/projects").json() if p["id"] != "internaladmin"]) == 1


def test_accept_needs_a_numbered_sent_or_accepted_offer(boss_client, cust, sent_offer):
    lines = [{"description": "W", "qty": 1, "unit": "h", "price": 1}]
    draft = boss_client.post("/api/offers", json={"customer_id": cust["id"], "lines": lines}).json()
    r = boss_client.post(f"/api/offers/{draft['id']}/accept")
    assert (r.status_code, r.json()["detail"]) == (409, "Finalize and send the offer first.")
    off = sent_offer()
    rej = boss_client.put(f"/api/offers/{off['id']}", json={**off, "status": "rejected"})
    assert rej.status_code == 200, rej.text
    r = boss_client.post(f"/api/offers/{off['id']}/accept")
    assert (r.status_code, r.json()["detail"]) == (409, "Finalize and send the offer first.")


def test_cancelled_confirmation_cannot_be_resent_while_another_is_live(boss_client, make_oc):
    off, oc = make_oc()
    assert put_status(boss_client, oc["id"], "cancelled").status_code == 200
    second = boss_client.post(f"/api/offers/{off['id']}/to-order-confirmation")
    assert second.status_code == 200, second.text
    r = put_status(boss_client, oc["id"], "sent")
    assert r.status_code == 409, r.text
    assert "already exists" in r.json()["detail"]
    # without the other one it works again
    r = boss_client.delete(f"/api/order_confirmations/{second.json()['id']}")
    assert r.status_code in (200, 204)
    assert put_status(boss_client, oc["id"], "sent").status_code == 200


def test_cancelled_confirmation_cannot_be_resent_when_the_po_changed(boss_client, make_oc):
    off, oc = make_oc()
    assert put_status(boss_client, oc["id"], "cancelled").status_code == 200
    assert po(boss_client, off["id"], po_number="PO-NEW").status_code == 200
    r = put_status(boss_client, oc["id"], "sent")
    assert r.status_code == 409 and "PO differs" in r.json()["detail"]


def test_generic_post_of_a_second_live_confirmation_is_refused(boss_client, make_oc):
    off, oc = make_oc(finalize=False)
    body = {k: oc[k] for k in ("customer_id", "lines", "date", "offer_id")}
    r = boss_client.post("/api/order_confirmations", json=body)
    assert r.status_code == 409 and r.json()["detail"] == "The order confirmation draft already exists."


def test_offer_id_of_a_confirmation_cannot_change(boss_client, make_oc, sent_offer):
    _, oc = make_oc(finalize=False)
    other = sent_offer()
    r = boss_client.put(f"/api/order_confirmations/{oc['id']}", json={**oc, "offer_id": other["id"]})
    assert r.status_code == 422, r.text
    r = boss_client.put(f"/api/order_confirmations/{oc['id']}", json={k: v for k, v in oc.items() if k != "offer_id"})
    assert r.status_code == 422, r.text


def test_offer_put_keeps_the_po_fields(boss_client, sent_offer):
    off = sent_offer()
    att = upload(boss_client)
    assert po(boss_client, off["id"], po_attachment=att).status_code == 200
    cur = boss_client.get(f"/api/offers/{off['id']}").json()
    body = {k: v for k, v in cur.items() if not k.startswith("po_")}
    body["title"] = "Renamed"
    assert boss_client.put(f"/api/offers/{off['id']}", json=body).status_code == 200
    got = boss_client.get(f"/api/offers/{off['id']}").json()
    assert got["title"] == "Renamed"
    assert (got["po_number"], got["po_date"], got["po_attachment"]) == ("PO-4711", "2026-03-01", att)
    forged = {**body, "po_number": "FORGED", "po_date": "2020-01-01"}
    assert boss_client.put(f"/api/offers/{off['id']}", json=forged).status_code == 200
    assert boss_client.get(f"/api/offers/{off['id']}").json()["po_number"] == "PO-4711"


def test_confirmation_po_attachment_must_exist(boss_client, make_oc):
    _, oc = make_oc(finalize=False)
    r = boss_client.put(f"/api/order_confirmations/{oc['id']}", json={**oc, "po_attachment": "nope.pdf"})
    assert r.status_code == 422, r.text
    ok = boss_client.put(f"/api/order_confirmations/{oc['id']}", json={**oc, "po_attachment": upload(boss_client)})
    assert ok.status_code == 200, ok.text


def test_time_invoice_po_only_when_unambiguous(boss_client, sent_offer):
    a = sent_offer()
    po(boss_client, a["id"], po_number="PO-A")
    proj = boss_client.post(f"/api/offers/{a['id']}/accept").json()["project"]
    boss_client.post("/api/entries", json={"project_id": proj["id"], "date": "2026-03-03", "minutes": 60})
    # a second accepted offer with another PO on the same project (through a second contract)
    b = sent_offer()
    po(boss_client, b["id"], po_number="PO-B")
    ct = {
        "title": "Second",
        "customer_id": proj["customer_id"],
        "project_id": proj["id"],
        "start": "2026-04-01",
        "end": "2026-04-30",
        "total_hours": 5,
        "offer_id": b["id"],
        "status": "confirmed",
    }
    assert boss_client.post("/api/contracts", json=ct).status_code == 200
    inv = boss_client.post("/api/invoices/from-time", json={"project_id": proj["id"]})
    assert inv.status_code == 200, inv.text
    assert "po_number" not in inv.json()


def test_order_po_number_uses_the_short_primitive(boss_client, sent_offer):
    off = sent_offer()
    assert po(boss_client, off["id"], po_number="P" * 201).status_code == 422
    assert po(boss_client, off["id"], po_number="P" * 200).status_code == 200


def test_offer_create_drops_client_po_fields(boss_client, cust):
    body = {"customer_id": cust["id"], "lines": [], "po_number": "FORGED", "po_date": "2020-01-01"}
    r = boss_client.post("/api/offers", json=body)
    assert r.status_code in (200, 201), r.text
    got = boss_client.get(f"/api/offers/{r.json()['id']}").json()
    assert got.get("po_number") is None and got.get("po_date") is None


# -- R2 fixes ---------------------------------------------------------------------------------------------------


def test_main_path_reaches_ready_in_the_closing_route(boss_client, sent_offer):
    off = sent_offer()  # 10 h x 100 = 1000 net, plan 2026-03-02 .. 2026-03-27
    cid = boss_client.post(f"/api/offers/{off['id']}/accept").json()["contract"]["id"]
    iid = boss_client.post(f"/api/offers/{off['id']}/to-invoice").json()["id"]
    assert boss_client.post(f"/api/invoices/{iid}/finalize").status_code == 200
    mark_sent(boss_client, iid)
    mark_paid(boss_client, iid)
    got = boss_client.get("/api/contracts/closing").json()[cid]
    assert (got["value"], got["invoiced"], got["open"]) == ("1000.00", "1000.00", "0.00")
    assert got["all_paid"] is True and got["ready"] is True


def test_confirmation_made_before_accept_gets_the_project(boss_client, sent_offer):
    off = sent_offer()
    assert po(boss_client, off["id"]).status_code == 200
    oc = boss_client.post(f"/api/offers/{off['id']}/to-order-confirmation").json()
    assert oc.get("project_id") is None
    pid = boss_client.post(f"/api/offers/{off['id']}/accept").json()["project"]["id"]
    assert boss_client.get(f"/api/order_confirmations/{oc['id']}").json()["project_id"] == pid


def test_invoice_of_a_planless_second_offer_does_not_count_for_the_first_contract(boss_client, sent_offer, cust):
    a = sent_offer()
    acc = boss_client.post(f"/api/offers/{a['id']}/accept").json()
    cid, pid = acc["contract"]["id"], acc["project"]["id"]
    b = sent_offer(plan=None, project_id=pid)
    assert boss_client.post(f"/api/offers/{b['id']}/accept").status_code == 200  # planless: project only
    iid = boss_client.post(f"/api/offers/{b['id']}/to-invoice").json()["id"]
    assert boss_client.get(f"/api/invoices/{iid}").json()["project_id"] == pid
    assert boss_client.post(f"/api/invoices/{iid}/finalize").status_code == 200
    got = boss_client.get("/api/contracts/closing").json()[cid]
    assert got["invoiced"] == "0.00" and got["ready"] is False


def test_confirmation_put_cannot_change_the_po(boss_client, make_oc):
    _, oc = make_oc(finalize=False)
    att = upload(boss_client)
    forged = {**oc, "po_number": "FORGED", "po_date": "2020-01-01", "po_attachment": att}
    assert boss_client.put(f"/api/order_confirmations/{oc['id']}", json=forged).status_code == 200
    got = boss_client.get(f"/api/order_confirmations/{oc['id']}").json()
    assert (got["po_number"], got["po_date"], got.get("po_attachment")) == ("PO-4711", "2026-03-01", None)
    dropped = {k: v for k, v in oc.items() if not k.startswith("po_")}
    assert boss_client.put(f"/api/order_confirmations/{oc['id']}", json=dropped).status_code == 200
    assert boss_client.get(f"/api/order_confirmations/{oc['id']}").json()["po_number"] == "PO-4711"


def test_generic_post_takes_the_po_from_the_offer(boss_client, sent_offer):
    off = sent_offer()
    assert po(boss_client, off["id"]).status_code == 200
    body = {"customer_id": off["customer_id"], "lines": off["lines"], "offer_id": off["id"], "po_number": "FORGED"}
    r = boss_client.post("/api/order_confirmations", json=body)
    assert r.status_code == 200, r.text
    got = boss_client.get(f"/api/order_confirmations/{r.json()['id']}").json()
    assert (got["po_number"], got["po_date"]) == ("PO-4711", "2026-03-01")


def test_time_invoice_po_counts_offers_linked_through_project_id(boss_client, sent_offer):
    a = sent_offer()
    po(boss_client, a["id"], po_number="PO-A")
    proj = boss_client.post(f"/api/offers/{a['id']}/accept").json()["project"]
    boss_client.post("/api/entries", json={"project_id": proj["id"], "date": "2026-03-03", "minutes": 60})
    b = sent_offer(plan=None, project_id=proj["id"])  # linked only through offer.project_id
    po(boss_client, b["id"], po_number="PO-B")
    assert boss_client.post(f"/api/offers/{b['id']}/accept").status_code == 200
    inv = boss_client.post("/api/invoices/from-time", json={"project_id": proj["id"]})
    assert inv.status_code == 200, inv.text
    assert "po_number" not in inv.json()


def test_stored_duplicate_pattern_is_a_warning_on_every_check(app, boss_client):
    store = app.state.services.store
    store.save_settings({**store.settings(), "offer_pattern": "RE-{year}-{n:04d}"})  # same as the invoice pattern
    for _ in range(2):
        r = boss_client.post("/api/numbering/check", json={"type": "offer"})
        assert r.status_code == 200, r.text
        assert "pattern_clash" in [w["code"] for w in r.json()["warnings"]]
    other = boss_client.post("/api/numbering/check", json={"type": "offer", "pattern": "ANG-{year}-{n:04d}"})
    assert other.status_code == 200 and "pattern_clash" not in [w["code"] for w in other.json()["warnings"]]
    clash = boss_client.post("/api/numbering/check", json={"type": "offer", "pattern": "AB-{year}-{n:04d}"})
    assert clash.status_code == 400
