import re
from typing import Annotated, Any

from fastapi import APIRouter, Response
from pydantic import Field

from permita38.api import money_out
from permita38.api.deps import Needs, ServicesDep, SessionOnly
from permita38.api.responses import present, stored
from permita38.core import validation as v
from permita38.core.models import Contract, Document, OrderIn, Project, ReopenIn
from permita38.core.service import invoice_state

router = APIRouter(tags=["sales"])
routers = [router]


class DocumentResult(Document):
    """A saved offer or invoice plus its non-blocking planning warnings (never stored)."""

    planning_warnings: list[dict] | None = None
    sanity_warnings: list[dict] | None = None


def _doc(services, coll: str, doc: dict, finalize: bool = False) -> dict:
    if coll == "invoices" and isinstance(doc.get("issued"), dict):
        doc = {**doc, "issued": invoice_state.present_snapshot(doc["issued"])}
    return money_out.convert_warnings(
        {
            **doc,
            "planning_warnings": services.planner.warnings_for(coll, doc),
            "sanity_warnings": services.sanity.check(coll, doc, None, finalize=finalize),
        }
    )


class FromTime(v.CheckedBody):
    customer_id: v.OptId = None
    project_id: v.OptId = None
    date_from: v.OptDate = Field(None, alias="from")
    date_to: v.OptDate = Field(None, alias="to")


def _pdf(services, coll: str, rid: str) -> Response:
    data, name = services.sales.pdf(coll, rid)
    safe = re.sub(r"[^\w.-]", "_", name)
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{safe}"'})


@router.post("/invoices/from-time", response_model=DocumentResult, response_model_exclude_none=True)
def invoice_from_time(body: FromTime, _: Annotated[dict, Needs("invoices", "write")], services: ServicesDep):
    """Group unbilled, billable time of one customer by project/task/rate into a draft invoice.

    The customer is ``customer_id`` or, when only ``project_id`` is given, that project's customer; one of them is
    required. Personal projects are never billed.
    """
    inv = services.sales.invoice_from_time(body.customer_id, body.project_id, body.date_from, body.date_to)
    return _doc(services, "invoices", inv)


@router.post("/invoices/{rid}/finalize", response_model=DocumentResult, response_model_exclude_none=True)
def finalize_invoice(rid: str, user: Annotated[dict, Needs("invoices", "write")], services: ServicesDep):
    """Issue the invoice. The answer carries the derived payment fields; ``paid_date`` is always present (null while
    unpaid), so the response is sent without the ``exclude_none`` filter."""
    doc = services.sales.invoice_view(services.sales.finalize("invoices", rid, user))
    return stored(DocumentResult, _doc(services, "invoices", doc, finalize=True))


@router.post(
    "/invoices/{rid}/reopen",
    response_model=DocumentResult,
    response_model_exclude_none=True,
    summary="take a sent or cancelled invoice back to final (not sent yet); boss only, logged with a reason",
    dependencies=[SessionOnly],
)
def reopen_invoice(
    rid: str, body: ReopenIn, _: Annotated[dict, Needs("settings", "write", full=True)], services: ServicesDep
):
    doc = services.sales.invoice_view(services.sales.reopen_invoice(rid, body.reason))
    return stored(DocumentResult, _doc(services, "invoices", doc))


@router.get("/invoices/{rid}/pdf", response_class=Response, responses={200: {"content": {"application/pdf": {}}}})
def invoice_pdf(rid: str, _: Annotated[dict, Needs("invoices")], services: ServicesDep):
    return _pdf(services, "invoices", rid)


@router.post("/offers/{rid}/finalize", response_model=DocumentResult, response_model_exclude_none=True)
def finalize_offer(rid: str, user: Annotated[dict, Needs("offers", "write")], services: ServicesDep):
    return _doc(services, "offers", services.sales.finalize("offers", rid, user), finalize=True)


@router.get("/offers/{rid}/pdf", response_class=Response, responses={200: {"content": {"application/pdf": {}}}})
def offer_pdf(rid: str, _: Annotated[dict, Needs("offers")], services: ServicesDep):
    return _pdf(services, "offers", rid)


@router.post("/offers/{rid}/accept", summary="mark accepted; creates or extends a project and, if planned, a contract")
def accept_offer(rid: str, _: Annotated[dict, Needs("offers", "write")], services: ServicesDep) -> dict[str, Any]:
    out = services.sales.accept_offer(rid)
    out["planning_warnings"] = services.planner.warnings_for("projects", out["project"])
    if out.get("contract"):
        out["planning_warnings"] += services.planner.warnings_for("contracts", out["contract"])
    out["offer"] = present(Document, out["offer"])
    out["project"] = present(Project, out["project"])
    if out.get("contract"):
        out["contract"] = present(Contract, out["contract"])
    return money_out.convert_warnings(out)


@router.post("/offers/{rid}/to-invoice", response_model=DocumentResult, response_model_exclude_none=True)
def offer_to_invoice(rid: str, _: Annotated[dict, Needs("invoices", "write")], services: ServicesDep):
    return _doc(services, "invoices", services.sales.offer_to_invoice(rid))


@router.post("/offers/{rid}/order", response_model=DocumentResult, response_model_exclude_none=True)
def record_order(rid: str, body: OrderIn, _: Annotated[dict, Needs("offers", "write")], services: ServicesDep):
    """Record the customer's order (PO) on a sent or accepted offer."""
    o = services.sales.record_order(rid, body.po_number, body.po_date, body.po_attachment)
    return _doc(services, "offers", o)


@router.post("/offers/{rid}/to-order-confirmation", response_model=DocumentResult, response_model_exclude_none=True)
def offer_to_order_confirmation(rid: str, _: Annotated[dict, Needs("offers", "write")], services: ServicesDep):
    return _doc(services, "order_confirmations", services.sales.offer_to_order_confirmation(rid))


@router.post("/order_confirmations/{rid}/finalize", response_model=DocumentResult, response_model_exclude_none=True)
def finalize_order_confirmation(rid: str, _: Annotated[dict, Needs("offers", "write")], services: ServicesDep):
    return _doc(services, "order_confirmations", services.sales.finalize("order_confirmations", rid), finalize=True)


@router.get(
    "/order_confirmations/{rid}/pdf", response_class=Response, responses={200: {"content": {"application/pdf": {}}}}
)
def order_confirmation_pdf(rid: str, _: Annotated[dict, Needs("offers")], services: ServicesDep):
    return _pdf(services, "order_confirmations", rid)
