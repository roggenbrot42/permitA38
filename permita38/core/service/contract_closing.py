"""Contract fulfilment suggestion (docs/specs/order-confirmation.md 3.6): which confirmed contracts can be closed."""

from __future__ import annotations

from decimal import Decimal

from permita38.core import calc
from permita38.core.money import dec, q2
from permita38.core.repository import Repository
from permita38.core.service.planner.cover import _weekly_demand
from permita38.core.service.planner.load import NOT_INVOICED, _hours, _invoiced, _rate
from permita38.core.service.planner.model import Item
from permita38.core.settings import effective_settings


def _money(value: Decimal) -> str:
    return f"{q2(value):.2f}"


def _item(contract: dict, projects: dict, customers: dict, default_rate: object) -> Item | None:
    """The contract as the planner builds it, but without any project-status or horizon filter."""
    start, end = calc.d(contract.get("start")), calc.d(contract.get("end"))
    if not start or not end or end < start:
        return None
    hours = _hours(contract)
    project = projects.get(contract.get("project_id")) or {}
    customer = customers.get(contract.get("customer_id") or project.get("customer_id")) or {}
    rate = _rate(contract.get("rate"), project.get("rate"), customer.get("rate"), default_rate)
    return Item(
        kind="contract",
        id=contract["id"],
        title=contract.get("title") or "Contract",
        project_id=contract.get("project_id") or None,
        start=start,
        end=end,
        hours_per_week=hours[0] if hours else None,
        total_hours=hours[1] if hours else None,
        rate=rate,
    )


def _value(item: Item) -> Decimal | None:
    """hours x rate; None without hours or rate. Weekly contracts use the Overview's weekly demand (D2)."""
    if item.rate <= 0:
        return None
    if item.hours_per_week is not None:
        promised = sum(_weekly_demand(item).values())
    elif item.total_hours is not None:
        promised = item.total_hours
    else:
        return None
    return q2(dec(round(promised, 6)) * item.rate)


def closing(store: Repository) -> dict[str, dict]:
    ctx = calc.context(store)
    settings = effective_settings(ctx["settings"])
    items: list[Item] = []
    for c in store.list("contracts"):
        if (c.get("status") or "confirmed") != "confirmed" or not c.get("id"):
            continue
        it = _item(c, ctx["projects"], ctx["customers"], settings.get("default_rate"))
        if it:
            items.append(it)
    invoiced = _invoiced(store, settings, items)
    # statuses of the invoices attributed to each contract (same attribution as _invoiced)
    by_project: dict[str, list[Item]] = {}
    for it in sorted(items, key=lambda c: (c.end, c.start, c.id)):
        if it.project_id:
            by_project.setdefault(it.project_id, []).append(it)
    statuses: dict[str, list[str]] = {}
    for inv in store.list("invoices"):
        if inv.get("status") in NOT_INVOICED or inv.get("project_id") not in by_project:
            continue
        day = calc.d(inv.get("date"))
        if day is None:
            continue
        target = next((c for c in by_project[inv["project_id"]] if c.start <= day <= c.end), None)
        if target:
            statuses.setdefault(target.id, []).append(inv.get("status") or "")
    out: dict[str, dict] = {}
    for it in items:
        value = _value(it)
        paid = invoiced.get(it.id, Decimal(0))
        sts = statuses.get(it.id, [])
        all_paid = bool(sts) and all(s == "paid" for s in sts)
        open_ = (value or Decimal(0)) - paid
        out[it.id] = {
            "value": _money(value or Decimal(0)),
            "invoiced": _money(paid),
            "open": _money(open_),
            "all_paid": all_paid,
            "ready": value is not None and bool(sts) and open_ <= 0 and all_paid,
        }
    return out
