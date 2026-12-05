"""Contract fulfilment suggestion (docs/specs/order-confirmation.md 3.6). Registered before the generic records
router, so ``/contracts/closing`` is not read as a contract id."""

from typing import Annotated

from fastapi import APIRouter

from permita38.api.deps import Needs, ServicesDep
from permita38.core.service import contract_closing

router = APIRouter(tags=["contracts"])
routers = [router]


@router.get("/contracts/closing", summary="value, invoiced, open and readiness to close per confirmed contract")
def closing(
    _: Annotated[dict, Needs("contracts")], __: Annotated[dict, Needs("invoices")], services: ServicesDep
) -> dict[str, dict]:
    return contract_closing.closing(services.store)
