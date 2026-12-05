"""Read the customer's order (PO) file and suggest the PO fields (docs/specs/order-confirmation.md, 3.7).

Local only (``runner.read_file``: PDF text, OCR when installed). Nothing is stored. A file that cannot be read gives
null fields and a note, never an error.
"""

from decimal import Decimal
from typing import Any

from permita38.core import calc
from permita38.core.errors import ServiceError
from permita38.core.money import dec
from permita38.core.receipts import docrules, porules, runner
from permita38.core.repository import ID_RE, Repository
from permita38.core.settings import effective_settings
from permita38.core.uploads import MAX_UPLOAD, check_upload

ACCEPTED = [".pdf", ".png", ".jpg", ".jpeg"]
_NOT_READ = {
    "ocr_unavailable": "Text recognition is not installed; only PDFs with text can be read",
    "timeout": "The file took too long to read; please type the values",
}


def _money(value: Decimal) -> str:
    return f"{value:,.2f}"


class PoReadService:
    def __init__(self, store: Repository, config: Any):
        self.store = store
        self.config = config

    def read(self, offer_id: str, attachment: str) -> dict:
        offer = self.store.get("offers", offer_id) if ID_RE.match(offer_id) else None
        if not offer:
            raise ServiceError(404, "Not found")
        path = self.store.attachment_path(attachment)
        if not path:
            raise ServiceError(422, "Unknown attachment")
        try:
            with open(path, "rb") as handle:
                blob = handle.read(MAX_UPLOAD + 1)
        except OSError:
            raise ServiceError(422, "Unknown attachment") from None
        check_upload(attachment, blob, ACCEPTED)
        out: dict[str, Any] = {
            "po_number": None, "po_date": None, "total_net": None, "total_gross": None,
            "customer_matches": None, "total_matches": None, "ocr": False, "notes": [],
        }  # fmt: skip
        notes: list[str] = out["notes"]
        read = runner.read_file(path, self.config)
        out["ocr"] = read.engine == "ocr"
        if read.engine == "none" or not read.words:
            notes.append(_NOT_READ.get(read.error or "", "The file could not be read; please type the values"))
            return out
        po = porules.parse(read.words, offer.get("number"))
        out["po_number"], out["po_date"] = po.number, po.date
        if po.number is None:
            notes.append("No order number found")
        elif po.other_numbers:
            notes.append("Other possible order numbers: " + ", ".join(po.other_numbers[: porules.MAX_NOTE_VALUES]))
        if po.date is None:
            notes.append("No order date found")
        self._totals(offer, read, out)
        self._customer(offer, read.words, out)
        return out

    def _totals(self, offer: dict, read: Any, out: dict) -> None:
        x = docrules.parse(read, docrules.OwnIdentity())
        net, gross = x.net, x.gross
        out["total_net"] = None if net is None else str(net)
        out["total_gross"] = None if gross is None else str(gross)
        if net is None and gross is None:
            out["notes"].append("No total found")
            return
        doc = {**offer, "lines": [dict(ln) for ln in offer.get("lines") or [] if isinstance(ln, dict)]}
        mine = calc.doc_totals(doc, effective_settings(self.store.settings() or {}))
        my_net, my_gross = dec(mine["net"]), dec(mine["gross"])
        out["total_matches"] = (net is not None and net == my_net) or (gross is not None and gross == my_gross)
        if not out["total_matches"]:
            if gross is not None:
                found, expected = gross, my_gross
            else:
                assert net is not None
                found, expected = net, my_net
            out["notes"].append(f"Total {_money(found)} differs from the offer ({_money(expected)})")

    def _customer(self, offer: dict, words: list, out: dict) -> None:
        text = porules.full_text(words)
        cid = offer.get("customer_id")
        cust = (self.store.get("customers", cid) if cid and ID_RE.match(str(cid)) else None) or {}
        others = [
            (str(c.get("name") or ""), str(c.get("vat_id") or ""))
            for c in self.store.list("customers")
            if c.get("id") != cid
        ]
        own = str((self.store.settings() or {}).get("company_name") or "")
        out["customer_matches"] = porules.customer_match(text, cust.get("name"), cust.get("vat_id"), others, own)
        if out["customer_matches"] is False:
            out["notes"].append("The order seems to be addressed to another customer")
