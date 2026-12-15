"""Browser tests of Planning -> Plan & vacation: drag to create vacation (mouse), over-capacity weeks turn red,
apply and discard, and the keyboard path (focus a bar, arrow keys move it). Real UI, real API, seeded data."""

from datetime import date, timedelta

import pytest

pytest.importorskip("playwright.sync_api")

from tests.web.test_impressum_prefill import PASSWORD, Server, chromium  # noqa: E402,F401  (shared harness)


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def holiday_free_monday(d: date) -> date:
    """First Monday after d whose week and the following week have no public holiday (the planner drops assigned
    hours on holidays, so a holiday on the last working day would make the over-capacity assertion date dependent)."""
    from permita38.core.holidays import holidays

    days = holidays(d.year, "") | holidays(d.year + 1, "")
    m = monday(d) + timedelta(days=7)
    while any((m + timedelta(days=i)) in days for i in range(14)):
        m += timedelta(days=7)
    return m


@pytest.fixture
def srv(tmp_path):
    s = Server(tmp_path)
    yield s
    s.stop()


@pytest.fixture
def seeded(srv):
    """A boss with 40 h/week, a 40 h/week contract for the two weeks after next and a 40 h assignment in the first of them."""
    import httpx

    h = {"Authorization": "Bearer " + srv.token}
    me = httpx.get(srv.base + "/api/auth/me", headers=h).json()
    start = holiday_free_monday(date.today())
    cust = httpx.post(srv.base + "/api/customers", headers=h, json={"name": "Demo Customer A"}).json()
    proj = httpx.post(
        srv.base + "/api/projects", headers=h, json={"name": "Demo project P", "customer_id": cust["id"]}
    ).json()
    r = httpx.post(
        srv.base + "/api/contracts",
        headers=h,
        json={
            "project_id": proj["id"],
            "customer_id": cust["id"],
            "title": "Retainer",
            "start": start.isoformat(),
            "end": (start + timedelta(days=13)).isoformat(),
            "hours_per_week": 40,
            "rate": 90,
            "status": "confirmed",
        },
    )
    assert r.status_code < 300, r.text
    # the boss works the whole week after next on the project: a vacation there leaves the assignment over capacity
    r = httpx.post(
        srv.base + "/api/allocations",
        headers=h,
        json={
            "user_id": me["id"],
            "project_id": proj["id"],
            "start": start.isoformat(),
            "end": (start + timedelta(days=6)).isoformat(),
            "hours_per_week": 40,
        },
    )
    assert r.status_code < 300, r.text
    return dict(me=me, week2=start)


@pytest.fixture
def ui(browser, srv, seeded):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.add_init_script(f"localStorage.setItem('permita38.token', '{srv.token}')")
    pg = ctx.new_page()
    problems: list[str] = []
    pg.on("pageerror", lambda e: problems.append("pageerror: " + str(e)))

    def on_dialog(d):  # the Apply confirmation is expected; any other dialog is a problem
        if not d.message.startswith("Write "):
            problems.append("dialog: " + d.message)
        d.accept()

    pg.on("dialog", on_dialog)
    pg.on(
        "console", lambda m: m.type == "error" and "status of" not in m.text and problems.append("console: " + m.text)
    )
    pg.goto(srv.base + "/#/plan/vacation")
    pg.wait_for_selector("#plnWrap .pln-bar")
    yield pg
    assert problems == []
    ctx.close()


def cell_center(pg, day: str):
    box = pg.locator(f'[data-lane="time"] .pln-cell[data-day="{day}"]').first.bounding_box()
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def test_drag_on_time_off_row_creates_vacation_and_over_capacity_turns_red(srv, ui, seeded):
    w2 = seeded["week2"]
    x1, y1 = cell_center(ui, w2.isoformat())
    x2, _ = cell_center(ui, (w2 + timedelta(days=3)).isoformat())
    ui.mouse.move(x1, y1)
    ui.mouse.down()
    ui.mouse.move(x2, y1, steps=8)
    ui.mouse.up()
    ui.wait_for_selector(".pln-bar.draft.abs")
    assert "1 draft change" in ui.inner_text(".pln-draftbar")
    # Monday to Thursday off: the 40 h assignment lands on Friday alone, so the assigned cell is over-assigned (red)
    ui.wait_for_selector(".pln-week.util.over", timeout=8000)
    assert ui.locator(".pln-week.util.over").count() >= 1
    # the real data is untouched until Apply
    assert srv.app.state.services.store.list("absences") == []


def test_apply_writes_the_draft_and_discard_drops_it(srv, ui, seeded):
    w2 = seeded["week2"]
    x1, y1 = cell_center(ui, (w2 + timedelta(days=7)).isoformat())
    x2, _ = cell_center(ui, (w2 + timedelta(days=8)).isoformat())
    ui.mouse.move(x1, y1)
    ui.mouse.down()
    ui.mouse.move(x2, y1, steps=4)
    ui.mouse.up()
    ui.wait_for_selector(".pln-bar.draft.abs")
    ui.click("[data-a=plnDiscard]")
    ui.wait_for_selector(".pln-bar.draft", state="detached")
    assert srv.app.state.services.store.list("absences") == []
    ui.mouse.move(x1, y1)
    ui.mouse.down()
    ui.mouse.move(x2, y1, steps=4)
    ui.mouse.up()
    ui.wait_for_selector(".pln-bar.draft.abs")
    ui.click("[data-a=plnApply]")
    ui.wait_for_function("() => document.querySelectorAll('.pln-bar.draft').length === 0", timeout=8000)
    absences = srv.app.state.services.store.list("absences")
    assert len(absences) == 1 and absences[0]["kind"] == "vacation"


def test_keyboard_moves_a_contract_bar_and_the_draft_is_visible(srv, ui, seeded):
    bar = ui.locator('.pln-bar.contract[data-kind="com"]').first
    bar.focus()
    ui.keyboard.press("PageDown")  # one week later
    ui.wait_for_selector(".pln-bar.contract.draft")
    assert "1 draft change" in ui.inner_text(".pln-draftbar")
    ui.click("[data-a=plnDiscard]")
    ui.wait_for_selector(".pln-bar.draft", state="detached")


def drag_vacation(ui, first: str, last: str):
    x1, y1 = cell_center(ui, first)
    x2, _ = cell_center(ui, last)
    ui.mouse.move(x1, y1)
    ui.mouse.down()
    ui.mouse.move(x2, y1, steps=4)
    ui.mouse.up()
    ui.wait_for_selector(".pln-bar.draft.abs")


def abs_range(ui):
    return ui.locator(".pln-bar.abs").first.get_attribute("aria-label")


def test_keyboard_moves_and_resizes_a_time_off_draft(srv, ui, seeded):
    w2 = seeded["week2"]
    drag_vacation(ui, w2.isoformat(), (w2 + timedelta(days=1)).isoformat())
    before = abs_range(ui)
    bar = ui.locator(".pln-bar.abs.draft").first
    bar.focus()
    ui.keyboard.press("ArrowRight")
    ui.wait_for_function("(b) => document.querySelector('.pln-bar.abs').getAttribute('aria-label') !== b", arg=before)
    moved = abs_range(ui)
    assert moved != before
    assert ui.evaluate("() => document.activeElement.classList.contains('pln-bar')")  # focus survives the redraw
    ui.keyboard.press("Shift+ArrowRight")  # extend the end by a day (Alt+arrows are the browser's Back/Forward)
    ui.wait_for_function("(b) => document.querySelector('.pln-bar.abs').getAttribute('aria-label') !== b", arg=moved)
    assert "1 draft change" in ui.inner_text(".pln-draftbar")


def test_single_time_off_items_can_be_discarded(srv, ui, seeded):
    w2 = seeded["week2"]
    drag_vacation(ui, w2.isoformat(), (w2 + timedelta(days=1)).isoformat())
    drag_vacation(ui, (w2 + timedelta(days=7)).isoformat(), (w2 + timedelta(days=8)).isoformat())
    ui.wait_for_function("() => document.querySelectorAll('.pln-bar.abs.draft').length === 2")
    ui.locator(".pln-bar.abs.draft").first.focus()
    ui.keyboard.press("Delete")
    ui.wait_for_function("() => document.querySelectorAll('.pln-bar.abs.draft').length === 1")
    assert "1 draft change" in ui.inner_text(".pln-draftbar")


def test_keyboard_resizes_the_start_and_keeps_focus_for_repeated_presses(srv, ui, seeded):
    w2 = seeded["week2"]
    drag_vacation(ui, (w2 + timedelta(days=1)).isoformat(), (w2 + timedelta(days=2)).isoformat())
    ui.locator(".pln-bar.abs.draft").first.focus()
    for _ in range(3):  # three presses in a row: each one needs the focus to survive the previous redraw
        before = abs_range(ui)
        ui.keyboard.press("Control+ArrowLeft")
        ui.wait_for_function(
            "(b) => document.querySelector('.pln-bar.abs').getAttribute('aria-label') !== b", arg=before
        )
    start = (w2 + timedelta(days=1) - timedelta(days=3)).strftime("%d.%m.")
    assert start in abs_range(ui)


def test_each_draft_change_can_be_discarded_on_its_own(srv, ui, seeded):
    w2 = seeded["week2"]
    drag_vacation(ui, w2.isoformat(), (w2 + timedelta(days=1)).isoformat())
    drag_vacation(ui, (w2 + timedelta(days=7)).isoformat(), (w2 + timedelta(days=8)).isoformat())
    ui.wait_for_function("() => document.querySelectorAll('.pln-draftlist li').length === 2")
    ui.locator("[data-a=plnDiscardOne]").first.click()
    ui.wait_for_function("() => document.querySelectorAll('.pln-draftlist li').length === 1")
    assert ui.locator(".pln-bar.abs.draft").count() == 1
    assert "1 draft change" in ui.inner_text(".pln-draftbar")
    # Escape on a focused bar drops that item too
    ui.locator(".pln-bar.abs.draft").first.focus()
    ui.keyboard.press("Escape")
    ui.wait_for_selector(".pln-bar.draft", state="detached")
    assert srv.app.state.services.store.list("absences") == []


def test_a_marked_for_deletion_time_off_can_be_restored_from_the_list(srv, ui, seeded):
    import httpx

    w2 = seeded["week2"]
    h = {"Authorization": "Bearer " + srv.token}
    httpx.post(
        srv.base + "/api/absences",
        headers=h,
        json={
            "user_id": seeded["me"]["id"],
            "kind": "vacation",
            "start": (w2 + timedelta(days=14)).isoformat(),
            "end": (w2 + timedelta(days=15)).isoformat(),
        },
    ).raise_for_status()
    ui.reload()
    ui.wait_for_selector(".pln-bar.abs")
    ui.locator(".pln-bar.abs").first.focus()
    ui.keyboard.press("Delete")
    ui.wait_for_selector(".pln-bar.abs", state="detached")
    ui.wait_for_selector(".pln-draftlist li")
    ui.click("[data-a=plnDiscardOne]")
    ui.wait_for_selector(".pln-bar.abs")
    assert "No draft changes" in ui.inner_text(".pln-draftbar")
    assert len(srv.app.state.services.store.list("absences")) == 1


def test_clicking_a_bar_selects_and_focuses_it_and_the_keyboard_works_right_away(srv, ui, seeded):
    w2 = seeded["week2"]
    drag_vacation(ui, w2.isoformat(), (w2 + timedelta(days=1)).isoformat())
    before = abs_range(ui)
    box = ui.locator(".pln-bar.abs.draft").first.bounding_box()
    ui.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    assert ui.evaluate("() => document.activeElement.classList.contains('pln-bar')")
    assert (
        ui.locator(".pln-bar.sel").count() == 1
    )  # a visible selection, also in browsers without :focus-visible on click
    ui.keyboard.press("ArrowRight")
    ui.wait_for_function("(b) => document.querySelector('.pln-bar.abs').getAttribute('aria-label') !== b", arg=before)


def test_dragging_a_bar_moves_it_and_its_edge_resizes_it(srv, ui, seeded):
    w2 = seeded["week2"]
    drag_vacation(ui, w2.isoformat(), (w2 + timedelta(days=1)).isoformat())
    before = abs_range(ui)
    box = ui.locator(".pln-bar.abs.draft").first.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    ui.mouse.move(x, y)
    ui.mouse.down()
    ui.mouse.move(x + 3 * 12, y, steps=6)  # three days to the right (12 px per day)
    ui.mouse.up()
    ui.wait_for_function("(b) => document.querySelector('.pln-bar.abs').getAttribute('aria-label') !== b", arg=before)
    moved = abs_range(ui)
    assert (w2 + timedelta(days=3)).strftime("%d.%m.") in moved
    box = ui.locator(".pln-bar.abs.draft").first.bounding_box()
    hx, y = box["x"] + box["width"] - 3, box["y"] + box["height"] / 2  # the right-hand edge handle
    ui.mouse.move(hx, y)
    ui.mouse.down()
    ui.mouse.move(hx + 2 * 12, y, steps=4)
    ui.mouse.up()
    ui.wait_for_function("(b) => document.querySelector('.pln-bar.abs').getAttribute('aria-label') !== b", arg=moved)
    assert (w2 + timedelta(days=6)).strftime("%d.%m.") in abs_range(ui)
    assert "1 draft change" in ui.inner_text(".pln-draftbar")


def test_creating_and_resizing_show_live_feedback_while_the_mouse_is_down(srv, ui, seeded):
    w2 = seeded["week2"]
    x1, y1 = cell_center(ui, w2.isoformat())
    x2, _ = cell_center(ui, (w2 + timedelta(days=3)).isoformat())
    ui.mouse.move(x1, y1)
    ui.mouse.down()
    ui.mouse.move(x2, y1, steps=6)
    ghost = ui.locator(".pln-ghost")
    assert ghost.count() == 1 and ghost.bounding_box()["width"] > 30  # a visible bar grows under the pointer
    assert ui.locator("#plnDrag").is_visible() and "release to add" in ui.inner_text("#plnDrag")
    ui.mouse.up()
    ui.wait_for_selector(".pln-bar.abs.draft")
    assert ui.locator(".pln-ghost").count() == 0 and not ui.locator("#plnDrag").is_visible()

    box = ui.locator(".pln-bar.abs.draft").first.bounding_box()
    hx, y = box["x"] + box["width"] - 3, box["y"] + box["height"] / 2
    ui.mouse.move(hx, y)
    ui.mouse.down()
    ui.mouse.move(hx + 3 * 12, y, steps=6)
    grown = ui.locator(".pln-bar.abs.draft").first.bounding_box()["width"]
    assert grown > box["width"] + 20  # the bar follows the edge while dragging
    assert "End +3 days" in ui.inner_text("#plnDrag")
    ui.mouse.up()
    ui.wait_for_function("() => !document.querySelector('#plnDrag').offsetParent")


def test_earliest_start_counts_a_draft_vacation_and_shows_the_weekday(srv, ui, seeded):
    import re

    today = date.today()
    # a draft vacation (not applied) from today to Friday of this week
    drag_vacation(ui, today.isoformat(), (monday(today) + timedelta(days=4)).isoformat())
    ui.fill("#plnHrs", "8")
    with ui.expect_request(lambda r: "suggest-start" in r.url) as req:
        ui.click("[data-a=plnStart]")
    sent = req.value.post_data_json
    assert len(sent["changes"]["absences"]) == 1  # the draft travels with the request, nothing is saved
    assert srv.app.state.services.store.list("absences") == []
    ui.wait_for_selector("#plnSugg :text('Earliest feasible start')")
    m = re.search(r"(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (\d{2})\.(\d{2})\.(\d{4})", ui.inner_text("#plnSugg"))
    assert m, "the result shows the weekday and the date"
    found = date(int(m.group(4)), int(m.group(3)), int(m.group(2)))
    assert found > monday(today) + timedelta(days=4)  # after the draft vacation
    assert found.weekday() < 5


def test_contract_without_enough_assigned_time_is_red_with_its_explanation(srv, ui, seeded):
    # 80 h promised over two weeks, only 40 h assigned (the first week): the contract has a shortfall
    bar = ui.locator('.pln-bar.contract[data-kind="com"]').first
    ui.wait_for_selector(".pln-bar.contract.short")
    assert "Retainer" in bar.get_attribute("aria-label")
    assert "short 40 h" in bar.get_attribute("aria-label")  # the tooltip carries the server's explanation
    bar.click()
    ui.wait_for_function("() => document.getElementById('plnWhy').innerText.includes('Retainer')")
    assert "short" in ui.inner_text("#plnWhy").lower()


def test_draft_bar_lists_the_effect_on_the_shortfall(srv, ui, seeded):
    w2 = seeded["week2"]
    drag_vacation(ui, w2.isoformat(), (w2 + timedelta(days=3)).isoformat())
    ui.wait_for_selector(".pln-delta")
    text = ui.inner_text(".pln-delta")
    assert "Demo project P: short" in text and "->" in text


def add_total_allocation(srv, seeded, start: date, end: date, hours: float):
    import httpx

    h = {"Authorization": "Bearer " + srv.token}
    alloc = srv.app.state.services.store.list("allocations")[0]
    r = httpx.post(
        srv.base + "/api/allocations",
        headers=h,
        json={
            "user_id": seeded["me"]["id"],
            "project_id": alloc["project_id"],
            "start": start.isoformat(),
            "end": end.isoformat(),
            "total_hours": hours,
        },
    )
    assert r.status_code < 300, r.text
    return r.json()


def test_a_saved_total_hours_assignment_can_be_dragged_and_its_hours_changed(srv, ui, seeded):
    w4 = seeded["week2"] + timedelta(days=14)
    saved = add_total_allocation(srv, seeded, w4, w4 + timedelta(days=4), 30)
    ui.reload()
    ui.wait_for_selector("#plnWrap .pln-bar")
    bar = ui.locator('.pln-bar.alloc[data-kind="alloc"]', has_text="h total")
    assert bar.count() == 1
    box = bar.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    ui.mouse.move(x, y)
    ui.mouse.down()
    ui.mouse.move(x + 2 * 12, y, steps=5)  # two days to the right
    ui.mouse.up()
    ui.wait_for_selector(".pln-bar.alloc.draft")
    hrs = ui.locator('input.pln-hrs[aria-label^="Total hours"]')
    assert hrs.input_value() == "30"
    with ui.expect_request(lambda r: r.url.endswith("/api/plan/simulate")) as req:
        hrs.fill("45")
        hrs.dispatch_event("change")
    sent = req.value.post_data_json["changes"]["allocations"]
    assert len(sent) == 1 and sent[0]["id"] == saved["id"] and sent[0]["total_hours"] == 45
    assert "hours_per_week" not in sent[0]
    assert sent[0]["start"] == (w4 + timedelta(days=2)).isoformat()
    ui.click("[data-a=plnApply]")
    ui.wait_for_function("() => !document.querySelector('.pln-bar.alloc.draft')")
    row = next(a for a in srv.app.state.services.store.list("allocations") if a["id"] == saved["id"])
    assert row["total_hours"] == 45 and not row.get("hours_per_week") and row["start"] == sent[0]["start"]
    again = ui.locator('.pln-bar.alloc[data-kind="alloc"]', has_text="h total")
    assert again.count() == 1  # editable again after the reload


def test_an_assignment_that_ended_before_today_cannot_be_dragged(srv, ui, seeded):
    today = date.today()
    add_total_allocation(srv, seeded, today - timedelta(days=12), today - timedelta(days=3), 20)
    ui.reload()
    ui.wait_for_selector("#plnWrap .pln-bar")
    bar = ui.locator(".pln-bar.alloc", has_text="(ended)")
    assert bar.count() == 1 and not bar.get_attribute("data-kind")
    box = bar.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    ui.mouse.move(x, y)
    ui.mouse.down()
    ui.mouse.move(x + 3 * 12, y, steps=5)
    ui.mouse.up()
    assert ui.locator(".pln-bar.alloc.draft").count() == 0
