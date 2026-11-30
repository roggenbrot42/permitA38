"""Browser test: the Invoice button on the projects overview and the project page creates a draft from the unbilled time
of one project. Demo data only."""

import httpx
import pytest

pytest.importorskip("playwright.sync_api")

from tests.web.test_impressum_prefill import Server, chromium  # noqa: E402,F401  (shared harness)


@pytest.fixture
def srv(tmp_path):
    s = Server(tmp_path)
    yield s
    s.stop()


def _world(srv):
    h = {"Authorization": "Bearer " + srv.token}
    post = lambda path, body: httpx.post(srv.base + "/api/" + path, headers=h, json=body).json()  # noqa: E731
    acme = post("customers", {"name": "Acme Demo GmbH"})
    dated = {"start": "2026-01-01", "end": "2026-12-31"}
    proj = post("projects", {"name": "Acme Website", "customer_id": acme["id"], "rate": 100, **dated})
    internal = post("projects", {"name": "Own Learning", "kind": "internal"})
    t1 = post("tasks", {"project_id": proj["id"], "name": "Design"})
    t2 = post("tasks", {"project_id": proj["id"], "name": "Build"})
    for t, mins in ((t1, 120), (t2, 60)):
        r = httpx.post(
            srv.base + "/api/entries",
            headers=h,
            json={"date": "2026-03-02", "minutes": mins, "project_id": proj["id"], "task_id": t["id"], "billable": True},
        )
        assert r.status_code == 200, r.text
    return h, proj["id"], internal["id"]


def _page(browser, srv):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.add_init_script(f"localStorage.setItem('permita38.token', '{srv.token}')")
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    return ctx, pg, errors


def test_invoice_button_on_projects_overview(browser, srv):
    h, pid, iid = _world(srv)
    ctx, pg, errors = _page(browser, srv)
    pg.goto(srv.base + "/#/projects")
    btn = pg.locator(f'button[data-a="invoiceProject"][data-id="{pid}"]')
    btn.wait_for()
    assert pg.locator('button[data-a="invoiceProject"]').count() == 1  # the internal project never shows it
    assert pg.locator(f'button[data-a="invoiceProject"][data-id="{iid}"]').count() == 0
    btn.click()
    pg.wait_for_selector("#d_totals")
    assert "#/doc/invoices/" in pg.url
    invs = httpx.get(srv.base + "/api/invoices", headers=h).json()
    assert len(invs) == 1 and invs[0]["status"] == "draft" and invs[0]["project_id"] == pid
    assert len(invs[0]["lines"]) == 2  # one line per task and rate
    pg.goto(srv.base + "/#/projects")
    pg.wait_for_selector("text=Acme Website")
    assert pg.locator('button[data-a="invoiceProject"]').count() == 0  # the time is billed now
    assert errors == []
    ctx.close()


def test_invoice_button_on_project_page(browser, srv):
    h, pid, iid = _world(srv)
    ctx, pg, errors = _page(browser, srv)
    pg.goto(srv.base + f"/#/project/{iid}")
    pg.wait_for_selector('button[data-a="editProject"]')
    assert pg.locator('button[data-a="invoiceProject"]').count() == 0
    pg.goto(srv.base + f"/#/project/{pid}")
    pg.locator('button[data-a="invoiceProject"]').click()
    pg.wait_for_selector("#d_totals")
    assert "#/doc/invoices/" in pg.url
    pg.goto(srv.base + f"/#/project/{pid}")
    pg.wait_for_selector('button[data-a="editProject"]')
    assert pg.locator('button[data-a="invoiceProject"]').count() == 0
    assert errors == []
    ctx.close()
