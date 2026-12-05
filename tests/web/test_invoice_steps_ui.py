"""Browser test: step buttons (Back / Next / Cancel) replace the status select of invoices and order confirmations
(docs/specs/alpha9-fixes.md, W). Every row of both tables. Real server, invented demo data."""

from datetime import date

import httpx
import pytest

pytest.importorskip("playwright.sync_api")

from tests.web.test_impressum_prefill import Server  # noqa: E402  (shared harness)


@pytest.fixture
def srv(tmp_path):
    s = Server(tmp_path)
    yield s
    s.stop()


def _hdr(srv):
    return {"Authorization": "Bearer " + srv.token}


def _draft(srv, coll):
    h = _hdr(srv)
    c = httpx.post(srv.base + "/api/customers", headers=h, json={"name": "Acme Demo GmbH"}).json()
    r = httpx.post(
        srv.base + f"/api/{coll}",
        headers=h,
        json={
            "customer_id": c["id"],
            "date": date.today().isoformat(),
            "title": "Demo job",
            "lines": [{"description": "Work", "qty": 1, "unit": "h", "price": 100}],
        },
    )
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _get(srv, coll, rid):
    return httpx.get(srv.base + f"/api/{coll}/{rid}", headers=_hdr(srv)).json()


def _page(browser, srv):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.add_init_script(f"localStorage.setItem('permita38.token', '{srv.token}')")
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    return ctx, pg, errors


def _acts(pg):
    """The data-a values of the step buttons shown, in DOM order."""
    return pg.eval_on_selector_all(
        "button[data-a^=docMark], button[data-a=docCancel], button[data-a=docReopen], button[data-a=docUndoCancel]",
        "els => els.map(e => e.dataset.a)",
    )


def _pill(pg, text):
    pg.wait_for_function("t => document.querySelector('h1 .pill')?.textContent === t", arg=text)


def test_invoice_steps_every_row(browser, srv):
    iid = _draft(srv, "invoices")
    ctx, pg, errors = _page(browser, srv)
    msgs: list[str] = []
    pg.on("dialog", lambda d: (msgs.append(d.message), d.accept("Never left the office")))
    pg.goto(srv.base + f"/#/doc/invoices/{iid}")

    # draft: only Finalize; no step buttons, no select
    pg.wait_for_selector('button[data-a="docFinalize"]')
    assert _acts(pg) == [] and pg.locator('[data-change="docStatus"]').count() == 0

    # final: Next = Mark as sent, Cancel
    pg.click('button[data-a="docFinalize"]')
    pg.wait_for_selector('button[data-a="docMarkSent"]')
    assert _acts(pg) == ["docMarkSent", "docCancel"]
    assert pg.locator('[data-change="docStatus"]').count() == 0
    assert pg.locator("button[data-a=docMarkSent]").inner_text() == "Mark as sent"

    # final can be cancelled (never issued: no snapshot); Back = reopen only
    number = _get(srv, "invoices", iid)["number"]
    msgs.clear()
    pg.click('button[data-a="docCancel"]')
    _pill(pg, "cancelled")
    assert msgs == [f"Cancel invoice {number}? It keeps its number; the PDF is stamped STORNIERT."]
    inv = _get(srv, "invoices", iid)
    assert inv["status"] == "cancelled" and not inv.get("issued")
    assert _acts(pg) == ["docReopen"]
    assert pg.locator('button[data-a="docReopen"]').inner_text() == "← Back to not sent…"
    pg.click('button[data-a="docReopen"]')
    _pill(pg, "not sent")
    assert _get(srv, "invoices", iid)["status"] == "final"

    # Mark as sent issues the invoice: it is frozen, so no Back and no Cancel (credit note instead); Next = Mark as paid
    pg.click('button[data-a="docMarkSent"]')
    _pill(pg, "sent")
    inv = _get(srv, "invoices", iid)
    assert inv["status"] == "sent" and inv["issued"]
    assert _acts(pg) == ["docMarkPaid"]
    assert pg.locator('[data-change="docStatus"]').count() == 0

    # payments panel: the full open amount dated today marks the invoice paid
    pg.click('button[data-a="payRecord"]')
    pg.wait_for_selector("#f_amount")
    assert pg.input_value("#f_date") == date.today().isoformat()
    pg.click("#m-save")
    pg.wait_for_selector("#f_amount", state="detached")
    _pill(pg, "paid")
    inv = _get(srv, "invoices", iid)
    assert inv["status"] == "paid" and inv["paid_date"] == date.today().isoformat()
    assert inv["open_amount"] == "0.00"

    # paid and issued: no step button is left (corrections go through credit notes and payments)
    assert _acts(pg) == []
    assert errors == []
    ctx.close()


def test_invoice_cancel_dismissed_does_nothing(browser, srv):
    iid = _draft(srv, "invoices")
    assert httpx.post(srv.base + f"/api/invoices/{iid}/finalize", headers=_hdr(srv), json={}).status_code == 200
    ctx, pg, errors = _page(browser, srv)
    pg.on("dialog", lambda d: d.dismiss())
    pg.goto(srv.base + f"/#/doc/invoices/{iid}")
    pg.click('button[data-a="docCancel"]')
    pg.wait_for_timeout(300)
    assert _get(srv, "invoices", iid)["status"] == "final"
    assert errors == []
    ctx.close()


def test_order_confirmation_steps_every_row(browser, srv):
    oc = _draft(srv, "order_confirmations")
    ctx, pg, errors = _page(browser, srv)
    pg.on("dialog", lambda d: d.accept())
    pg.goto(srv.base + f"/#/doc/order_confirmations/{oc}")

    # draft: Finalize only
    pg.wait_for_selector('button[data-a="docFinalize"]')
    assert _acts(pg) == [] and pg.locator('[data-change="docStatus"]').count() == 0

    # final: Mark as sent, Cancel
    pg.click('button[data-a="docFinalize"]')
    pg.wait_for_selector('button[data-a="docMarkSent"]')
    assert _acts(pg) == ["docMarkSent", "docCancel"]
    assert pg.locator('[data-change="docStatus"]').count() == 0

    # sent: Cancel only (no Back, no Next, no paid)
    pg.click('button[data-a="docMarkSent"]')
    _pill(pg, "sent")
    assert _acts(pg) == ["docCancel"]
    assert _get(srv, "order_confirmations", oc)["status"] == "sent"

    # cancelled: Undo cancel only
    pg.click('button[data-a="docCancel"]')
    _pill(pg, "cancelled")
    assert _get(srv, "order_confirmations", oc)["status"] == "cancelled"
    assert _acts(pg) == ["docUndoCancel"]
    assert pg.locator('button[data-a="docUndoCancel"]').inner_text() == "← Undo cancel"

    pg.click('button[data-a="docUndoCancel"]')
    _pill(pg, "sent")
    assert _get(srv, "order_confirmations", oc)["status"] == "sent"
    assert errors == []
    ctx.close()


def test_offer_keeps_its_status_select(browser, srv):
    oid = _draft(srv, "offers")
    ctx, pg, errors = _page(browser, srv)
    pg.goto(srv.base + f"/#/doc/offers/{oid}")
    pg.click('button[data-a="docFinalize"]')
    pg.wait_for_selector('[data-change="docStatus"]')
    assert _acts(pg) == []
    assert errors == []
    ctx.close()


@pytest.mark.xfail(
    strict=True,
    reason="OPEN (production): the web 'Mark as paid' PUTs status paid without paid_date, but sales._status_action "
    "answers 422 'paid_date is required' (alpha9-merge.md 1/6: the server should record a payment dated today)",
)
def test_mark_as_paid_button_records_payment_dated_today(browser, srv):
    iid = _draft(srv, "invoices")
    assert httpx.post(srv.base + f"/api/invoices/{iid}/finalize", headers=_hdr(srv), json={}).status_code == 200
    ctx, pg, errors = _page(browser, srv)
    pg.goto(srv.base + f"/#/doc/invoices/{iid}")
    pg.click('button[data-a="docMarkSent"]')
    _pill(pg, "sent")
    pg.click('button[data-a="docMarkPaid"]')
    _pill(pg, "paid")
    inv = _get(srv, "invoices", iid)
    assert inv["paid_date"] == date.today().isoformat() and inv["open_amount"] == "0.00"
    ctx.close()
