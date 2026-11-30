"""Browser test: offer -> PO (file + prefill) -> order confirmation -> contract -> invoice -> paid -> fulfilled
(docs/specs/order-confirmation.md, 5 and 6). Real server, invented demo data.

Oracle: 40 h x 100.00 = 4,000.00 net; the one invoice made from the offer has the same net, so open = 0.00."""

from datetime import date, timedelta

import httpx
import pytest

pytest.importorskip("playwright.sync_api")

from permita38.core.pdf import Pdf  # noqa: E402
from tests.web.test_impressum_prefill import Server, chromium  # noqa: E402,F401  (shared harness)


@pytest.fixture
def srv(tmp_path):
    s = Server(tmp_path)
    yield s
    s.stop()


def _po_pdf(path):
    pdf = Pdf()
    pdf.text(60, 80, "Bestellung", size=14)
    pdf.text(60, 110, "Bestellnummer: PO-4711", size=11)
    pdf.text(60, 130, "Bestelldatum: 03.11.2026", size=11)
    path.write_bytes(pdf.output())


def _wait_toast(pg, text):
    pg.wait_for_function("t => document.querySelector('#toast').textContent.includes(t)", arg=text)


def test_order_confirmation_full_path(browser, srv, tmp_path):
    h = {"Authorization": "Bearer " + srv.token}
    c = httpx.post(srv.base + "/api/customers", headers=h, json={"name": "Acme Demo GmbH"}).json()
    proj = httpx.post(
        srv.base + "/api/projects", headers=h, json={"name": "Demo project", "customer_id": c["id"]}
    ).json()
    start = date.today() - timedelta(days=1)
    r = httpx.post(
        srv.base + "/api/offers",
        headers=h,
        json={
            "customer_id": c["id"],
            "project_id": proj["id"],
            "date": date.today().isoformat(),
            "title": "Demo build",
            "lines": [{"description": "Work", "qty": 40, "unit": "h", "price": 100}],
            "plan": {"start": start.isoformat(), "end": (start + timedelta(days=60)).isoformat(), "total_hours": 40},
        },
    )
    assert r.status_code == 200, r.text
    oid = r.json()["id"]
    po_file = tmp_path / "po.pdf"
    _po_pdf(po_file)

    ctx = browser.new_context(viewport={"width": 1280, "height": 1000})
    ctx.add_init_script(f"localStorage.setItem('permita38.token', '{srv.token}')")
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("dialog", lambda d: d.accept())

    # offer: finalize and send; no PO yet
    pg.goto(srv.base + f"/#/doc/offers/{oid}")
    pg.click('button[data-a="docFinalize"]')
    pg.wait_for_selector("[data-progress]")
    pg.select_option('[data-change="docStatus"]', "sent")
    _wait_toast(pg, "Status: sent")
    assert pg.locator('button[data-a="docToOc"]').count() == 0
    assert pg.locator('[data-step="oc"][data-done]').count() == 0
    assert "Create contract" in pg.locator('button[data-a="docAccept"]').inner_text()

    # record the PO: the file prefills the empty fields, typed values stay
    pg.click('button[data-a="docRecordPo"]')
    pg.wait_for_selector("#po_file")
    pg.set_input_files("#po_file", str(po_file))
    pg.wait_for_selector('[data-detected="po_number"]')
    assert pg.input_value("#f_po_number") == "PO-4711"
    assert pg.input_value("#f_po_date") == "2026-11-03"
    assert "detected" in pg.locator('[data-detected="po_date"]').inner_text()
    pg.click("#m-save")
    pg.wait_for_selector("[data-po-line]")
    assert "PO-4711" in pg.locator("[data-po-line]").inner_text()
    assert pg.locator("[data-po-line] a").count() == 1
    assert pg.locator('[data-step="po"][data-done]').count() == 1
    offer = httpx.get(srv.base + f"/api/offers/{oid}", headers=h).json()
    assert offer["status"] == "accepted" and offer["po_number"] == "PO-4711" and offer["po_attachment"]

    # order confirmation: draft, finalize, mark as sent
    pg.click('button[data-a="docToOc"]')
    pg.wait_for_selector('button[data-a="docFinalize"]')
    assert "/doc/order_confirmations/" in pg.url
    assert pg.locator('[data-change="docStatus"]').count() == 0
    pg.click('button[data-a="docFinalize"]')
    pg.wait_for_selector('button[data-a="docMarkSent"]')
    assert pg.locator("h1 .pill").inner_text() == "not sent"
    assert pg.locator("h1").inner_text().startswith("Order confirmation AB-")
    assert pg.locator('[data-change="docStatus"]').count() == 0
    assert pg.locator('button[data-a="docMarkPaid"]').count() == 0
    pg.click('button[data-a="docMarkSent"]')
    pg.wait_for_function("() => document.querySelector('h1 .pill')?.textContent === 'sent'")
    pg.goto(srv.base + "/#/sales/order_confirmations")
    pg.wait_for_selector("tr.click")
    assert "PO-4711" in pg.locator("table").inner_text()

    # progress strip, then the contract
    pg.goto(srv.base + f"/#/doc/offers/{oid}")
    pg.wait_for_selector("[data-progress]")
    assert pg.locator('[data-step="oc"][data-done]').count() == 1
    assert pg.locator('[data-step="contract"][data-done]').count() == 0
    assert pg.locator('button[data-a="docToOc"]').count() == 0
    pg.click('button[data-a="docAccept"]')
    pg.wait_for_selector("h1 .dot")
    pg.goto(srv.base + f"/#/doc/offers/{oid}")
    pg.wait_for_selector("[data-progress]")
    assert pg.locator('[data-step="contract"][data-done]').count() == 1
    assert pg.locator('button[data-a="docAccept"]').count() == 0

    # invoice from the offer carries the PO number; send and pay it
    pg.click('button[data-a="docToInvoice"]')
    pg.wait_for_selector('button[data-a="docFinalize"]')
    pg.click('button[data-a="docFinalize"]')
    pg.wait_for_selector('button[data-a="docMarkSent"]')
    pg.click('button[data-a="docMarkSent"]')
    pg.wait_for_selector('button[data-a="docReopen"]')
    pg.click('button[data-a="docMarkPaid"]')
    pg.wait_for_selector("#f_paid_date")
    pg.click("#m-save")
    _wait_toast(pg, "Marked as paid")

    # the contract is ready to close on the project page and in Planning
    contract = httpx.get(srv.base + "/api/contracts", headers=h).json()[0]
    assert contract["offer_id"] == oid and contract["project_id"] == proj["id"]
    contract["rate"] = 100  # the oracle: 40 h x 100.00 = 4,000.00 = the invoice net
    assert httpx.put(srv.base + f"/api/contracts/{contract['id']}", headers=h, json=contract).status_code == 200
    closing = httpx.get(srv.base + "/api/contracts/closing", headers=h).json()[contract["id"]]
    assert (closing["value"], closing["invoiced"], closing["ready"]) == ("4000.00", "4000.00", True)
    pg.goto(srv.base + f"/#/project/{contract['project_id']}")
    pg.wait_for_selector("[data-ready]")
    pg.click('button[data-a="contractFulfil"]')
    pg.wait_for_function(
        "() => document.querySelector('.pill.good')?.closest('tr') && [...document.querySelectorAll('.pill.good')].some(p => p.textContent === 'Fulfilled')"
    )
    assert httpx.get(srv.base + f"/api/contracts/{contract['id']}", headers=h).json()["status"] == "done"
    assert pg.locator("[data-ready]").count() == 0

    # progress strip: everything done; the contract dialog shows the PO number read-only
    pg.goto(srv.base + f"/#/doc/offers/{oid}")
    pg.wait_for_selector("[data-progress]")
    assert pg.locator("[data-progress] [data-done]").count() == 7
    pg.goto(srv.base + "/#/plan/contracts")
    pg.click("tr.click")
    pg.wait_for_selector("[data-po-note]")
    assert "PO-4711" in pg.locator("[data-po-note]").inner_text()

    # numbering page knows the new type
    pg.goto(srv.base + "/#/numbering")
    pg.wait_for_selector('[data-numcard="order_confirmation"]')
    assert errors == []
    ctx.close()


def _sent_offer(srv, pg, h):
    """A customer, an offer, finalized and sent in the UI; returns (offer id, customer id)."""
    c = httpx.post(srv.base + "/api/customers", headers=h, json={"name": "Acme Demo GmbH"}).json()
    r = httpx.post(
        srv.base + "/api/offers",
        headers=h,
        json={
            "customer_id": c["id"],
            "date": date.today().isoformat(),
            "title": "Demo build",
            "lines": [{"description": "Work", "qty": 40, "unit": "h", "price": 100}],
        },
    )
    assert r.status_code == 200, r.text
    oid = r.json()["id"]
    pg.goto(srv.base + f"/#/doc/offers/{oid}")
    pg.click('button[data-a="docFinalize"]')
    pg.wait_for_selector("[data-progress]")
    pg.select_option('[data-change="docStatus"]', "sent")
    _wait_toast(pg, "Status: sent")
    return oid, c["id"]


def _page(browser, srv):
    ctx = browser.new_context(viewport={"width": 1280, "height": 1000})
    ctx.add_init_script(f"localStorage.setItem('permita38.token', '{srv.token}')")
    pg = ctx.new_page()
    pg.on("dialog", lambda d: d.accept())
    return ctx, pg


def test_po_prefill_keeps_typed_values_and_warns(browser, srv, tmp_path):
    h = {"Authorization": "Bearer " + srv.token}
    po_file = tmp_path / "po.pdf"
    _po_pdf(po_file)
    ctx, pg = _page(browser, srv)
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    oid, _ = _sent_offer(srv, pg, h)
    # the server read is mocked: both values detected, total and customer do not match
    read = {
        "po_number": "PO-9999",
        "po_date": "2026-11-03",
        "total_matches": False,
        "customer_matches": False,
        "notes": ["The order total is 1.00."],
    }
    pg.route("**/api/offers/*/order/read", lambda route: route.fulfill(json=read))
    pg.click('button[data-a="docRecordPo"]')
    pg.wait_for_selector("#po_file")
    assert pg.get_attribute("#po_file", "accept") == "application/pdf,image/png,image/jpeg"
    pg.fill("#f_po_number", "MINE-1")  # typed by the user: the read must not replace it
    pg.set_input_files("#po_file", str(po_file))
    pg.wait_for_selector('[data-detected="po_date"]')
    assert pg.input_value("#f_po_number") == "MINE-1"
    assert pg.locator('[data-detected="po_number"]').count() == 0
    assert pg.input_value("#f_po_date") == "2026-11-03"
    warns = pg.locator("#po_notes [data-warn]").all_inner_texts()
    assert len(warns) == 2
    assert any("total" in w.lower() for w in warns) and any("customer" in w.lower() for w in warns)
    pg.click("#m-save")
    pg.wait_for_selector("[data-po-line]")
    assert httpx.get(srv.base + f"/api/offers/{oid}", headers=h).json()["po_number"] == "MINE-1"
    assert errors == []
    ctx.close()


def test_po_file_hidden_without_attachments_rights_and_no_second_accept(browser, srv):
    h = {"Authorization": "Bearer " + srv.token}
    ctx, pg = _page(browser, srv)
    oid, cid = _sent_offer(srv, pg, h)
    r = httpx.post(
        srv.base + f"/api/offers/{oid}/order",
        headers=h,
        json={"po_number": "PO-1", "po_date": date.today().isoformat()},
    )
    assert r.status_code == 200, r.text
    # a project with this offer_id exists, but no contract: Create contract & project is not offered
    p = httpx.post(
        srv.base + "/api/projects", headers=h, json={"name": "Demo project", "customer_id": cid, "offer_id": oid}
    )
    assert p.status_code == 200, p.text

    def no_attachments(route):
        resp = route.fetch()
        data = resp.json()
        data["me"]["permissions"]["attachments"] = {"read": "none", "write": "none"}
        route.fulfill(response=resp, json=data)

    pg.route("**/api/bootstrap", no_attachments)
    pg.reload()
    pg.goto(srv.base + f"/#/doc/offers/{oid}")
    pg.wait_for_selector("[data-po-line]")
    assert "PO-1" in pg.locator("[data-po-line]").inner_text()
    assert pg.locator("[data-po-line] a").count() == 0
    assert pg.locator('button[data-a="docAccept"]').count() == 0
    pg.click('button[data-a="docRecordPo"]')
    pg.wait_for_selector("#f_po_number")
    assert pg.locator("#po_file").count() == 0
    ctx.close()


def test_rejected_offer_shows_no_accept_button(browser, srv):
    h = {"Authorization": "Bearer " + srv.token}
    c = httpx.post(srv.base + "/api/customers", headers=h, json={"name": "Acme Demo GmbH"}).json()
    r = httpx.post(
        srv.base + "/api/offers",
        headers=h,
        json={
            "customer_id": c["id"],
            "date": date.today().isoformat(),
            "title": "Demo build",
            "lines": [{"description": "Work", "qty": 40, "unit": "h", "price": 100}],
        },
    )
    assert r.status_code == 200, r.text
    oid = r.json()["id"]
    assert httpx.post(srv.base + f"/api/offers/{oid}/finalize", headers=h).status_code == 200
    offer = httpx.get(srv.base + f"/api/offers/{oid}", headers=h).json()
    assert offer["number"]
    offer["status"] = "rejected"
    assert httpx.put(srv.base + f"/api/offers/{oid}", headers=h, json=offer).status_code == 200
    ctx, pg = _page(browser, srv)
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(srv.base + f"/#/doc/offers/{oid}")
    pg.wait_for_selector('button[data-a="docSave"]')
    assert pg.locator('[data-a="docAccept"]').count() == 0
    assert errors == []
    ctx.close()
