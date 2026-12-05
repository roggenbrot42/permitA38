"""check-db warns about finalized, not sent invoices past their VAT month (docs/specs/alpha9-fixes.md G)."""

from datetime import date

import pytest

from permita38.core.repository.sqlite import SQLiteRepository
from permita38.core.service import integrity
from permita38.core.service.integrity import IntegrityService

TODAY = date(2026, 11, 30)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(integrity, "_today", lambda: TODAY)
    repo = SQLiteRepository(tmp_path / "data")
    repo.startup()
    repo.save("users", {"id": "boss01", "username": "boss", "name": "Demo Boss", "role": "boss"})
    repo.save("customers", {"id": "cust01", "name": "Demo Client"})
    yield repo
    repo.close()


def inv(store, rid, day, status="final"):
    store.save(
        "invoices",
        {"id": rid, "customer_id": "cust01", "status": status, "date": day, "number": "R-" + rid, "lines": []},
    )


def run(store):
    return [(f.id, f.severity, f.message) for f in IntegrityService(store).run(["invoice.final_past_period"])]


def test_last_month_warns_this_month_does_not(store):
    inv(store, "inva01", "2026-10-31")
    inv(store, "invb01", "2026-11-01")
    inv(store, "invc01", "2026-11-30")
    got = run(store)
    assert [g[:2] for g in got] == [("inva01", "warning")]
    assert "R-inva01" in got[0][2] and "2026-10-31" in got[0][2] and "year end" not in got[0][2]


def test_earlier_year_mentions_year_end(store):
    inv(store, "inva01", "2025-12-31")
    got = run(store)
    assert got[0][1] == "warning" and "past the year end" in got[0][2]


def test_other_statuses_are_not_flagged(store):
    for i, st in enumerate(("sent", "paid", "cancelled")):
        inv(store, f"invx0{i}", "2026-01-15", status=st)
    assert run(store) == []


def test_warning_is_not_an_error(store):
    inv(store, "inva01", "2026-01-15")
    assert {f.severity for f in IntegrityService(store).run()} <= {"warning", "info"}
