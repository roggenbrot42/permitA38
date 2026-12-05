"""Browser test: the numbering switch wizard writes every value into the page escaped (CodeQL js/xss-through-dom).
A tampered type option must not inject markup; the normal path still fills the pattern and next number."""

import pytest

pytest.importorskip("playwright.sync_api")

from tests.web.test_impressum_prefill import PASSWORD, Server, chromium  # noqa: E402,F401  (shared harness)

EVIL = 'x"><img id="pwn" src=x>'


@pytest.fixture
def srv(tmp_path):
    s = Server(tmp_path)
    yield s
    s.stop()


@pytest.fixture
def ui(browser, srv):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.add_init_script(f"localStorage.setItem('permita38.token', '{srv.token}')")
    pg = ctx.new_page()
    problems: list[str] = []
    pg.on("pageerror", lambda e: problems.append("pageerror: " + str(e)))
    pg.on("dialog", lambda d: (problems.append("dialog: " + d.message), d.accept()))
    pg.goto(srv.base + "/#/numbering")
    pg.wait_for_selector("#n_wizard_type")
    yield pg
    assert problems == []
    ctx.close()


def test_wizard_ignores_a_tampered_type(ui):
    ui.evaluate(
        """v => { const s = document.getElementById('n_wizard_type');
          const o = document.createElement('option'); o.value = v; o.textContent = 'evil'; s.appendChild(o); s.value = v; }""",
        EVIL,
    )
    ui.fill("#n_wizard_last", "RE-2026-1042")
    ui.click("[data-a=numWizard]")
    ui.wait_for_selector("#n_wizard_out code")
    assert ui.locator("#pwn").count() == 0
    assert ui.inner_text("#n_wizard_out code") == "RE-{year}-{n:04d}"
    assert "1043" in ui.inner_text("#n_wizard_out")


def test_wizard_apply_fills_pattern_and_next(ui):
    ui.select_option("#n_wizard_type", "invoice")
    ui.fill("#n_wizard_last", "RE-2026-1042")
    ui.click("[data-a=numWizard]")
    ui.click("[data-a=numWizardApply]")
    assert ui.input_value("#n_pattern_invoice") == "RE-{year}-{n:04d}"
    assert ui.input_value("#n_next_invoice") == "1043"
