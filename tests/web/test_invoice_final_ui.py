"""Browser test: a finalized invoice is "not sent" until marked sent; the boss can send it back with a reason; a
cancelled invoice's amount is struck through. Real server, demo data."""

from datetime import date

import httpx
import pytest

pytest.importorskip("playwright.sync_api")

from tests.web.test_impressum_prefill import Server, chromium  # noqa: E402,F401  (shared harness)


@pytest.fixture
def srv(tmp_path):
    s = Server(tmp_path)
    yield s
    s.stop()


def _draft(srv, h):
    c = httpx.post(srv.base + "/api/customers", headers=h, json={"name": "Acme Demo GmbH"}).json()
    r = httpx.post(
        srv.base + "/api/invoices",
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


def _page(browser, srv):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.add_init_script(f"localStorage.setItem('permita38.token', '{srv.token}')")
    return ctx, ctx.new_page()


def test_final_invoice_flow(browser, srv):
    h = {"Authorization": "Bearer " + srv.token}
    iid = _draft(srv, h)
    ctx, pg = _page(browser, srv)
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(srv.base + f"/#/doc/invoices/{iid}")
    pg.click('button[data-a="docFinalize"]')
    pg.wait_for_selector('button[data-a="docMarkSent"]')
    assert pg.locator("h1 .pill").inner_text() == "not sent"
    assert "not sent yet. You can still change it" in pg.locator(".banner.info").inner_text()
    assert pg.locator('button[data-a="docReopen"]').count() == 0
    assert pg.locator('[data-change="docStatus"] option[value="final"]').count() == 0

    pg.fill("#d_title", "Demo job edited")
    pg.click('button[data-a="docSave"]')
    pg.wait_for_function("() => document.querySelector('#toast').textContent === 'Saved'")
    inv = httpx.get(srv.base + f"/api/invoices/{iid}", headers=h).json()
    assert inv["title"] == "Demo job edited" and inv["status"] == "final"

    pg.click('button[data-a="docMarkSent"]')
    pg.wait_for_selector('button[data-a="docReopen"]')
    assert pg.locator("h1 .pill").inner_text() == "sent"
    assert httpx.get(srv.base + f"/api/invoices/{iid}", headers=h).json()["status"] == "sent"

    reasons = iter(["", "Never left the office"])
    pg.on("dialog", lambda d: d.accept(next(reasons)))
    pg.click('button[data-a="docReopen"]')  # empty reason: nothing happens
    pg.wait_for_timeout(300)
    assert httpx.get(srv.base + f"/api/invoices/{iid}", headers=h).json()["status"] == "sent"
    pg.click('button[data-a="docReopen"]')
    pg.wait_for_selector('button[data-a="docMarkSent"]')
    assert pg.locator("h1 .pill").inner_text() == "not sent"
    assert httpx.get(srv.base + f"/api/invoices/{iid}", headers=h).json()["status"] == "final"
    assert errors == []
    ctx.close()


def test_cancelled_row_is_struck_through(browser, srv):
    h = {"Authorization": "Bearer " + srv.token}
    iid = _draft(srv, h)
    assert httpx.post(srv.base + f"/api/invoices/{iid}/finalize", headers=h, json={}).json()["status"] == "final"
    inv = httpx.get(srv.base + f"/api/invoices/{iid}", headers=h).json()
    inv["status"] = "cancelled"
    r = httpx.put(srv.base + f"/api/invoices/{iid}", headers=h, json=inv)
    assert r.status_code == 200, r.text
    ctx, pg = _page(browser, srv)
    pg.goto(srv.base + "/#/sales/invoices")
    cell = pg.locator("tr.cancelled-row td.num")
    cell.wait_for()
    assert "line-through" in cell.evaluate("e => getComputedStyle(e).textDecorationLine")
    ctx.close()
