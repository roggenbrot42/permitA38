"""POST /api/offers/{id}/order/read (docs/specs/order-confirmation.md, 3.7). All names and numbers are invented.

Oracle: the offer is 10 h x 100.00 = net 1000.00; VAT 19 % = 190.00; gross 1190.00."""

import pytest

from permita38.core.receipts import runner
from permita38.core.receipts.extraction import ReadResult

from .receipt_helpers import bill, read, receipt_pdf

CUSTOMER = {"name": "Beispiel Kunde GmbH", "vat_id": "DE111222333"}
OTHER = {"name": "Anderer Einkauf AG", "vat_id": "DE444555666"}


FILLER = "Beispielstrasse 1, 12345 Musterstadt - Lieferung gemaess Angebot"  # keeps the text above MIN_TEXT_CHARS


def pdf_of(rows: list[str]) -> bytes:
    """A text PDF. Short rows are padded: below ``pdfread.MIN_TEXT_CHARS`` the worker treats a PDF as a scan and
    needs OCR, which is not installed on the Windows CI runner (a real order has far more than 50 characters)."""
    rows = [*rows, FILLER]
    return receipt_pdf(lines=[(t, 60, 80 + 28 * i, 11) for i, t in enumerate(rows)])


@pytest.fixture
def setup(boss_client):
    c = boss_client
    cust = c.post("/api/customers", json=CUSTOMER).json()
    c.post("/api/customers", json=OTHER)
    offer = c.post(
        "/api/offers",
        json={
            "customer_id": cust["id"],
            "vat_rate": 19,
            "lines": [{"description": "Dev", "qty": 10, "unit": "h", "price": 100}],
        },
    ).json()
    offer = c.post(f"/api/offers/{offer['id']}/finalize").json()
    assert offer["number"]
    return c, offer


def upload(c, blob: bytes, name: str = "po.pdf") -> str:
    r = c.post("/api/attachments", files={"file": (name, blob, "application/pdf")})
    assert r.status_code in (200, 201), r.text
    return r.json()["name"]


def call(c, offer, attachment):
    return c.post(f"/api/offers/{offer['id']}/order/read", json={"po_attachment": attachment})


def test_german_po_is_read(setup):
    c, offer = setup
    rows = [
        "Beispiel Kunde GmbH",
        "Bestellung",
        "Bestellnummer: PO-2026-0815",
        "Bestelldatum: 31.03.2026",
        f"Ihr Angebot {offer['number']}",
        "Netto 1.000,00 EUR",
        "MwSt 19 % 190,00 EUR",
        "Gesamt 1.190,00 EUR",
    ]
    r = call(c, offer, upload(c, pdf_of(rows)))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["po_number"] == "PO-2026-0815"
    assert body["po_date"] == "2026-03-31"
    assert body["total_gross"] == "1190.00" and body["total_net"] == "1000.00"
    assert body["total_matches"] is True and body["customer_matches"] is True
    assert body["ocr"] is False and body["notes"] == []


def test_english_po_with_iso_date_and_own_offer_number_ignored(setup):
    c, offer = setup
    rows = [
        "Purchase order",
        f"PO number: {offer['number']}",  # our own offer number is never the PO number
        "Order no: 4500123456",
        "Order date: 2026-04-02",
        "Total 1,190.00 EUR",
    ]
    body = call(c, offer, upload(c, pdf_of(rows))).json()
    assert body["po_number"] == "4500123456"
    assert body["po_date"] == "2026-04-02"
    assert body["total_matches"] is True
    assert body["customer_matches"] is None


def test_several_candidates_first_wins_and_note_lists_others(setup):
    c, offer = setup
    rows = ["Bestellnummer: B-100", "Auftragsnummer: A-200", "Datum: 31. März 2026"]
    body = call(c, offer, upload(c, pdf_of(rows))).json()
    assert body["po_number"] == "B-100"
    assert body["po_date"] == "2026-03-31"
    assert "Other possible order numbers: A-200" in body["notes"]


def test_total_mismatch_and_other_customer(setup):
    c, offer = setup
    rows = ["Anderer Einkauf AG", "Bestellnummer: X-1", "Gesamt 1.309,00 EUR"]
    body = call(c, offer, upload(c, pdf_of(rows))).json()
    assert body["total_gross"] == "1309.00"
    assert body["total_matches"] is False
    assert body["customer_matches"] is False
    assert "Total 1,309.00 differs from the offer (1,190.00)" in body["notes"]
    assert "No order date found" in body["notes"]


def test_customer_matched_by_vat_id(setup):
    c, offer = setup
    body = call(c, offer, upload(c, pdf_of(["Bestellnummer: 77", "USt-IdNr DE111222333"]))).json()
    assert body["customer_matches"] is True and body["total_matches"] is None


def test_no_number_found(setup):
    c, offer = setup
    body = call(c, offer, upload(c, pdf_of(["Hello", "Gesamt 5,00 EUR"]))).json()
    assert body["po_number"] is None and "No order number found" in body["notes"]


def test_textless_pdf_without_ocr_gives_a_note(setup, monkeypatch):
    c, offer = setup
    monkeypatch.setattr(runner, "read_file", lambda path, config: ReadResult(engine="none", error="ocr_unavailable"))
    r = call(c, offer, upload(c, pdf_of(["x"])))
    assert r.status_code == 200
    body = r.json()
    assert body["po_number"] is None and body["po_date"] is None and body["ocr"] is False
    assert body["notes"] == ["Text recognition is not installed; only PDFs with text can be read"]


def test_ocr_path_is_mocked_at_read_file(setup, monkeypatch):
    c, offer = setup
    words = read(bill(["Bestell-Nr. 9981/A", "Bestelldatum 05.04.2026", "Gesamt 1.190,00"]), engine="ocr")
    monkeypatch.setattr(runner, "read_file", lambda path, config: words)
    body = call(c, offer, upload(c, pdf_of(["x"]))).json()
    assert body["ocr"] is True and body["po_number"] == "9981/A" and body["po_date"] == "2026-04-05"


def test_unreadable_file_is_200_with_nulls(setup, monkeypatch):
    c, offer = setup
    monkeypatch.setattr(runner, "read_file", lambda path, config: ReadResult(engine="none", error="timeout"))
    r = call(c, offer, upload(c, pdf_of(["x"])))
    assert r.status_code == 200
    assert r.json()["po_number"] is None and len(r.json()["notes"]) == 1


def test_non_image_upload_is_refused(setup, app):
    c, offer = setup
    store = app.state.services.store
    name = store.save_attachment("po.txt", b"hello")
    assert call(c, offer, name).status_code == 415


def test_errors(setup):
    c, offer = setup
    assert call(c, offer, "aaaaaaaa.pdf").status_code == 422
    assert c.post("/api/offers/" + "0" * 12 + "/order/read", json={"po_attachment": "aaaaaaaa.pdf"}).status_code == 404
    assert c.post(f"/api/offers/{offer['id']}/order/read", json={}).status_code == 422
    assert c.post(f"/api/offers/{offer['id']}/order/read", json={"po_attachment": "../x"}).status_code == 422


def test_net_only_total_matches(setup):
    c, offer = setup
    body = call(c, offer, upload(c, pdf_of(["Bestellnummer: N-1", "Netto 1.000,00 EUR"]))).json()
    assert body["total_net"] == "1000.00" and body["total_gross"] is None
    assert body["total_matches"] is True
    assert not any(n.startswith("Total ") for n in body["notes"])


def test_gross_only_total_matches(setup):
    c, offer = setup
    body = call(c, offer, upload(c, pdf_of(["Bestellnummer: G-1", "Gesamt 1.190,00 EUR"]))).json()
    assert body["total_gross"] == "1190.00" and body["total_net"] is None
    assert body["total_matches"] is True


def test_total_is_compared_to_the_cent(setup):
    c, offer = setup
    body = call(c, offer, upload(c, pdf_of(["Bestellnummer: C-1", "Gesamt 1.190,01 EUR"]))).json()
    assert body["total_matches"] is False
    assert "Total 1,190.01 differs from the offer (1,190.00)" in body["notes"]


def test_customer_mismatch_note_text(setup):
    c, offer = setup
    body = call(c, offer, upload(c, pdf_of(["Anderer Einkauf AG", "Bestellnummer: M-1"]))).json()
    assert body["customer_matches"] is False
    assert "The order seems to be addressed to another customer" in body["notes"]


def test_customer_name_matches_on_word_boundaries_case_insensitively(setup):
    c, offer = setup
    body = call(c, offer, upload(c, pdf_of(["BEISPIEL KUNDE GMBH", "Bestellnummer: W-1"]))).json()
    assert body["customer_matches"] is True
    # a longer word that merely contains the other customer's name is no match
    body = call(c, offer, upload(c, pdf_of(["Anderer Einkauf AGX", "Bestellnummer: W-2"]))).json()
    assert body["customer_matches"] is None


def test_short_other_name_and_own_company_name_are_no_candidates(setup):
    c, offer = setup
    c.post("/api/customers", json={"name": "Abc"})  # fewer than 5 characters
    c.post("/api/customers", json={"name": "Musterfirma"})  # part of our own company name
    s = c.get("/api/settings").json()
    s["company_name"] = "Musterfirma Software GmbH"
    assert c.put("/api/settings", json=s).status_code == 200
    body = call(c, offer, upload(c, pdf_of(["Abc", "Musterfirma Software GmbH", "Bestellnummer: S-1"]))).json()
    assert body["customer_matches"] is None


def test_own_offer_number_only_candidate(setup):
    c, offer = setup
    body = call(c, offer, upload(c, pdf_of([f"Bestellnummer: {offer['number']}", "Datum: 31.03.2026"]))).json()
    assert body["po_number"] is None
    assert "No order number found" in body["notes"]
    assert not any(n.startswith("Other possible order numbers") for n in body["notes"])


def test_own_offer_number_is_not_listed_among_others(setup):
    c, offer = setup
    rows = [f"Bestellnummer: {offer['number']}", "PO: 4711"]
    body = call(c, offer, upload(c, pdf_of(rows))).json()
    assert body["po_number"] == "4711"
    assert not any(n.startswith("Other possible order numbers") for n in body["notes"])


@pytest.mark.parametrize(
    ("row", "number"),
    [("PO 4711", "4711"), ("PO: 4711", "4711"), ("P.O. 4711", "4711"), ("Bestellung 4711", "4711")],
)
def test_po_labels(setup, row, number):
    c, offer = setup
    body = call(c, offer, upload(c, pdf_of([row]))).json()
    assert body["po_number"] == number


def test_date_label(setup):
    c, offer = setup
    body = call(c, offer, upload(c, pdf_of(["Bestellnummer: D-1", "Date: 2026-05-06"]))).json()
    assert body["po_date"] == "2026-05-06"


@pytest.mark.parametrize(
    "row",
    ["Angebot vom 01.05.2026", "Lieferdatum: 01.05.2026", "Rechnung fällig 01.05.2026", "Lieferdatum 01.05.2026"],
)
def test_other_dates_are_not_the_order_date(setup, row):
    c, offer = setup
    body = call(c, offer, upload(c, pdf_of(["Bestellnummer: D-2", row]))).json()
    assert body["po_date"] is None
    assert "No order date found" in body["notes"]


def test_nothing_is_stored(setup):
    c, offer = setup
    call(c, offer, upload(c, pdf_of(["Bestellnummer: 5"])))
    assert "po_number" not in c.get(f"/api/offers/{offer['id']}").json()
