"""Read the customer's PO file and suggest its fields (docs/specs/order-confirmation.md, 3.7). Thin: the logic is in
core/service/po_read.py."""

from typing import Annotated

from fastapi import APIRouter, Path
from pydantic import BaseModel, ConfigDict, Field

from permita38.api.deps import Needs, ServicesDep
from permita38.core import validation as v
from permita38.core.service.po_read import PoReadService

router = APIRouter(tags=["sales"])
routers = [router]


class PoReadIn(v.CheckedBody):
    model_config = ConfigDict(extra="forbid")
    po_attachment: Annotated[str, Field(pattern=v.ATTACHMENT_PATTERN)]


class PoReadOut(BaseModel):
    po_number: str | None = None
    po_date: str | None = None
    total_net: str | None = None
    total_gross: str | None = None
    customer_matches: bool | None = None
    total_matches: bool | None = None
    ocr: bool = False
    notes: list[str] = Field(default_factory=list)


@router.post(
    "/offers/{rid}/order/read",
    response_model=PoReadOut,
    summary="read the customer's PO file locally and suggest the PO number and date; nothing is stored",
)
def read_po(
    rid: Annotated[str, Path(pattern=v.ID_PATTERN)],
    body: PoReadIn,
    _: Annotated[dict, Needs("offers", "write")],
    __: Annotated[dict, Needs("attachments", "read")],
    services: ServicesDep,
):
    return PoReadService(services.store, services.config).read(rid, body.po_attachment)
