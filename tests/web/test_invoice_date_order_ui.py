"""Browser test: finalizing a back-dated invoice draft asks to move the date (rule: numbers and dates rise together).
Real server, demo data."""

import json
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


def _skip_without_side(srv, h, iid):
    r = httpx.post(srv.base + f"/api/invoices/{iid}/finalize", headers=h)
    assert r.status_code == 409, r.text
    if "side" not in r.json():
        pytest.skip("backend does not send the structured numbering.date_order fields yet")


def test_backdated_finalize_confirm_yes(browser, srv):
    h, first_number, iid = _setup(srv)
    _skip_without_side(srv, h, iid)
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
    _skip_without_side(srv, h, iid)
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


# --- UI logic against a faked structured 409 (independent of the backend wording) ---------------------------------


def _fake_409(pg, body, times=1):
    """Answer the first `times` finalize POSTs with a 409; later ones go to the real backend. Returns the call log."""
    calls: list[str] = []

    def handler(route):
        if route.request.method == "POST" and len(calls) < times:
            calls.append("fake")
            route.fulfill(status=409, content_type="application/json", body=json.dumps(body))
        else:
            calls.append("real")
            route.continue_()

    pg.route("**/api/invoices/*/finalize", handler)
    return calls


def _body(**kw):
    b = {
        "detail": "Wording that must not matter.",
        "code": "numbering.date_order",
        "side": "before",
        "bound_number": "RE 2026 0001",
        "bound_date": "2020-06-10",
        "suggested_date": "2020-06-11",
    }
    b.update(kw)
    return b


def test_fake_before_yes_uses_suggested_date_and_spaced_number(browser, srv):
    h, _, iid = _setup(srv)
    ctx, pg = _open(browser, srv, iid)
    calls = _fake_409(pg, _body())
    messages: list[str] = []
    pg.on("dialog", lambda d: (messages.append(d.message), d.accept()))
    pg.click('button[data-a="docFinalize"]')
    pg.wait_for_selector('button[data-a="docMarkSent"]')
    assert messages == [
        "The invoice date is before the last issued invoice (RE 2026 0001, 2020-06-10). Set the date to 2020-06-11 and finalize?"
    ]
    assert calls == ["fake", "real"]
    inv = httpx.get(srv.base + f"/api/invoices/{iid}", headers=h).json()
    assert inv["date"] == "2020-06-11" and inv["status"] == "final"
    ctx.close()


def test_fake_before_no_changes_nothing(browser, srv):
    h, _, iid = _setup(srv)
    ctx, pg = _open(browser, srv, iid)
    calls = _fake_409(pg, _body())
    seen: list[str] = []
    pg.on("dialog", lambda d: (seen.append(d.message), d.dismiss()))
    pg.click('button[data-a="docFinalize"]')
    pg.wait_for_timeout(500)
    assert len(seen) == 1 and calls == ["fake"]
    inv = httpx.get(srv.base + f"/api/invoices/{iid}", headers=h).json()
    assert inv["date"] == "2020-06-01" and inv["status"] == "draft"
    ctx.close()


@pytest.mark.parametrize(
    "body",
    [
        _body(side="after", detail="Invoice is after the next issued invoice RE 2026 0009."),
        {"detail": "Date is before RE 2026 0001 (2020-06-10); too early.", "code": "numbering.date_order"},
    ],
)
def test_fake_after_or_missing_fields_shows_toast_without_confirm(browser, srv, body):
    h, _, iid = _setup(srv)
    ctx, pg = _open(browser, srv, iid)
    calls = _fake_409(pg, body)
    dialogs: list[str] = []
    pg.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    pg.click('button[data-a="docFinalize"]')
    pg.wait_for_selector("text=" + body["detail"][:20])
    assert dialogs == [] and calls == ["fake"]
    inv = httpx.get(srv.base + f"/api/invoices/{iid}", headers=h).json()
    assert inv["status"] == "draft"
    ctx.close()
