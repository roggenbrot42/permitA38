"""Invoice numbers and dates rise together (docs/specs/alpha9-fixes.md N). Fake data, pattern RE-{year}-{n:04d}."""

from datetime import date

import pytest

from permita38.core.errors import ServiceError
from permita38.core.repository.sqlite import SQLiteRepository
from permita38.core.service.integrity import IntegrityService
from permita38.core.service.numbering import NumberingService
from permita38.core.service.records import RecordService
from permita38.core.service.sales import SalesService

TODAY = date(2026, 6, 15)


@pytest.fixture
def store(tmp_path):
    repo = SQLiteRepository(tmp_path / "data")
    repo.startup()
    repo.save("users", {"id": "boss01", "username": "boss", "name": "Demo Boss", "role": "boss"})
    repo.save("customers", {"id": "cust01", "name": "Demo Client"})
    yield repo
    repo.close()


@pytest.fixture
def sales(store):
    numbering = NumberingService(store, clock=lambda: TODAY)
    return SalesService(store, RecordService(store), numbering=numbering)


def put(store, rid, day, number=None, status="sent", **kw):
    doc = {
        "id": rid,
        "customer_id": "cust01",
        "status": status,
        "date": day,
        "lines": [{"description": "Work", "qty": 1, "price": 100}],
        **kw,
    }
    if number:
        doc["number"] = number
    return store.save("invoices", doc)


def draft(store, rid, day):
    return put(store, rid, day, status="draft")


def put_date(store, rid, day):
    """The PUT path: RecordService.prepare_document with the stored invoice as old."""
    old = store.get("invoices", rid)
    new = {**old, "date": day}
    return RecordService(store).prepare_document(new, old, "invoices")


def test_finalize_before_last_invoice_is_refused_and_number_given_back(store, sales):
    put(store, "inv001", "2026-05-10", "RE-2026-0001")
    draft(store, "drf001", "2026-05-09")
    with pytest.raises(ServiceError) as e:
        sales.finalize("invoices", "drf001")
    assert e.value.status == 409 and e.value.body["code"] == "numbering.date_order"
    assert (
        e.value.message
        == "The invoice date 2026-05-09 is before RE-2026-0001 (2026-05-10); date it 2026-05-10 or later."
    )
    assert store.get("invoices", "drf001").get("number") is None
    # the counter is unchanged: a good date gets the same number
    store.save("invoices", {**store.get("invoices", "drf001"), "date": "2026-05-11"})
    assert sales.finalize("invoices", "drf001")["number"] == "RE-2026-0002"


def test_finalize_on_equal_date_is_ok(store, sales):
    put(store, "inv001", "2026-05-10", "RE-2026-0001")
    draft(store, "drf001", "2026-05-10")
    assert sales.finalize("invoices", "drf001")["number"] == "RE-2026-0002"


def test_put_moving_between_neighbours(store):
    put(store, "inv001", "2026-05-01", "RE-2026-0001")
    put(store, "inv002", "2026-05-10", "RE-2026-0002")
    put(store, "inv003", "2026-05-20", "RE-2026-0003")
    with pytest.raises(ServiceError) as e:
        put_date(store, "inv002", "2026-04-30")
    assert e.value.status == 409 and e.value.body["code"] == "numbering.date_order"
    assert e.value.message == "RE-2026-0002 must not be dated before RE-2026-0001 (2026-05-01)."
    with pytest.raises(ServiceError) as e:
        put_date(store, "inv002", "2026-05-21")
    assert e.value.message == "RE-2026-0002 must not be dated after RE-2026-0003 (2026-05-20)."
    # within the bounds, including equal dates at both ends
    assert put_date(store, "inv002", "2026-05-01")["date"] == "2026-05-01"
    assert put_date(store, "inv002", "2026-05-20")["date"] == "2026-05-20"
    assert put_date(store, "inv002", "2026-05-15")["date"] == "2026-05-15"


def test_cancelled_invoice_is_a_neighbour(store):
    put(store, "inv001", "2026-05-10", "RE-2026-0001", status="cancelled")
    put(store, "inv002", "2026-05-12", "RE-2026-0002")
    with pytest.raises(ServiceError) as e:
        put_date(store, "inv002", "2026-05-09")
    assert e.value.body["code"] == "numbering.date_order" and "RE-2026-0001 (2026-05-10)" in e.value.message


def test_number_of_another_format_is_ignored(store):
    put(store, "inv001", "2026-05-20", "OLD/77")
    put(store, "inv002", "2026-05-10", "RE-2026-0002")
    assert put_date(store, "inv002", "2026-05-01")["date"] == "2026-05-01"
    assert NumberingService(store).date_order_violation("invoices", "OLD/77", date(2026, 1, 1)) is None


def test_offers_are_not_checked(store):
    assert NumberingService(store).date_order_violation("offers", "RE-2026-0002", date(2000, 1, 1)) is None


def test_reset_never_spans_years(store):
    st = store.settings()
    store.save_settings({**st, "invoice_pattern": "RE-{n:04d}", "invoice_reset": "never"})
    put(store, "inv001", "2025-12-20", "RE-0001")
    put(store, "inv002", "2026-02-01", "RE-0002")
    with pytest.raises(ServiceError) as e:
        put_date(store, "inv002", "2025-12-19")
    assert "RE-0001 (2025-12-20)" in e.value.message
    # yearly reset: another year is another sequence
    store.save_settings({**st, "invoice_pattern": "RE-{year}-{n:04d}", "invoice_reset": "yearly"})
    put(store, "inv003", "2025-12-20", "RE-2025-0009")
    put(store, "inv004", "2026-02-01", "RE-2026-0001")
    assert put_date(store, "inv004", "2026-01-01")["date"] == "2026-01-01"


def test_backwards_numbering_change_names_the_real_bound(store, sales):
    # taken: 1, 2, 4, 5; next=1 -> the first free candidate is 0003, bound by the date of 0004
    for i, day in ((1, "01"), (2, "02"), (4, "04"), (5, "05")):
        put(store, f"inv00{i}", f"2026-05-{day}", f"RE-2026-000{i}")
    codes = {w["code"]: w["message"] for w in sales.numbering.check("invoice", next_number=1)["warnings"]}
    assert set(codes) == {"backwards", "duplicate", "date_order"}
    assert codes["date_order"] == (
        "Number RE-2026-0003 and the following ones can only be used for invoices dated on or before "
        "2026-05-04 (RE-2026-0004)."
    )
    # next=5: the candidate is 0006, no used number above it
    assert "date_order" not in {w["code"] for w in sales.numbering.check("invoice", next_number=5)["warnings"]}
    assert "date_order" not in {w["code"] for w in sales.numbering.check("invoice", next_number=6)["warnings"]}


def test_integrity_reports_inverted_pair_as_warning(store):
    put(store, "inv001", "2026-05-10", "RE-2026-0001")
    put(store, "inv002", "2026-05-01", "RE-2026-0002")
    put(store, "inv003", "2026-05-20", "RE-2026-0003")
    got = [f for f in IntegrityService(store).run(["numbering.date_order"])]
    assert [(f.severity, f.collection, f.id, f.field) for f in got] == [
        ("warning", "invoices", "inv001", "date"),
        ("warning", "invoices", "inv002", "date"),
    ]
    assert got[0].message == "RE-2026-0001 is dated 2026-05-10, after RE-2026-0002 (2026-05-01)"
    assert got[1].message == "RE-2026-0002 is dated 2026-05-01, before RE-2026-0001 (2026-05-10)"


def test_integrity_clean_when_ordered(store):
    put(store, "inv001", "2026-05-10", "RE-2026-0001")
    put(store, "inv002", "2026-05-10", "RE-2026-0002")
    assert IntegrityService(store).run(["numbering.date_order"]) == []


def test_date_order_violation_is_none_when_the_stored_pattern_is_invalid(store):
    numbering = NumberingService(store, clock=lambda: TODAY)
    store.save_settings({**store.settings(), "invoice_pattern": "RE-{bogus}"})
    assert numbering.date_order_violation("invoices", "RE-2026-0001", date(2026, 1, 1)) is None


def test_equal_numbers_in_one_series_the_earliest_successor_bounds(store):
    # X2026-0003 and X2026-3 are the same sequence number 3 of one series; the earliest date is the upper bound
    st = store.settings()
    store.save_settings({**st, "invoice_pattern": "X{year}-{n:04d}", "invoice_reset": "never"})
    put(store, "inv001", "2026-05-01", "X2026-0001")
    put(store, "inv003", "2026-05-20", "X2026-0003")
    put(store, "inv00b", "2026-05-12", "X2026-3")
    with pytest.raises(ServiceError) as e:
        put_date(store, "inv001", "2026-05-15")
    assert e.value.body["bound_number"] == "X2026-3" and e.value.body["bound_date"] == "2026-05-12"
    assert put_date(store, "inv001", "2026-05-12")["date"] == "2026-05-12"


def test_series_without_date_tokens_spans_the_reset(store):
    numbering = NumberingService(store, clock=lambda: TODAY)
    st = store.settings()
    store.save_settings({**st, "invoice_pattern": "RE-{n:04d}", "invoice_reset": "yearly"})
    put(store, "inv001", "2025-12-20", "RE-0001")
    put(store, "inv002", "2026-02-01", "RE-0002")
    err = numbering.date_order_error("invoices", "RE-0002", date(2025, 12, 19), "inv002")
    assert err is not None and err.body["bound_number"] == "RE-0001"
    store.save_settings({**st, "invoice_pattern": "RE-{year}-{n:04d}", "invoice_reset": "monthly"})
    put(store, "inv003", "2026-05-10", "RE-2026-0001")
    put(store, "inv004", "2026-06-10", "RE-2026-0002")
    err = numbering.date_order_error("invoices", "RE-2026-0002", date(2026, 5, 9), "inv004")
    assert err is not None and err.body["side"] == "before" and err.body["bound_number"] == "RE-2026-0001"


def test_no_false_positive_after_reset_change(store):
    store.save_settings({**store.settings(), "invoice_pattern": "RE-{year}-{n:04d}", "invoice_reset": "never"})
    put(store, "inv001", "2025-12-20", "RE-2025-0009")
    put(store, "inv002", "2026-01-05", "RE-2026-0001")
    assert IntegrityService(store).run(["numbering.date_order"]) == []
    assert put_date(store, "inv002", "2026-01-01")["date"] == "2026-01-01"


def test_existing_inversion_blocks_a_new_finalize(store, sales):
    put(store, "inv001", "2026-05-10", "RE-2026-0001")
    put(store, "inv002", "2026-05-01", "RE-2026-0002")
    draft(store, "drf001", "2026-05-05")
    with pytest.raises(ServiceError) as e:
        sales.finalize("invoices", "drf001")
    assert e.value.body["bound_number"] == "RE-2026-0001" and e.value.body["bound_date"] == "2026-05-10"
    assert store.get("invoices", "drf001").get("number") is None


def test_improving_edit_of_an_existing_inversion_is_allowed(store):
    put(store, "inv001", "2026-05-10", "RE-2026-0001")
    put(store, "inv002", "2026-05-01", "RE-2026-0002")
    put(store, "inv003", "2026-05-20", "RE-2026-0003")
    assert put_date(store, "inv002", "2026-05-05")["date"] == "2026-05-05"  # still before 0001, but closer
    with pytest.raises(ServiceError) as e:
        put_date(store, "inv002", "2026-04-20")  # further away
    assert e.value.body["side"] == "before"
    assert put_date(store, "inv002", "2026-05-12")["date"] == "2026-05-12"


def test_409_body_fields_for_both_sides(store, sales):
    put(store, "inv001", "2026-05-10", "RE-2026-0001")
    put(store, "inv002", "2026-05-20", "RE-2026-0002")
    draft(store, "drf001", "2026-05-09")
    with pytest.raises(ServiceError) as e:
        sales.finalize("invoices", "drf001")
    assert e.value.status == 409
    assert e.value.body == {
        "code": "numbering.date_order",
        "side": "before",
        "bound_number": "RE-2026-0002",  # the latest date below number 3
        "bound_date": "2026-05-20",
        "suggested_date": "2026-06-15",  # max(bound date, today)
    }
    with pytest.raises(ServiceError) as e:
        put_date(store, "inv001", "2026-05-21")
    assert e.value.body == {
        "code": "numbering.date_order",
        "side": "after",
        "bound_number": "RE-2026-0002",
        "bound_date": "2026-05-20",
    }


def test_series_key_masks_the_sequence_digits_and_handles_spaces():
    from permita38.core.numbering import parse_pattern

    pat = parse_pattern("RE {year} {n:04d}")
    assert pat.series_key("RE 2026 0007") == pat.series_key("RE 2026 0012") == "RE 2026 #"
    assert pat.series_key("OLD/77") is None


def test_integrity_with_a_broken_offer_pattern(store):
    store.save_settings({**store.settings(), "offer_pattern": "AN-{bogus}"})
    put(store, "inv001", "2026-05-10", "RE-2026-0001")
    put(store, "inv002", "2026-05-01", "RE-2026-0002")
    got = IntegrityService(store).run(["numbering.date_order"])
    assert [f.id for f in got] == ["inv001", "inv002"]
