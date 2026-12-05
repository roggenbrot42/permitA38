"""PDF of order confirmations and the PO line on offers/invoices (documents.render)."""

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


def _setup(boss_client, app, lang):
    c = boss_client
    cust = c.post("/api/customers", json={"name": "ACME GmbH", "rate": 100}).json()
    line = {"description": "Dev", "qty": 2, "unit": "h", "price": 100}
    offer = c.post("/api/offers", json={"customer_id": cust["id"], "language": lang, "lines": [line]}).json()
    store = app.state.services.store
    base = store.get("offers", offer["id"])
    store.save("offers", {**base, "number": "A-2026-%04d" % len(store.list("offers")), "status": "sent"})
    doc = {
        **base,
        "offer_id": offer["id"],
        "number": "AB-2026-0001",
        "status": "sent",
        "po_number": "PO-4711",
        "po_date": "2026-03-05",
    }
    return store, doc


@pytest.mark.parametrize(
    ("lang", "title", "po", "intro"),
    [
        ("de", "Auftragsbestätigung AB-2026-0001", "Ihre Bestellung PO-4711 vom 05.03.2026", "Vielen Dank für Ihren"),
        ("en", "Order confirmation AB-2026-0001", "Your order PO-4711 of 2026-03-05", "Thank you for your order."),
    ],
)
def test_order_confirmation_pdf(boss_client, app, lang, title, po, intro):
    store, doc = _setup(boss_client, app, lang)
    off = store.get("offers", doc["offer_id"])
    ref = {"de": "Unser Angebot", "en": "Our offer"}[lang]
    txt = _text(documents.render(store, "order_confirmation", doc))
    assert f"({title}) Tj" in txt
    assert f"({po}) Tj" in txt
    assert f"({ref} {off['number']} " in txt
    assert intro in txt
    assert "ENTWURF" not in txt and "DRAFT" not in txt


def test_offer_and_invoice_print_po_line_only_when_set(boss_client, app):
    store, doc = _setup(boss_client, app, "de")
    for kind in ("offer", "invoice"):
        with_po = _text(documents.render(store, kind, {**doc, "number": "X-1"}))
        without = _text(documents.render(store, kind, {**doc, "number": "X-1", "po_number": ""}))
        assert "(Ihre Bestellung PO-4711 vom 05.03.2026) Tj" in with_po
        assert "Ihre Bestellung" not in without
    assert "Unser Angebot" not in _text(documents.render(store, "invoice", doc))


def test_order_confirmation_draft_and_cancelled(boss_client, app):
    store, doc = _setup(boss_client, app, "de")
    draft = _text(documents.render(store, "order_confirmation", {**doc, "number": "", "status": "draft"}))
    assert r"(Auftragsbestätigung \(ENTWURF\)) Tj" in draft
    sent = _text(documents.render(store, "order_confirmation", doc))
    assert "STORNIERT" not in sent
    canc = _text(documents.render(store, "order_confirmation", {**doc, "status": "cancelled"}))
    assert "(STORNIERT) Tj" in canc
    assert "(Diese Auftragsbestätigung wurde storniert.) Tj" in canc
    assert "0.725 0.110 0.110 rg" in canc
    en = _setup(boss_client, app, "en")[1]
    assert "(This order confirmation was cancelled.) Tj" in _text(
        documents.render(store, "order_confirmation", {**en, "status": "cancelled"})
    )
