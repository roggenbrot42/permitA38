"""Gate for invoices that are finalized but not sent (docs/specs/alpha9-merge.md section 3).

An invoice in status ``final`` (or a legacy numbered ``draft``) is not issued: it has no VAT and no booking yet. A period
that contains one must not be locked, filed or closed. No SQL here.
"""

from datetime import date
from typing import Any

from permita38.core.accounting.postings_issue import performance_date
from permita38.core.errors import ServiceError
from permita38.core.repository import Repository


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _is_credit(row: Any) -> bool:
    return row.get("kind") == "credit_note" or bool(row.get("credit_kind"))


def _performance_day(inv: Any, fallback: date) -> date:
    """``service_to``, else ``service_from``, else the invoice date (a malformed date falls back to the invoice date)."""
    try:
        return performance_date(inv, fallback)
    except ValueError:
        return fallback


def final_invoices_between(store: Repository, start: date, end: date) -> list[dict[str, Any]]:
    """``[{id, number, date}]`` of the invoices (no credit notes) with status ``final``, or a legacy numbered ``draft``,
    whose invoice date or performance date (``service_to``, else ``service_from``, else the date) lies in
    ``start``..``end`` (inclusive; docs/specs/alpha9-merge.md 8.5), sorted by date and number."""
    out: list[dict[str, Any]] = []
    for inv in store.list("invoices"):
        if _is_credit(inv):
            continue
        status = str(inv.get("status") or "draft")
        if status != "final" and not (status == "draft" and inv.get("number")):
            continue
        day = _day(inv.get("date"))
        if day is None:
            continue
        if not (start <= day <= end or start <= _performance_day(inv, day) <= end):
            continue
        out.append({"id": str(inv["id"]), "number": inv.get("number"), "date": day.isoformat()})
    out.sort(key=lambda r: (r["date"], str(r["number"] or "")))
    return out


def check_no_final_invoices(store: Repository, start: date, end: date, label: str) -> None:
    """409 with ``body={"final_invoices": [...]}`` while a finalized, unsent invoice is dated in the period."""
    found = final_invoices_between(store, start, end)
    if found:
        raise ServiceError(
            409,
            f"{len(found)} finalized invoice(s) not sent are dated in {label}: mark them as sent or cancel them first.",
            body={"final_invoices": found},
        )
