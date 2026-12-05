"""Browser test: the "not sent although the VAT month has ended" banners (docs/specs/alpha9-fixes.md G)."""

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


def _final(srv, h, day):
    c = httpx.post(srv.base + "/api/customers", headers=h, json={"name": "Acme Demo GmbH"}).json()
    r = httpx.post(
        srv.base + "/api/invoices",
        headers=h,
        json={
            "customer_id": c["id"],
            "date": day,
            "title": "Demo job",
            "lines": [{"description": "Work", "qty": 1, "unit": "h", "price": 100}],
        },
    )
    assert r.status_code == 200, r.text
    iid = r.json()["id"]
    f = httpx.post(srv.base + f"/api/invoices/{iid}/finalize", headers=h)
    assert f.status_code == 200, f.text
    assert f.json()["status"] == "final"
    return iid


def _page(browser, srv):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.add_init_script(f"localStorage.setItem('permita38.token', '{srv.token}')")
    return ctx, ctx.new_page()


def _banner(pg):
    return pg.locator('[data-banner="final-past-period"]')


def test_banner_counts_final_invoices_of_earlier_periods(browser, srv):
    h = {"Authorization": "Bearer " + srv.token}
    ctx, pg = _page(browser, srv)
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(srv.base + "/")
    # "today" is the date the browser reports, not the machine date of the test process
    t = date.fromisoformat(
        pg.evaluate(
            "(() => { const d = new Date(); const p = n => String(n).padStart(2, '0');"
            " return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`; })()"
        )
    )
    # the first of this month is never "past"; the day before it always is (earlier month, maybe earlier year)
    prev = date.fromordinal(t.replace(day=1).toordinal() - 1)
    iid = _final(srv, h, prev.isoformat())
    _final(srv, h, t.isoformat())  # this month: no warning

    pg.goto(srv.base + f"/#/doc/invoices/{iid}")
    pg.wait_for_selector('button[data-a="docMarkSent"]')
    editor = pg.locator(".banner.warn, .banner.bad")
    assert "not sent although their VAT month has ended" in editor.first.inner_text()

    pg.goto(srv.base + "/#/sales/invoices")
    _banner(pg).wait_for()
    assert _banner(pg).inner_text().startswith("1 finalized invoice not sent although their VAT month has ended")
    expect_bad = prev.year < t.year
    assert ("bad" in _banner(pg).get_attribute("class")) == expect_bad

    pg.goto(srv.base + "/#/money")
    _banner(pg).wait_for()
    assert _banner(pg).inner_text().startswith("1 finalized invoice not sent")

    # a second one from an earlier year: counted, and the banner turns red
    _final(srv, h, date(t.year - 1, 6, 15).isoformat())
    pg.goto(srv.base + "/#/sales/invoices")
    pg.reload()
    _banner(pg).wait_for()
    assert "bad" in _banner(pg).get_attribute("class")
    text = _banner(pg).inner_text()
    assert text.startswith("2 finalized invoices not sent")
    assert "earlier year" in text and "year-end closing" in text
    assert errors == []
    ctx.close()


def test_no_banner_without_late_invoices(browser, srv):
    h = {"Authorization": "Bearer " + srv.token}
    ctx, pg = _page(browser, srv)
    pg.goto(srv.base + "/")
    today = pg.evaluate(
        "(() => { const d = new Date(); const p = n => String(n).padStart(2, '0');"
        " return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`; })()"
    )
    _final(srv, h, today)
    pg.goto(srv.base + "/#/sales/invoices")
    pg.wait_for_selector("text=Offers & Invoices")
    assert _banner(pg).count() == 0
    ctx.close()
