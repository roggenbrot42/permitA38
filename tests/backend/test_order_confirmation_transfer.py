"""Data transfer of order confirmations: export -> restore keeps the record, the PO fields and the PO file."""

import json

import pytest

from permita38.core.service.transfer import manifest

from .test_data_import import codes, post_preview, post_run
from .transfer_helpers import build_zip, export_archive, login, make_instance, seed, zip_files


@pytest.fixture
def source(tmp_path):
    app, client = make_instance(tmp_path, "src")
    store = app.state.services.store
    ids = seed(store)
    po = store.save_attachment("po.pdf", b"%PDF-1.4 demo purchase order")
    offer = store.save(
        "offers",
        {
            "number": "AN-2026-0003",
            "customer_id": ids["customer"],
            "project_id": ids["project"],
            "date": "2026-03-04",
            "status": "accepted",
            "po_number": "PO-4711",
            "po_date": "2026-03-05",
            "po_attachment": po,
            "lines": [{"description": "Work", "quantity": 1, "unit_price": 100}],
        },
    )
    oc = store.save(
        "order_confirmations",
        {
            "number": "AB-2026-0001",
            "customer_id": ids["customer"],
            "project_id": ids["project"],
            "offer_id": offer["id"],
            "date": "2026-03-06",
            "status": "sent",
            "po_number": "PO-4711",
            "po_date": "2026-03-05",
            "po_attachment": po,
            "lines": [{"description": "Work", "quantity": 1, "unit_price": 100}],
            "x_future_field": {"k": 1},
        },
    )
    return app, client, {**ids, "po": po, "offer": offer["id"], "oc": oc["id"]}


@pytest.fixture
def target(tmp_path):
    app, client = make_instance(tmp_path, "dst")
    return app, client, app.state.services.store


def test_order_confirmation_is_exported_and_restored(source, target):
    src_app, src_client, ids = source
    _, dst_client, dst_store = target
    assert "order_confirmations" in manifest.exported_collections()
    r = post_run(dst_client, export_archive(src_client, include_accounts=True))
    assert r.status_code == 200, r.text
    got = dst_store.get("order_confirmations", ids["oc"])
    want = src_app.state.services.store.get("order_confirmations", ids["oc"])
    assert got == want
    assert (got["number"], got["po_number"], got["po_date"], got["po_attachment"]) == (
        "AB-2026-0001",
        "PO-4711",
        "2026-03-05",
        ids["po"],
    )
    assert got["offer_id"] == ids["offer"] and got["x_future_field"] == {"k": 1}
    assert dst_store.get("offers", ids["offer"])["po_attachment"] == ids["po"]
    path = dst_store.attachment_path(ids["po"])
    assert path is not None
    with open(path, "rb") as f:
        assert f.read() == b"%PDF-1.4 demo purchase order"


def test_dangling_references_of_an_order_confirmation_are_reported(source, target, tmp_path):
    _, src_client, ids = source
    _, dst_client, dst_store = target
    files = zip_files(export_archive(src_client, include_accounts=True))
    doc = json.loads(files["data/order_confirmations.json"])
    doc["records"][0]["offer_id"] = "o" + "0" * 15
    files["data/order_confirmations.json"] = json.dumps(doc).encode()
    res = post_preview(dst_client, build_zip(files, tmp_path / "bad.zip").read_bytes()).json()
    assert "dangling_reference" in codes(res["errors"] + res["warnings"])


def test_missing_po_file_is_reported(source, target, tmp_path):
    _, src_client, ids = source
    _, dst_client, _ = target
    files = zip_files(export_archive(src_client, include_accounts=True))
    del files[f"attachments/{ids['po']}"]
    res = post_preview(dst_client, build_zip(files, tmp_path / "nofile.zip").read_bytes()).json()
    assert "dangling_reference" in codes(res["warnings"] + res["errors"])


def test_archive_without_order_confirmations_still_restores(source, target, tmp_path):
    """An export of an older version has no order_confirmations file."""
    _, src_client, ids = source
    _, dst_client, dst_store = target
    files = zip_files(export_archive(src_client, include_accounts=True))
    del files["data/order_confirmations.json"]
    for key in [k for k in files if k.startswith("csv/") and "order_confirmations" in k]:
        del files[key]
    res = post_run(dst_client, build_zip(files, tmp_path / "old.zip").read_bytes())
    assert res.status_code == 200, res.text
    assert dst_store.list("order_confirmations") == []
    assert dst_store.get("offers", ids["offer"]) is not None


def _oc_only_source(tmp_path):
    """Three numbered order confirmations; the first one has a PO file that no offer references."""
    app, client = make_instance(tmp_path, "src2")
    store = app.state.services.store
    ids = seed(store)
    po = store.save_attachment("po-oc.pdf", b"%PDF-1.4 demo oc purchase order")
    for i in (1, 2, 3):
        store.save(
            "order_confirmations",
            {
                "number": f"AB-2026-{i:04d}",
                "customer_id": ids["customer"],
                "project_id": ids["project"],
                "date": f"2026-03-0{i}",
                "status": "sent",
                "lines": [{"description": "Work", "quantity": 1, "unit_price": 100}],
                **({"po_number": "PO-1", "po_attachment": po} if i == 1 else {}),
            },
        )
    return client, ids, po


def test_restore_reseeds_the_order_confirmation_counter(tmp_path, target):
    client, ids, _ = _oc_only_source(tmp_path)
    dst_app, dst_client, _ = target
    archive = export_archive(client, include_accounts=True)
    preview = post_preview(dst_client, archive).json()
    assert preview["numbering"]["order_confirmations"]["highest_imported"] == "AB-2026-0003"
    assert post_run(dst_client, archive).status_code == 200
    dst_client = login(dst_app, "boss")  # the restore replaced the users
    body = {
        "customer_id": ids["customer"],
        "date": "2026-03-10",
        "lines": [{"description": "More work", "qty": 1, "price": 10}],
    }
    created = dst_client.post("/api/order_confirmations", json=body)
    assert created.status_code == 200, created.text
    fin = dst_client.post(f"/api/order_confirmations/{created.json()['id']}/finalize")
    assert fin.status_code == 200, fin.text
    assert fin.json()["number"] == "AB-2026-0004"


def test_order_confirmation_po_file_is_checked_without_an_offer(tmp_path, target):
    client, _, po = _oc_only_source(tmp_path)
    _, dst_client, dst_store = target
    archive = export_archive(client, include_accounts=True)
    other = make_instance(tmp_path, "dst2")[1]
    assert post_run(dst_client, archive).status_code == 200
    path = dst_store.attachment_path(po)
    assert path is not None
    with open(path, "rb") as f:
        assert f.read() == b"%PDF-1.4 demo oc purchase order"
    files = zip_files(archive)
    del files[f"attachments/{po}"]
    res = post_preview(other, build_zip(files, tmp_path / "nopo.zip").read_bytes()).json()
    assert "dangling_reference" in codes(res["warnings"] + res["errors"])
