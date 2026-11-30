"""Browser test: finalizing a back-dated invoice draft asks to move the date (rule: numbers and dates rise together).
Real server, demo data."""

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


def _invoice(srv, h, cid, day):
    r = httpx.post(
        srv.base + "/api/invoices",
        headers=h,
        json={
            "customer_id": cid,
            "date": day,
            "title": "Demo job",
            "lines": [{"description": "Work", "qty": 1, "unit": "h", "price": 100}],
        },
    )
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _setup(srv):
    h = {"Authorization": "Bearer " + srv.token}
    cid = httpx.post(srv.base + "/api/customers", headers=h, json={"name": "Acme Demo GmbH"}).json()["id"]
    first = _invoice(srv, h, cid, "2020-06-10")
    assert httpx.post(srv.base + f"/api/invoices/{first}/finalize", headers=h).status_code == 200
    first_number = httpx.get(srv.base + f"/api/invoices/{first}", headers=h).json()["number"]
    return h, first_number, _invoice(srv, h, cid, "2020-06-01")


def _open(browser, srv, iid):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.add_init_script(f"localStorage.setItem('permita38.token', '{srv.token}')")
    pg = ctx.new_page()
    pg.goto(srv.base + f"/#/doc/invoices/{iid}")
    pg.wait_for_selector('button[data-a="docFinalize"]')
    return ctx, pg


def test_backdated_finalize_confirm_yes(browser, srv):
    h, first_number, iid = _setup(srv)
    ctx, pg = _open(browser, srv, iid)
    messages: list[str] = []

    def on_dialog(d):
        messages.append(d.message)
        d.accept()

    pg.on("dialog", on_dialog)
    pg.click('button[data-a="docFinalize"]')
    pg.wait_for_selector('button[data-a="docMarkSent"]')
    today = date.today().isoformat()
    assert messages == [
        f"The invoice date is before the last issued invoice ({first_number}, 2020-06-10). "
        f"Set the date to {today} and finalize?"
    ]
    inv = httpx.get(srv.base + f"/api/invoices/{iid}", headers=h).json()
    assert inv["date"] == today and inv["status"] == "final" and inv["number"] != first_number
    ctx.close()


def test_backdated_finalize_confirm_no(browser, srv):
    h, _, iid = _setup(srv)
    ctx, pg = _open(browser, srv, iid)
    seen: list[str] = []

    def on_dialog(d):
        seen.append(d.message)
        d.dismiss()

    pg.on("dialog", on_dialog)
    pg.click('button[data-a="docFinalize"]')
    pg.wait_for_timeout(500)
    assert len(seen) == 1
    inv = httpx.get(srv.base + f"/api/invoices/{iid}", headers=h).json()
    assert inv["date"] == "2020-06-01" and inv["status"] == "draft" and not inv.get("number")
    ctx.close()
