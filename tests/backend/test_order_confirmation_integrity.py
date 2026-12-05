"""check-db and the repository importer know order confirmations (docs/specs/order-confirmation.md 1.2, 1.3)."""

import json

import pytest

from permita38.core.repository.importer import RESTORE_SUSPENDED, ImportRefused, import_json
from permita38.core.repository.sqlite import SQLiteRepository
from permita38.core.service.integrity import IntegrityService


@pytest.fixture
def store(tmp_path):
    repo = SQLiteRepository(tmp_path / "data")
    repo.startup()
    repo.save("customers", {"id": "cust01", "name": "Demo Client"})
    yield repo
    repo.close()


def oc(rid, **kw):
    return {"id": rid, "customer_id": "cust01", "status": "draft", "date": "2026-03-01", **kw}


def found(store, prefix):
    out = [(f.code, f.collection, f.id, f.field) for f in IntegrityService(store).run([prefix])]
    return sorted(out, key=lambda t: tuple(x or "" for x in t))


def test_final_order_confirmation_without_number(store):
    store.save("order_confirmations", oc("oc0001", status="sent"))
    store.save("order_confirmations", oc("oc0002", status="final", number="AB-2026-0001"))
    assert found(store, "numbering.") == [("numbering.final_without_number", "order_confirmations", "oc0001", "number")]


def test_order_confirmation_numbers_do_not_clash_with_invoice_numbers(store):
    # own counter: the same number in another collection is no duplicate, even when numbering is shared
    store.save_settings({"numbering_shared": True})
    inv = {"id": "inv001", "customer_id": "cust01", "status": "sent", "date": "2026-03-01", "number": "X-1"}
    store.save("invoices", inv)
    store.save("order_confirmations", oc("oc0001", status="sent", number="X-1"))
    assert found(store, "numbering.duplicate") == []


def test_dangling_references(store):
    with store.transaction(), store.guards_suspended(RESTORE_SUSPENDED):  # the guards refuse it otherwise
        store.save("order_confirmations", oc("oc0001", offer_id="gone01"))
    assert ("ref.dangling", "order_confirmations", "oc0001", "offer_id") in found(store, "ref.")


def test_po_attachment_used_and_missing(store):
    name = store.save_attachment("po.pdf", b"%PDF-1.4 fake")
    store.save("order_confirmations", oc("oc0001", po_number="PO-1", po_attachment=name))
    offer = {"id": "off001", "customer_id": "cust01", "status": "draft", "date": "2026-03-01"}
    store.save("offers", {**offer, "po_number": "PO-2", "po_attachment": "missing1.pdf"})
    store.save("order_confirmations", oc("oc0002", original_pdf="missing2.pdf"))
    assert found(store, "file.") == [
        ("file.missing", "offers", "off001", "po_attachment"),
        ("file.missing", "order_confirmations", "oc0002", "original_pdf"),
    ]


def test_invoice_only_rules_skip_order_confirmations(store):
    store.save("order_confirmations", oc("oc0001", status="sent", number="AB-2026-0002", date="2026-03-01"))
    store.save("order_confirmations", oc("oc0002", status="sent", number="AB-2026-0001", date="2026-03-05"))
    assert found(store, "numbering.date_order") == []


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf-8")


def test_importer_refuses_duplicate_order_confirmation_numbers(store, tmp_path):
    old = tmp_path / "old"
    write(old / "order_confirmations" / "oc0000000001.json", oc("oc0000000001", number="AB-2026-0001"))
    write(old / "order_confirmations" / "oc0000000002.json", oc("oc0000000002", number="AB-2026-0001"))
    with pytest.raises(ImportRefused) as e:
        import_json(store, old)
    assert e.value.code == "numbering.duplicate"
    assert store.list("order_confirmations") == []


def test_importer_imports_order_confirmations_with_project(store, tmp_path):
    old = tmp_path / "old"
    write(old / "projects" / "proj00000001.json", {"id": "proj00000001", "name": "Demo", "customer_id": "cust01"})
    write(old / "order_confirmations" / "oc0000000001.json", oc("oc0000000001", number="", project_id="proj00000001"))
    import_json(store, old)
    rec = store.get("order_confirmations", "oc0000000001")
    assert rec["project_id"] == "proj00000001" and not rec.get("number")


def test_check_db_is_clean_on_a_realistic_demo_data_set(boss_client, app):
    """Offers with PO, an order confirmation (draft and sent), a contract and invoices, all made through the API."""
    c = boss_client
    cust = c.post("/api/customers", json={"name": "Alpha Demo", "rate": 80}).json()
    proj = c.post("/api/projects", json={"name": "Relaunch", "customer_id": cust["id"], "kind": "customer"}).json()
    att = c.post("/api/attachments", files={"file": ("po.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")}).json()["name"]
    lines = [{"description": "Work", "qty": 10, "unit": "h", "price": 100}]
    plan = {"start": "2026-03-02", "end": "2026-03-27", "total_hours": 10, "rate": 100}
    ocs = []
    for i in range(2):
        off = c.post(
            "/api/offers",
            json={
                "customer_id": cust["id"],
                "project_id": proj["id"],
                "title": f"Job {i}",
                "lines": lines,
                "plan": plan,
            },
        ).json()
        assert c.post(f"/api/offers/{off['id']}/finalize").status_code == 200
        po = {"po_number": f"PO-{i}", "po_date": "2026-03-01", **({"po_attachment": att} if i == 0 else {})}
        r = c.post(f"/api/offers/{off['id']}/order", json=po)
        assert r.status_code == 200, r.text
        oc = c.post(f"/api/offers/{off['id']}/to-order-confirmation")
        assert oc.status_code == 200, oc.text
        ocs.append(oc.json()["id"])
    sent = c.post(f"/api/order_confirmations/{ocs[0]}/finalize")  # the second stays a draft
    assert sent.status_code == 200, sent.text
    assert sent.json()["number"]
    body = {**sent.json(), "status": "sent"}
    assert c.put(f"/api/order_confirmations/{ocs[0]}", json=body).status_code == 200
    r = c.post(
        "/api/contracts",
        json={
            "title": "Demo contract",
            "customer_id": cust["id"],
            "project_id": proj["id"],
            "start": "2026-03-02",
            "end": "2026-03-27",
            "hours_per_week": 10,
        },
    )
    assert r.status_code == 200, r.text
    for day in ("2026-03-30", "2026-04-02"):
        body = {"customer_id": cust["id"], "project_id": proj["id"], "date": day, "lines": lines, "po_number": "PO-0"}
        inv = c.post("/api/invoices", json=body)
        assert inv.status_code == 200, inv.text
        fin = c.post(f"/api/invoices/{inv.json()['id']}/finalize")
        assert fin.status_code == 200, fin.text
        assert c.put(f"/api/invoices/{inv.json()['id']}", json={**fin.json(), "status": "sent"}).status_code == 200
    store = app.state.services.store
    assert len(store.list("order_confirmations")) == 2 and len(store.list("offers")) == 2
    assert IntegrityService(store).run() == []
