"""Contract fulfilment suggestion (docs/specs/order-confirmation.md 3.6): which confirmed contracts can be closed."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from permita38.core import calc
from permita38.core.money import dec, q2
from permita38.core.repository import Repository
from permita38.core.service import invoice_state
from permita38.core.service.payments import gross_cents_of
from permita38.core.service.planner.cover import _weekly_demand
from permita38.core.service.planner.load import NOT_INVOICED, _hours, _rate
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


GRACE = timedelta(days=60)  # the final invoice is made after the work ended (R1.5)


def _attribute(
    store: Repository, settings: dict, items: list[Item], offer_ids: dict[str, str | None]
) -> tuple[dict[str, Decimal], dict[str, list[str]]]:
    """Net and statuses of the invoices (draft and cancelled ones are ignored) per contract.

    An invoice counts for contract C when it names C's offer (`offer_id` on both). An invoice without `offer_id`
    counts when it is on C's project and its `service_to` (else `date`) lies in [C.start, C.end + 60 days]; the
    earliest-ending such contract wins. An invoice that names an offer without a contract counts for no contract.
    """
    by_offer: dict[str, Item] = {}
    by_project: dict[str, list[Item]] = {}
    for it in sorted(items, key=lambda c: (c.end, c.start, c.id)):
        offer = offer_ids.get(it.id)
        if offer:
            by_offer.setdefault(offer, it)
        if it.project_id:
            by_project.setdefault(it.project_id, []).append(it)
    net: dict[str, Decimal] = {}
    statuses: dict[str, list[str]] = {}
    all_invoices = store.list("invoices")
    pays = invoice_state.group_by(store.list("payments"), "document_id")
    notes = invoice_state.group_by(invoice_state.credit_notes_of(all_invoices), "corrects_id")
    for inv in all_invoices:
        if inv.get("status") in NOT_INVOICED or inv.get("kind") == "credit_note":
            continue
        if inv.get("offer_id"):  # an invoice that names an offer counts only for that offer's contract (R2.2)
            target = by_offer.get(inv["offer_id"])
        else:
            day = calc.d(inv.get("service_to")) or calc.d(inv.get("date"))
            if day is None:
                continue
            target = next(
                (c for c in by_project.get(inv.get("project_id") or "", []) if c.start <= day <= c.end + GRACE),
                None,
            )
        if target is None:
            continue
        # paid is derived from the open amount of an issued invoice (alpha9-merge.md 4), not from the stored status;
        # a final (not yet sent) invoice is not paid
        status = inv.get("status") or ""
        if status != "final":
            derived = invoice_state.derive(
                inv, gross_cents_of(inv, settings), pays.get(inv["id"], []), notes.get(inv["id"], [])
            )
            if derived.status == "cancelled":
                continue
            status = "paid" if derived.open_cents <= 0 else derived.status
        net[target.id] = net.get(target.id, Decimal(0)) + q2(dec(calc.invoice_amounts(inv, settings)["net"]))
        statuses.setdefault(target.id, []).append(status)
    return net, statuses


def closing(store: Repository) -> dict[str, dict]:
    ctx = calc.context(store)
    settings = effective_settings(ctx["settings"])
    items: list[Item] = []
    contracts = [c for c in store.list("contracts") if (c.get("status") or "confirmed") == "confirmed" and c.get("id")]
    for c in contracts:
        it = _item(c, ctx["projects"], ctx["customers"], settings.get("default_rate"))
        if it:
            items.append(it)
    paid_net, statuses = _attribute(store, settings, items, {c["id"]: c.get("offer_id") for c in contracts})
    out: dict[str, dict] = {}
    for it in items:
        value = _value(it)
        paid = paid_net.get(it.id, Decimal(0))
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
