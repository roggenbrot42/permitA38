"""Gate for invoices that are finalized but not sent (docs/specs/alpha9-merge.md section 3).

An invoice in status ``final`` (or a legacy numbered ``draft``) is not issued: it has no VAT and no booking yet. A period
that contains one must not be locked, filed or closed. No SQL here.
"""

from datetime import date
from typing import Any

from permita38.core.errors import ServiceError
from permita38.core.repository import Repository


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _is_credit(row: Any) -> bool:
    return row.get("kind") == "credit_note" or bool(row.get("credit_kind"))


def final_invoices_between(store: Repository, start: date, end: date) -> list[dict[str, Any]]:
    """``[{id, number, date}]`` of the invoices (no credit notes) with status ``final``, or a legacy numbered ``draft``,
    dated in ``start``..``end`` (inclusive), sorted by date and number."""
    out: list[dict[str, Any]] = []
    for inv in store.list("invoices"):
        if _is_credit(inv):
            continue
        status = str(inv.get("status") or "draft")
        if status != "final" and not (status == "draft" and inv.get("number")):
            continue
        day = _day(inv.get("date"))
        if day is None or not start <= day <= end:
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
