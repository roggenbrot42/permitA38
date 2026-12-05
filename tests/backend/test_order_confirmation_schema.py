"""Schema, migration and models of the order confirmation (docs/specs/order-confirmation.md 1.1, 1.2). Invented data."""

import pytest
from pydantic import ValidationError

from permita38.core import models
from permita38.core.repository import TABLES, ConstraintViolation
from permita38.core.repository.schema import GUARDS
from permita38.core.repository.sqlite import SQLiteRepository

PO = ("po_number", "po_date", "po_attachment")


@pytest.fixture
def repo(tmp_path):
    r = SQLiteRepository(tmp_path / "data")
    r.startup()
    yield r
    r.close()


def test_po_columns_on_all_three_document_tables():
    for t in ("offers", "invoices", "order_confirmations"):
        assert set(PO) <= set(TABLES[t].column_names), t
    assert TABLES["order_confirmations"].column_names == TABLES["offers"].column_names
    assert {"intro_order_confirmation", "outro_order_confirmation"} <= set(TABLES["templates"].column_names)


def test_migrated_database_has_the_columns(repo):
    for t in ("offers", "invoices", "order_confirmations"):
        cols = {r[1] for r in repo.conn.execute(f'PRAGMA table_info("{t}")')}
        assert set(PO) <= cols, t


def test_guard_set_of_the_new_table():
    names = {g.name for g in GUARDS if g.table == "order_confirmations"}
    assert "guard_order_confirmations_number_unique" in names
    assert "guard_order_confirmations_po_date_date" in names
    assert "guard_order_confirmations_service_order" in names
    assert "guard_order_confirmations_po_attachment_implies" in names
    refs = {(g.columns[0], g.target) for g in GUARDS if g.table == "order_confirmations" and g.kind == "reference"}
    assert refs == {("offer_id", "offers"), ("customer_id", "customers"), ("project_id", "projects")}
    for t in ("offers", "invoices"):
        assert f"guard_{t}_po_date_date" in {g.name for g in GUARDS}
        assert f"guard_{t}_po_attachment_implies" in {g.name for g in GUARDS}


@pytest.mark.parametrize("table", ["offers", "invoices", "order_confirmations"])
def test_po_guards_refuse_bad_dates_and_orphan_attachments(repo, table):
    ok = repo.save(table, {"po_number": "PO-1", "po_date": "2026-03-02", "po_attachment": "a" * 32})
    assert ok["po_number"] == "PO-1"
    with pytest.raises(ConstraintViolation) as e:
        repo.save(table, {"po_number": "PO-1", "po_date": "2.3.2026"})
    assert e.value.code == "format.date"
    with pytest.raises(ConstraintViolation) as e:
        repo.save(table, {"po_attachment": "a" * 32})
    assert e.value.code == "state.implies:guard_%s_po_attachment_implies" % table
    repo.save(table, {"po_number": "PO-2"})  # a number alone is fine


def test_order_confirmation_number_is_unique_and_references_are_checked(repo):
    repo.save("order_confirmations", {"number": "AB-2026-0001"})
    with pytest.raises(ConstraintViolation) as e:
        repo.save("order_confirmations", {"number": "AB-2026-0001"})
    assert e.value.code == "numbering.duplicate"
    repo.save("offers", {"number": "AB-2026-0001"})  # numbers are unique per table
    for col in ("offer_id", "customer_id", "project_id"):
        with pytest.raises(ConstraintViolation) as e:
            repo.save("order_confirmations", {col: "ghost"})
        assert e.value.code == "ref.dangling", col
    with pytest.raises(ConstraintViolation) as e:
        repo.save("order_confirmations", {"service_from": "2026-05-02", "service_to": "2026-05-01"})
    assert e.value.code == "state.period_reversed"


def test_models_and_collection_map():
    assert models.RECORD_MODELS["order_confirmations"] == (models.Document, models.DocumentIn)
    doc = models.DocumentIn(po_number="PO-1", po_date="2026-03-02", po_attachment="abc123def456.pdf")
    assert (doc.po_number, doc.po_date, doc.po_attachment) == ("PO-1", "2026-03-02", "abc123def456.pdf")
    assert models.DocumentIn().po_number is None
    assert models.DocumentIn(po_date="", po_attachment="").po_date is None
    assert set(PO) <= set(models.Document.model_fields)
    for bad in ({"po_date": "2.3.2026"}, {"po_number": "x" * 201}, {"po_attachment": "../etc/passwd"}):
        with pytest.raises(ValidationError):
            models.DocumentIn(**bad)


def test_template_fields():
    t = models.TemplateIn(name="Demo", intro_order_confirmation="Thanks", outro_order_confirmation="Bye")
    assert t.intro_order_confirmation == "Thanks"
    with pytest.raises(ValidationError):
        models.TemplateIn(name="Demo", intro_order_confirmation="x" * 100000)
    assert {"intro_order_confirmation", "outro_order_confirmation"} <= set(models.Template.model_fields)
