# ruff: noqa: F811
"""The issue event moves to Mark as sent (docs/specs/alpha9-merge.md 1, 2, 7).

Finalize only numbers a ``final`` invoice. The snapshot and the ``issue`` posting come with ``final`` -> ``sent`` (or
``paid``). Oracle numbers are read from ``fixtures/accounting_oracle.json`` (A1, never edited here).
"""

from datetime import date
from decimal import Decimal

import pytest

from permita38.core.errors import ServiceError
from permita38.core.service.credit_notes import CreditNoteService
from permita38.core.service.invoice_state import NOT_SENT_MESSAGE, is_issued

from .test_issue_posting import (  # noqa: F401  (fixtures and helpers)
    CASES,
    draft,
    entries,
    entry_rows,
    events,
    init,
    invoice_from_event,
    line,
    oracle_rows,
    repo,
    sales,
)

BOSS = {"id": "u1x000", "role": "boss"}
POSTED = "This invoice is posted. Issue a credit note (storno) instead of reopening it."


@pytest.fixture
def cn(repo, sales):
    return CreditNoteService(repo, sales.postings.journal, sales.payments)


def a1_final(repo, sales):
    """The A1 oracle invoice (accrual/soll, 1000.00 net + 19 %), finalized only."""
    init(repo, income="accrual", vat="soll")
    inv = invoice_from_event(repo, events(CASES["A1-accrual-soll"])[0])
    return sales.finalize("invoices", inv["id"])


def test_finalize_assigns_the_number_but_posts_and_snapshots_nothing(repo, sales):
    out = a1_final(repo, sales)
    stored = repo.get("invoices", out["id"])
    assert out["status"] == "final" and out["number"]
    assert "issued" not in stored and not is_issued(stored)
    assert entries(repo) == []
    assert out["due_date"]


def test_a_final_invoice_stays_editable(repo, sales):
    inv = a1_final(repo, sales)
    out = sales.update_invoice(BOSS, inv["id"], {**inv, "title": "Edited title"})
    assert out["title"] == "Edited title" and out["status"] == "final"
    assert "open_amount" not in out  # not issued: no derived payment fields


def test_mark_sent_posts_the_former_finalize_entry(repo, sales):
    inv = a1_final(repo, sales)
    out = sales.update_invoice(BOSS, inv["id"], {**inv, "status": "sent"})
    case = CASES["A1-accrual-soll"]
    expected = next(e for e in case["entries"] if e["event"] == 0)
    posted = entries(repo)
    assert len(posted) == 1
    assert entry_rows(posted[0]) == oracle_rows(expected)
    assert posted[0].booking_date == "2026-01-14" and posted[0].event_key == f"issue:{inv['id']}"
    assert out["status"] == "sent" and out["open_amount"] == "1190.00"
    assert repo.get("invoices", inv["id"])["issued"]["gross"] == 119000
    assert is_issued(repo.get("invoices", inv["id"]))


def test_mark_sent_before_the_initialisation_takes_the_snapshot_only(repo, sales):
    cust = repo.save("customers", dict(name="Demo Client GmbH"))
    inv = sales.finalize("invoices", draft(repo, "2026-03-10", [line("100.00")], customer=cust)["id"])
    sales.update_invoice(BOSS, inv["id"], {**inv, "status": "sent"})
    assert repo.get("invoices", inv["id"])["issued"]["gross"] == 11900
    assert entries(repo) == []


def test_final_to_paid_issues_and_pays_the_open_amount(repo, sales):
    inv = a1_final(repo, sales)
    out = sales.update_invoice(BOSS, inv["id"], {**inv, "status": "paid", "paid_date": "2026-02-03"})
    assert out["status"] == "paid" and out["open_amount"] == "0.00" and out["paid_date"] == "2026-02-03"
    assert out["paid_amount"] == "1190.00"
    keys = [e.event_key for e in entries(repo)]
    (row,) = repo.find("payments", document_id=inv["id"])
    assert keys == [f"issue:{inv['id']}", f"payment:{row['id']}"]
    assert row["amount_cents"] == 119000 and row["date"] == "2026-02-03" and row["note"] == "recorded as paid"


def test_final_to_paid_without_a_date_pays_today(repo, sales):
    inv = a1_final(repo, sales)
    out = sales.update_invoice(BOSS, inv["id"], {**inv, "status": "paid"})
    assert out["open_amount"] == "0.00" and out["paid_date"] == date.today().isoformat()


def test_sent_to_paid_without_a_date_pays_the_open_amount_today(repo, sales):
    inv = a1_final(repo, sales)
    sent = sales.update_invoice(BOSS, inv["id"], {**inv, "status": "sent"})
    assert sent["status"] == "sent"
    out = sales.update_invoice(BOSS, inv["id"], {"status": "paid"})
    assert out["status"] == "paid" and out["open_amount"] == "0.00" and out["paid_date"] == date.today().isoformat()
    (row,) = repo.find("payments", document_id=inv["id"])
    assert row["amount_cents"] == 119000 and row["date"] == date.today().isoformat()


def test_sent_to_paid_before_the_invoice_date_is_422(repo, sales):
    inv = a1_final(repo, sales)
    sales.update_invoice(BOSS, inv["id"], {**inv, "status": "sent"})
    with pytest.raises(ServiceError) as exc:
        sales.update_invoice(BOSS, inv["id"], {"status": "paid", "paid_date": "2026-01-13"})
    assert exc.value.status == 422
    assert repo.find("payments", document_id=inv["id"]) == []


def test_final_to_paid_date_rules_roll_everything_back(repo, sales):
    inv = a1_final(repo, sales)
    for bad in ("2026-01-13", "2999-01-01"):
        with pytest.raises(ServiceError) as exc:
            sales.update_invoice(BOSS, inv["id"], {**inv, "status": "paid", "paid_date": bad})
        assert exc.value.status == 422
    stored = repo.get("invoices", inv["id"])
    assert stored["status"] == "final" and "issued" not in stored and entries(repo) == []


def test_final_to_cancelled_posts_and_snapshots_nothing(repo, sales):
    inv = a1_final(repo, sales)
    out = sales.update_invoice(BOSS, inv["id"], {**inv, "status": "cancelled"})
    assert out["status"] == "cancelled"
    assert "issued" not in repo.get("invoices", inv["id"]) and entries(repo) == []


def test_payments_and_credit_notes_on_a_final_invoice_are_409(repo, sales, cn):
    inv = a1_final(repo, sales)
    with pytest.raises(ServiceError) as exc:
        sales.payments.record(inv["id"], date="2026-02-03", amount=Decimal("10.00"), user=BOSS)
    assert exc.value.status == 409 and exc.value.message == NOT_SENT_MESSAGE
    for kind in ("storno", "write_off"):
        with pytest.raises(ServiceError) as exc:
            cn.create(inv["id"], credit_kind=kind, date="2026-02-03", reason="x", user=BOSS)
        assert exc.value.status == 409 and exc.value.message == NOT_SENT_MESSAGE
    with pytest.raises(ServiceError) as exc:
        cn.create(inv["id"], credit_kind="partial", date="2026-02-03", reason="x", amounts={"19": "10.00"}, user=BOSS)
    assert exc.value.status == 409 and exc.value.message == NOT_SENT_MESSAGE
    assert entries(repo) == [] and repo.find("payments", document_id=inv["id"]) == []


def test_reopen_of_a_posted_invoice_is_409(repo, sales):
    inv = a1_final(repo, sales)
    sales.update_invoice(BOSS, inv["id"], {**inv, "status": "sent"})
    with pytest.raises(ServiceError) as exc:
        sales.reopen_invoice(inv["id"], "typo")
    assert exc.value.status == 409 and exc.value.message == POSTED
    stored = repo.get("invoices", inv["id"])
    assert stored["status"] == "sent" and stored["issued"]["gross"] == 119000


def test_reopen_of_an_issued_not_posted_invoice_removes_the_snapshot(repo, sales):
    cust = repo.save("customers", dict(name="Demo Client GmbH"))
    inv = sales.finalize("invoices", draft(repo, "2026-03-10", [line("100.00")], customer=cust)["id"])
    sales.update_invoice(BOSS, inv["id"], {**inv, "status": "sent"})
    out = sales.reopen_invoice(inv["id"], "wrong address")
    stored = repo.get("invoices", inv["id"])
    assert out["status"] == "final" and stored["status"] == "final" and "issued" not in stored
    (log,) = repo.find("numbering_log", action="reopen")
    assert log["before"] == {"number": inv["number"], "status": "sent", "issued": True}
    # not issued any more: payments are refused again, and it can be marked as sent again
    with pytest.raises(ServiceError) as exc:
        sales.payments.record(inv["id"], date="2026-03-11", amount=Decimal("1.00"), user=BOSS)
    assert exc.value.status == 409
    sales.update_invoice(BOSS, inv["id"], {**inv, "status": "sent"})
    assert repo.get("invoices", inv["id"])["issued"]["gross"] == 11900


def test_reopen_of_a_final_to_cancelled_invoice_is_allowed(repo, sales):
    inv = a1_final(repo, sales)
    sales.update_invoice(BOSS, inv["id"], {**inv, "status": "cancelled"})
    out = sales.reopen_invoice(inv["id"], "cancelled by mistake")
    assert out["status"] == "final"
    (log,) = repo.find("numbering_log", action="reopen")
    assert log["before"] == {"number": inv["number"], "status": "cancelled"}


def test_final_to_cancelled_stores_the_server_owned_marker(repo, sales):
    inv = a1_final(repo, sales)
    assert "cancelled_unsent" not in repo.get("invoices", inv["id"])
    sales.update_invoice(BOSS, inv["id"], {**inv, "status": "cancelled"})
    assert repo.get("invoices", inv["id"])["cancelled_unsent"] is True


def test_a_client_cannot_set_or_clear_the_cancelled_unsent_marker(repo, sales):
    inv = a1_final(repo, sales)
    sales.update_invoice(BOSS, inv["id"], {**inv, "cancelled_unsent": True})  # still final: not stored
    assert "cancelled_unsent" not in repo.get("invoices", inv["id"])
    sales.update_invoice(BOSS, inv["id"], {**inv, "status": "cancelled", "cancelled_unsent": False})
    stored = repo.get("invoices", inv["id"])
    assert stored["cancelled_unsent"] is True
    sales.update_invoice(BOSS, inv["id"], {**stored, "cancelled_unsent": False, "notes": "x"})
    assert repo.get("invoices", inv["id"])["cancelled_unsent"] is True


def test_reopen_removes_the_cancelled_unsent_marker(repo, sales):
    inv = a1_final(repo, sales)
    sales.update_invoice(BOSS, inv["id"], {**inv, "status": "cancelled"})
    sales.reopen_invoice(inv["id"], "cancelled by mistake")
    assert "cancelled_unsent" not in repo.get("invoices", inv["id"])


@pytest.mark.parametrize("status", ["sent", "paid", "final"])
def test_a_cancelled_unsent_invoice_cannot_change_status_by_put(repo, sales, status):
    inv = a1_final(repo, sales)
    sales.update_invoice(BOSS, inv["id"], {**inv, "status": "cancelled"})
    stored = repo.get("invoices", inv["id"])
    with pytest.raises(ServiceError) as exc:
        sales.update_invoice(BOSS, inv["id"], {**stored, "status": status, "paid_date": "2026-01-20"})
    assert (exc.value.status, exc.value.message) == (409, "The invoice is cancelled. Reopen it first.")
    after = repo.get("invoices", inv["id"])
    assert after["status"] == "cancelled" and "issued" not in after and entries(repo) == []


def test_a_cancelled_unsent_invoice_may_keep_its_status_and_change_notes(repo, sales):
    inv = a1_final(repo, sales)
    sales.update_invoice(BOSS, inv["id"], {**inv, "status": "cancelled"})
    stored = repo.get("invoices", inv["id"])
    sales.update_invoice(BOSS, inv["id"], {**stored, "notes": "kept"})
    after = repo.get("invoices", inv["id"])
    assert after["status"] == "cancelled" and after["notes"] == "kept" and after["cancelled_unsent"] is True


def test_reopen_of_a_cancelled_unsent_invoice_then_mark_sent_issues_and_posts(repo, sales):
    inv = a1_final(repo, sales)
    sales.update_invoice(BOSS, inv["id"], {**inv, "status": "cancelled"})
    reopened = sales.reopen_invoice(inv["id"], "cancelled by mistake")
    sales.update_invoice(BOSS, inv["id"], {**reopened, "status": "sent"})
    after = repo.get("invoices", inv["id"])
    assert after["status"] == "sent" and "issued" in after and entries(repo) != []
