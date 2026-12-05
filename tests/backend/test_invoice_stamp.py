"""Cancelled stamp on the invoice PDF (documents.render)."""

import re
import zlib

import pytest

from permita38.core import documents


def _text(pdf: bytes) -> str:
    out = b""
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", pdf, re.S):
        try:
            out += zlib.decompress(m.group(1).rstrip(b"\r\n"))
        except zlib.error:
            out += m.group(1)
    return out.decode("latin-1")


@pytest.mark.parametrize(
    ("lang", "stamp", "note"),
    [("de", "STORNIERT", "Diese Rechnung wurde storniert."), ("en", "CANCELLED", "This invoice was cancelled.")],
)
def test_cancelled_invoice_pdf_has_the_stamp_and_sent_has_not(boss_client, app, lang, stamp, note):
    c = boss_client
    cust = c.post("/api/customers", json={"name": "ACME GmbH", "rate": 100}).json()
    inv = c.post(
        "/api/invoices",
        json={
            "customer_id": cust["id"],
            "language": lang,
            "lines": [{"description": "Dev", "qty": 1, "unit": "h", "price": 100}],
        },
    ).json()
    store = app.state.services.store
    doc = store.get("invoices", inv["id"])
    sent = _text(documents.render(store, "invoice", {**doc, "status": "sent"}))
    cancelled = _text(documents.render(store, "invoice", {**doc, "status": "cancelled"}))
    assert stamp not in sent and note not in sent
    assert f"({stamp}) Tj" in cancelled and f"({note}) Tj" in cancelled
    assert "0.725 0.110 0.110 rg" in cancelled  # #b91c1c
