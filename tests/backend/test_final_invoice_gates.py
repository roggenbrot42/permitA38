# ruff: noqa: F401, F811  (fixtures imported from other test modules)
"""Gates for `final` invoices (docs/specs/alpha9-merge.md section 3): a period with an invoice that is finalized but
not sent (status `final`, or a legacy numbered `draft`) cannot be locked, filed or closed; init refuses likewise."""

from datetime import date

import pytest

from permita38.core import models
from permita38.core.errors import ServiceError
from permita38.core.service.accounting_init import AccountingInitService
from permita38.core.service.final_gate import _performance_day, final_invoices_between
from permita38.core.service.locks import LockService
from permita38.core.service.records import RecordService
from permita38.core.service.sales import SalesService
from permita38.core.service.zm_reports import ZmReportService

from .test_issue_posting import customer, draft, line
from .test_vat_returns import TODAY, USER, journal, make_service, repo  # TODAY = 2026-06-15
from .test_year_closing import USER as BOSS
from .test_year_closing import eur, make_world


def invoice(repo, rid: str, number: str | None, day: str, status: str, **extra) -> dict:
    return repo.save(
        "invoices", {"id": rid, "number": number, "date": day, "status": status, "customer_id": "cust001", **extra}
    )


def cancel(repo, rid: str) -> None:
    repo.save("invoices", {**repo.get("invoices", rid), "status": "cancelled"})


def refused(call, *ids: str, label: str) -> None:
    with pytest.raises(ServiceError) as err:
        call()
    assert err.value.status == 409
    n = len(ids)
    assert err.value.message == (
        f"{n} finalized invoice(s) not sent are dated in {label}: mark them as sent or cancel them first."
    )
    assert [r["id"] for r in err.value.body["final_invoices"]] == list(ids)


@pytest.fixture
def locks(repo):
    return LockService(repo, today=lambda: TODAY, clock=lambda: 1_800_000_000)


# ------------------------------------------------------------------ the helper
def test_helper_lists_final_and_numbered_drafts_in_range_only(repo):
    invoice(repo, "inv001", "R-2", "2026-02-10", "final")
    invoice(repo, "inv002", "R-1", "2026-02-10", "draft")  # legacy numbered draft
    invoice(repo, "inv003", None, "2026-02-11", "draft")  # a plain draft has no number: not listed
    invoice(repo, "inv004", "R-3", "2026-02-12", "sent")
    invoice(repo, "inv005", "R-4", "2026-03-01", "final")  # outside
    invoice(repo, "inv006", "G-1", "2026-02-13", "final", kind="credit_note")
    got = final_invoices_between(repo, date(2026, 2, 1), date(2026, 2, 28))
    assert got == [
        {"id": "inv002", "number": "R-1", "date": "2026-02-10"},
        {"id": "inv001", "number": "R-2", "date": "2026-02-10"},
    ]


# ------------------------------------------------------------------ locks
def test_manual_lock_refuses_then_succeeds_after_cancel(repo, locks):
    invoice(repo, "inv001", "R-1", "2026-02-10", "final")
    refused(lambda: locks.lock_up_to(2026, 2, "manual", "u1"), "inv001", label="2026-01..2026-02")
    refused(lambda: locks.preview_lock_up_to(2026, 2), "inv001", label="2026-01..2026-02")
    assert repo.list("period_locks") == []
    cancel(repo, "inv001")
    assert [(r["year"], r["month"]) for r in locks.lock_up_to(2026, 2, "manual", "u1")] == [(2026, 1), (2026, 2)]


def test_lock_ignores_credit_notes_and_other_months(repo, locks):
    invoice(repo, "crn001", "G-1", "2026-01-10", "final", kind="credit_note")
    invoice(repo, "inv002", "R-2", "2026-03-10", "final")  # March is not locked by "up to February"
    assert len(locks.lock_up_to(2026, 2, "manual", "u1")) == 2
    refused(lambda: locks.lock_up_to(2026, 3, "manual", "u1"), "inv002", label="2026-03")  # only March is new


# ------------------------------------------------------------------ VAT return
def test_vat_return_finalize_refuses_before_anything_happens(repo, locks):
    svc = make_service(repo)
    invoice(repo, "inv001", "R-1", "2026-01-20", "draft")  # legacy numbered draft
    d = svc.create_draft(2026, "month", 1)
    refused(lambda: svc.finalize(d["id"], USER), "inv001", label="2026-01")
    assert repo.list("period_locks") == [] and repo.get("vat_returns", d["id"])["status"] == "draft"
    cancel(repo, "inv001")
    finalized = svc.finalize(d["id"], USER)
    assert finalized["status"] == "final"


# ------------------------------------------------------------------ performance date (Soll)
@pytest.mark.parametrize("extra", [{}, {"tax_treatment": "eu_b2b_service"}])
def test_final_invoice_with_only_service_from_blocks_the_performance_period_and_the_invoice_period(repo, locks, extra):
    """Dated 2026-04-02, performed (service_from only) 2026-03-28: it belongs to March (Soll) and to April."""
    svc = make_service(repo)
    zm = ZmReportService(repo, today=lambda: TODAY, clock=lambda: 1_800_000_000)
    invoice(repo, "inv001", "R-1", "2026-04-02", "final", service_from="2026-03-28", **extra)
    march = svc.create_draft(2026, "month", 3)
    refused(lambda: svc.finalize(march["id"], USER), "inv001", label="2026-01..2026-03")
    q1 = zm.create_draft(2026, 1)
    refused(lambda: zm.finalize(q1["id"], USER), "inv001", label="Q1 2026")
    refused(lambda: locks.lock_up_to(2026, 3, "manual", "u1"), "inv001", label="2026-01..2026-03")
    april = svc.create_draft(2026, "month", 4)
    refused(lambda: svc.finalize(april["id"], USER), "inv001", label="2026-01..2026-04")
    assert repo.list("period_locks") == []


def test_a_malformed_service_date_falls_back_to_the_invoice_date():
    day = date(2026, 4, 2)
    assert _performance_day({"service_to": "not a date", "service_from": "2026-03-28"}, day) == day
    assert _performance_day({"service_from": "2026-03-28"}, day) == date(2026, 3, 28)
    assert _performance_day({"service_to": "2026-03-30", "service_from": "2026-03-28"}, day) == date(2026, 3, 30)
    assert _performance_day({}, day) == day


# ------------------------------------------------------------------ ZM
def test_zm_finalize_refuses_with_the_quarter(repo):
    zm = ZmReportService(repo, today=lambda: TODAY, clock=lambda: 1_800_000_000)
    invoice(repo, "inv001", "R-1", "2026-03-31", "final")
    invoice(repo, "inv002", "R-2", "2026-04-01", "final")  # Q2: not in Q1
    d = zm.create_draft(2026, 1)
    refused(lambda: zm.finalize(d["id"], USER), "inv001", label="Q1 2026")
    cancel(repo, "inv001")
    with pytest.raises(ServiceError) as err:
        zm.finalize(d["id"], USER)
    assert err.value.status == 422  # past the gate: no EU services in the quarter


# ------------------------------------------------------------------ year end
def test_eur_year_end_refuses_for_a_month_locked_long_ago(eur):
    w = eur
    w.lock_november()
    invoice(w.repo, "inv001", "R-1", "2025-03-05", "draft")  # written into a locked month by an older version
    refused(lambda: w.closing.end_year(2025, BOSS), "inv001", label="2025")
    assert w.repo.find("fiscal_years", year=2025)[0].get("closed_at") is None
    cancel(w.repo, "inv001")
    assert w.closing.end_year(2025, BOSS)["closed_at"] is not None


def test_accrual_close_refuses_for_any_month_of_the_year(tmp_path, monkeypatch):
    w = make_world(tmp_path, monkeypatch, "accrual")
    try:
        w.lock_november()
        invoice(w.repo, "inv001", "R-1", "2025-06-30", "final")
        refused(lambda: w.closing.close(2025, [], BOSS), "inv001", label="2025")
        cancel(w.repo, "inv001")
        assert w.closing.close(2025, [], BOSS)["closed_at"] is not None
    finally:
        w.repo.close()


def test_year_end_ignores_other_years_and_credit_notes(eur):
    w = eur
    w.lock_november()
    invoice(w.repo, "inv001", "R-1", "2026-01-02", "final")
    invoice(w.repo, "crn001", "G-1", "2025-05-02", "final", kind="credit_note")
    assert w.closing.end_year(2025, BOSS)["closed_at"] is not None


# ------------------------------------------------------------------ init
INIT = models.AccountingInitIn(chart="skr03", income_basis="accrual", vat_basis="soll", accounting_start="2026-01-01")


def test_init_refuses_with_a_final_invoice_before_the_start(repo):
    repo.delete("fiscal_years", repo.find("fiscal_years", year=2026)[0]["id"])
    invoice(repo, "inv001", "R-1", "2025-12-31", "final")
    invoice(repo, "inv002", "R-2", "2026-01-01", "final")  # on the start: not before it
    refused(lambda: AccountingInitService(repo).run(INIT, BOSS), "inv001", label="before the accounting start")
    assert "accounting.start" not in repo.settings() and repo.find("fiscal_years") == []


# ------------------------------------------------------------------ real invoices, real Mark as sent
def real_final(repo, day: str, **extra) -> str:
    """A real invoice through ``SalesService.finalize``: status ``final``, numbered, no snapshot."""
    inv = draft(repo, day, [line("100.00")], customer=customer(repo), **extra)
    out = SalesService(repo, RecordService(repo)).finalize("invoices", inv["id"])
    assert out["status"] == "final"
    return out["id"]


def mark_sent(repo, ident: str) -> None:
    sales = SalesService(repo, RecordService(repo))
    inv = repo.get("invoices", ident)
    sales.update_invoice({"id": "u1x000", "role": "boss"}, ident, {**inv, "status": "sent"})
    assert repo.get("invoices", ident)["status"] == "sent"


def test_lock_refuses_a_real_final_invoice_then_passes_after_mark_as_sent(repo, locks):
    ident = real_final(repo, "2026-02-10")
    refused(lambda: locks.lock_up_to(2026, 2, "manual", "u1"), ident, label="2026-01..2026-02")
    mark_sent(repo, ident)
    assert [(r["year"], r["month"]) for r in locks.lock_up_to(2026, 2, "manual", "u1")] == [(2026, 1), (2026, 2)]


def test_vat_return_refuses_a_real_final_invoice_then_passes_after_mark_as_sent(repo):
    svc = make_service(repo)
    ident = real_final(repo, "2026-01-20")
    d = svc.create_draft(2026, "month", 1)
    refused(lambda: svc.finalize(d["id"], USER), ident, label="2026-01")
    mark_sent(repo, ident)
    assert svc.finalize(d["id"], USER)["status"] == "final"


def test_zm_passes_the_gate_after_mark_as_sent(repo):
    zm = ZmReportService(repo, today=lambda: TODAY, clock=lambda: 1_800_000_000)
    ident = real_final(repo, "2026-03-20")
    d = zm.create_draft(2026, 1)
    refused(lambda: zm.finalize(d["id"], USER), ident, label="Q1 2026")
    mark_sent(repo, ident)
    with pytest.raises(ServiceError) as err:
        zm.finalize(d["id"], USER)
    assert err.value.status == 422  # past the gate


def test_eur_year_end_refuses_a_real_final_invoice_then_passes_after_mark_as_sent(eur):
    w = eur
    w.lock_november()
    ident = real_final(w.repo, "2025-12-10")
    refused(lambda: w.closing.end_year(2025, BOSS), ident, label="2025")
    mark_sent(w.repo, ident)
    assert w.closing.end_year(2025, BOSS)["closed_at"] is not None


# ------------------------------------------------------------------ the performance date counts (spec 8.5)
def test_a_late_invoice_for_earlier_work_blocks_the_earlier_month(repo, locks):
    invoice(repo, "inv001", "R-1", "2026-02-03", "final", service_to="2026-01-20")
    refused(lambda: locks.lock_up_to(2026, 1, "manual", "u1"), "inv001", label="2026-01")
    assert final_invoices_between(repo, date(2026, 2, 1), date(2026, 2, 28))[0]["id"] == "inv001"  # still its own date


def test_the_later_of_service_to_and_service_date_decides(repo):
    invoice(repo, "inv001", "R-1", "2026-02-10", "final", service_date="2026-03-01", service_to="2026-03-05")
    assert [r["id"] for r in final_invoices_between(repo, date(2026, 3, 5), date(2026, 3, 5))] == ["inv001"]
    assert final_invoices_between(repo, date(2026, 3, 6), date(2026, 3, 31)) == []
    assert final_invoices_between(repo, date(2026, 1, 1), date(2026, 1, 31)) == []


def test_q4_work_invoiced_in_q1_blocks_the_q4_zm(repo):
    zm = ZmReportService(repo, today=lambda: TODAY, clock=lambda: 1_800_000_000)
    invoice(repo, "inv001", "R-1", "2026-01-15", "final", service_from="2025-12-20")
    repo.save("fiscal_years", {**repo.find("fiscal_years", year=2026)[0], "id": "fy2025x", "year": 2025})
    d = zm.create_draft(2025, 4)
    refused(lambda: zm.finalize(d["id"], USER), "inv001", label="Q4 2025")


# ------------------------------------------------------------------ HTTP
def test_the_manual_lock_route_answers_409_with_the_final_invoices(boss_client):
    c = boss_client
    made = c.post("/api/accounting/years", json={"year": 2026, "chart": "skr03", "income_basis": "eur"})
    assert made.status_code == 201, made.text
    cust = c.post("/api/customers", json={"name": "Demo Client GmbH"}).json()
    inv = c.post(
        "/api/invoices",
        json={
            "customer_id": cust["id"],
            "date": "2026-02-10",
            "lines": [{"description": "Work", "qty": 1, "price": "100.00", "vat": "19"}],
        },
    ).json()
    done = c.post(f"/api/invoices/{inv['id']}/finalize")
    assert done.status_code == 200, done.text
    r = c.post("/api/accounting/locks", json={"year": 2026, "month": 2})
    assert r.status_code == 409, r.text
    body = r.json()
    assert "finalized invoice(s) not sent" in body["detail"]
    assert body["final_invoices"] == [{"id": inv["id"], "number": done.json()["number"], "date": "2026-02-10"}]
