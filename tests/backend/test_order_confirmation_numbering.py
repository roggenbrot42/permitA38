"""Numbering of order confirmations: own counter (AB-), never the shared group, guarded through /api/numbering."""

from datetime import date

import pytest

from permita38.core.repository.sqlite import SQLiteRepository
from permita38.core.service.numbering import NumberingService


@pytest.fixture
def store(tmp_path):
    repo = SQLiteRepository(tmp_path / "data")
    repo.startup()
    yield repo
    repo.close()


def alloc(svc, coll, day):
    with svc.store.transaction():
        return svc.allocate(coll, day)


def test_defaults_and_gapless_counter(store):
    svc = NumberingService(store, clock=lambda: date(2026, 5, 5))
    cfg = svc.config("order_confirmation")
    assert (cfg.coll, cfg.pattern, cfg.reset, cfg.shared) == (
        "order_confirmations",
        "AB-{year}-{n:04d}",
        "yearly",
        False,
    )
    assert svc.preview("order_confirmation", 2) == ["AB-2026-0001", "AB-2026-0002"]
    assert alloc(svc, "order_confirmations", date(2026, 5, 5)) == "AB-2026-0001"
    assert alloc(svc, "order_confirmations", date(2026, 5, 6)) == "AB-2026-0002"
    assert alloc(svc, "order_confirmations", date(2027, 1, 2)) == "AB-2027-0001"  # yearly reset


def test_shared_flag_never_applies_to_order_confirmations(store):
    store.save_settings({**store.settings(), "numbering_shared": True, "offer_pattern": "RE-{year}-{n:04d}"})
    svc = NumberingService(store, clock=lambda: date(2026, 5, 5))
    assert svc.config("order_confirmation").shared is False
    assert svc.config("offer").shared is True
    assert alloc(svc, "offers", date(2026, 5, 5)) == "RE-2026-0001"
    assert alloc(svc, "invoices", date(2026, 5, 5)) == "RE-2026-0002"
    assert alloc(svc, "order_confirmations", date(2026, 5, 5)) == "AB-2026-0001"
    # the shared group's status does not see order confirmations
    store.save("order_confirmations", dict(number="AB-2026-0007", date="2026-05-05", status="final"))
    assert svc.status("offer")["highest_in_period"] == 0  # RE- numbers only come from the counter, not documents


def test_date_order_rule_is_invoices_only(store):
    svc = NumberingService(store, clock=lambda: date(2026, 5, 5))
    store.save("order_confirmations", dict(number="AB-2026-0002", date="2026-05-10", status="final"))
    assert svc.date_order_violation("order_confirmations", "AB-2026-0001", date(2026, 5, 20)) is None


def test_seed_from_existing_order_confirmations(store):
    store.save("order_confirmations", dict(number="AB-2026-0004", date="2026-03-01", status="final"))
    svc = NumberingService(store, clock=lambda: date(2026, 5, 5))
    assert svc.preview("order_confirmation", 1) == ["AB-2026-0005"]


def test_api_status_preview_update_and_log(boss_client):
    r = boss_client.get("/api/numbering/status", params={"type": "order_confirmation"})
    assert r.status_code == 200
    body = r.json()
    assert (body["pattern"], body["reset"], body["shared"]) == ("AB-{year}-{n:04d}", "yearly", False)
    assert boss_client.get("/api/numbering/preview", params={"type": "order_confirmation"}).status_code == 200
    r = boss_client.put(
        "/api/numbering",
        json={"type": "order_confirmation", "pattern": "AB{n:03d}", "reset": "never", "confirm": True},
    )
    assert r.status_code == 200, r.text
    st = boss_client.get("/api/numbering/status", params={"type": "order_confirmation"}).json()
    assert (st["pattern"], st["reset"]) == ("AB{n:03d}", "never")
    assert st["next"][0] == "AB001"
    # the other types are untouched
    assert boss_client.get("/api/numbering/status", params={"type": "invoice"}).json()["pattern"] == "RE-{year}-{n:04d}"
    log = boss_client.get("/api/numbering/log", params={"type": "order_confirmation"}).json()
    assert log and all(row["doc_type"] == "order_confirmations" for row in log)
    assert boss_client.get("/api/numbering/status", params={"type": "bogus"}).status_code == 422


def test_settings_put_refuses_the_keys(boss_client):
    for key, value in (("order_confirmation_pattern", "XX-{n}"), ("order_confirmation_reset", "never")):
        r = boss_client.put("/api/settings", json={key: value})
        assert r.status_code == 400, (key, r.text)
        assert "/api/numbering" in r.text
    got = boss_client.get("/api/settings").json()
    assert got["order_confirmation_pattern"] == "AB-{year}-{n:04d}"
    assert got["order_confirmation_reset"] == "yearly"
    assert boss_client.put("/api/settings", json=got).status_code == 200  # unchanged round trip still works
