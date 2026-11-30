"""Offers and invoices: numbering, finalizing, conversion, billing tracked time, PDF."""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from permita38.core import calc, documents
from permita38.core.errors import ServiceError
from permita38.core.money import ZERO, dec, hours_from_minutes, to_float
from permita38.core.repository import Repository
from permita38.core.settings import effective_settings

from .numbering import NumberingService
from .planner.service import PlannerService
from .project_customer import check_billable_project, check_project_customer, project_kind
from .records import RecordService


class SalesService:
    def __init__(self, store: Repository, records: RecordService, numbering: NumberingService | None = None):
        self.store = store
        self.records = records
        self.numbering = numbering or NumberingService(store)

    def settings(self) -> dict:
        return effective_settings(self.store.settings())

    def next_number(self, coll: str) -> str:
        return self.numbering.preview(coll, 1)[0]

    def _get(self, coll: str, rid: str) -> dict:
        doc = self.store.get(coll, rid)
        if not doc:
            raise ServiceError(404, "Not found")
        return doc

    def finalize(self, coll: str, rid: str) -> dict:
        # the number is taken in the same transaction that saves the document: a failed finalize gives it back
        with self.store.transaction():
            doc = self._get(coll, rid)
            st = self.settings()
            if not doc.get("customer_id"):
                raise ServiceError(400, "Choose a customer first")
            if not doc.get("lines"):
                raise ServiceError(400, "Add at least one line")
            base = calc.d(doc.get("date")) or date.today()
            if not doc.get("number"):
                doc["number"] = self.numbering.allocate(coll, base)
                err = self.numbering.date_order_error(coll, doc["number"], base, rid, finalizing=True)
                if err:  # raising inside the transaction gives the number back
                    raise err
            if doc.get("status", "draft") == "draft":
                doc["status"] = "final" if coll in ("invoices", "order_confirmations") else "sent"
            if coll == "invoices" and not doc.get("due_date"):
                doc["due_date"] = (base + timedelta(days=int(st["payment_days"]))).isoformat()
            if coll == "offers" and not doc.get("valid_until"):
                doc["valid_until"] = (base + timedelta(days=int(st["offer_valid_days"]))).isoformat()
            return self.store.save(coll, doc)

    def reopen_invoice(self, rid: str, reason: str) -> dict:
        """Take a sent or cancelled invoice back to "final" (not sent yet); logged in the numbering history."""
        with self.store.transaction():
            doc = self._get("invoices", rid)
            status = doc.get("status") or "draft"
            if doc.get("imported") or doc.get("original_pdf"):
                raise ServiceError(409, "An imported invoice is the original record and cannot be reopened.")
            if status == "paid":
                raise ServiceError(409, "Reverse the payment first: set the status to sent.")
            if status == "final":
                raise ServiceError(409, "The invoice is not sent yet.")
            if status not in ("sent", "cancelled") or not doc.get("number"):
                raise ServiceError(409, "Only a sent or cancelled invoice can be reopened.")
            doc["status"] = "final"
            saved = self.store.save("invoices", doc)
            self.store.save(
                "numbering_log",
                dict(
                    doc_type="invoices",
                    action="reopen",
                    before={"number": doc["number"], "status": status},
                    after={"status": "final"},
                    warnings=[],
                    reason=reason,
                ),
            )
            return saved

    def pdf(self, coll: str, rid: str) -> tuple[bytes, str]:
        doc = self._get(coll, rid)
        if doc.get("original_pdf"):  # imported: the original is the legal record, never re-rendered
            path = self.store.attachment_path(doc["original_pdf"])
            if path is None:
                raise ServiceError(404, "The original PDF is missing")
            with open(path, "rb") as fh:
                return fh.read(), (doc.get("number") or "original") + ".pdf"
        data = documents.render(self.store, coll[:-1], doc)
        return data, (doc.get("number") or "draft") + ".pdf"

    def accept_offer(self, rid: str) -> dict:
        with self.store.transaction():
            return self._accept_offer(rid)

    def _accept_offer(self, rid: str) -> dict:
        o = self._get("offers", rid)
        if not o.get("number") or o.get("status") not in ("sent", "accepted"):
            raise ServiceError(409, "Finalize and send the offer first.")
        if self.store.find("contracts", offer_id=rid) or self.store.find("projects", offer_id=rid):
            raise ServiceError(409, "The contract or project for this offer already exists.")
        o["status"] = "accepted"
        plan = o.get("plan") or {}
        existing = self.store.get("projects", o["project_id"]) if o.get("project_id") else None
        if existing and project_kind(existing) == "internal":
            raise ServiceError(409, "Internal projects cannot have offers, contracts or invoices")
        title = (o.get("title") or "").strip()
        hours: dict = {}
        if plan and plan.get("start") and plan.get("end"):
            if (plan.get("hours_per_week") or 0) > 0:
                hours["hours_per_week"] = plan["hours_per_week"]
            elif (plan.get("total_hours") or 0) > 0:
                hours["total_hours"] = plan["total_hours"]
            else:
                h_lines = [ln for ln in o.get("lines") or [] if ln.get("unit") == "h"]
                if not h_lines:
                    raise ServiceError(422, "The offer has no hours to plan")
                total = sum((dec(ln.get("qty")) for ln in h_lines), ZERO).quantize(Decimal("0.01"), ROUND_HALF_UP)
                if total <= 0 or total > 100000:
                    raise ServiceError(422, "The offer's hour lines must add up to more than 0 and at most 100000 h")
                hours["total_hours"] = to_float(total)
        if existing:  # the offer belongs to a project: widen its period to cover the plan (recorded)
            proj = self.store.save("projects", PlannerService.cover_plan(existing, plan, rid))
        else:
            proj = self.store.save(
                "projects",
                dict(
                    name=title or ("Offer " + (o.get("number") or "")).strip()
                    if o.get("number")
                    else title or "Offer draft",
                    kind="customer",
                    customer_id=o.get("customer_id"),
                    status="active",
                    color="#2563eb",
                    offer_id=rid,
                    start=plan.get("start"),
                    end=plan.get("end"),
                ),
            )
        o["project_id"] = proj["id"]  # the offer, its order confirmation and its invoices live on this project
        o = self.store.save("offers", o)
        oc = self._live_order_confirmation(rid)  # an order confirmation made before the accept joins the project
        if oc and not oc.get("project_id"):
            self.store.save("order_confirmations", {**oc, "project_id": proj["id"]})
        out = {"offer": o, "project": proj, "contract": None}
        if plan and plan.get("start") and plan.get("end"):
            c = dict(
                title=title or "Contract " + (o.get("number") or ""),
                customer_id=o.get("customer_id"),
                project_id=proj["id"],
                start=plan["start"],
                end=plan["end"],
                offer_id=rid,
                status="confirmed",
                **hours,
            )
            for k in ("rate",):
                if plan.get(k) is not None:
                    c[k] = plan[k]
            check_project_customer(self.store, c, None)
            out["contract"] = self.store.save("contracts", c)
        return out

    def _live_order_confirmation(self, offer_id: str) -> dict | None:
        """The offer's order confirmation that is not cancelled (a draft or a numbered one), if any."""
        found = [d for d in self.store.find("order_confirmations", offer_id=offer_id) if d.get("status") != "cancelled"]
        return found[0] if found else None

    def record_order(self, rid: str, po_number: str, po_date: str, po_attachment: str | None) -> dict:
        """Store the customer's PO on a sent or accepted offer; a sent offer becomes accepted (the deal is won)."""
        with self.store.transaction():
            o = self._get("offers", rid)
            if not o.get("number") or o.get("status") not in ("sent", "accepted"):
                raise ServiceError(409, "Finalize and send the offer first.")
            oc = self._live_order_confirmation(rid)
            if not po_number.strip():
                raise ServiceError(422, "The PO number is required")
            if oc:
                raise ServiceError(
                    409,
                    f"The order confirmation {oc.get('number') or 'draft'} quotes this PO; cancel or delete it first.",
                )
            if po_attachment and self.store.attachment_path(po_attachment) is None:
                raise ServiceError(422, "Unknown attachment")
            o["po_number"], o["po_date"] = po_number, po_date
            if po_attachment:
                o["po_attachment"] = po_attachment
            else:
                o.pop("po_attachment", None)
            if o["status"] == "sent":
                o["status"] = "accepted"
            return self.store.save("offers", o)

    def offer_to_order_confirmation(self, rid: str) -> dict:
        with self.store.transaction():
            o = self._get("offers", rid)
            if not o.get("po_number"):
                raise ServiceError(409, "Record the customer's order (PO) first.")
            oc = self._live_order_confirmation(rid)
            if oc:
                raise ServiceError(409, f"The order confirmation {oc.get('number') or 'draft'} already exists.")
            if o.get("project_id") and not self.store.get("projects", o["project_id"]):
                raise ServiceError(422, "The offer's project no longer exists; set another project on the offer first.")
            keys = (
                "customer_id",
                "project_id",
                "lines",
                "template_id",
                "vat_rate",
                "language",
                "title",
                "reference",
                "po_number",
                "po_date",
                "po_attachment",
            )
            doc = {k: o[k] for k in keys if o.get(k) is not None}
            doc.update(date=date.today().isoformat(), offer_id=rid)
            plan = o.get("plan") or {}
            if plan.get("start"):
                doc["service_from"] = plan["start"]
            if plan.get("end"):
                doc["service_to"] = plan["end"]
            check_project_customer(self.store, doc, None)
            check_billable_project(self.store, doc, None)
            return self.store.save(
                "order_confirmations", self.records.prepare_document(doc, None, "order_confirmations")
            )

    def offer_to_invoice(self, rid: str) -> dict:
        o = self._get("offers", rid)
        keys = (
            "customer_id",
            "project_id",
            "lines",
            "template_id",
            "vat_rate",
            "language",
            "title",
            "reference",
            "po_number",
            "po_date",
        )
        if o.get("project_id") and not self.store.get("projects", o["project_id"]):
            raise ServiceError(422, "The offer's project no longer exists; set another project on the offer first.")
        inv = {k: o[k] for k in keys if o.get(k) is not None}
        inv.update(date=date.today().isoformat(), offer_id=rid)
        check_project_customer(self.store, inv, None)
        check_billable_project(self.store, inv, None)  # an old offer whose project was made personal later
        return self.store.save("invoices", self.records.prepare_document(inv, None))

    def _unambiguous_po_offer(self, proj: dict | None) -> dict | None:
        """The project's accepted offer with a PO, only when exactly one such offer is linked to the project."""
        if not proj:
            return None
        ids = {proj["offer_id"]} if proj.get("offer_id") else set()
        ids |= {c["offer_id"] for c in self.store.find("contracts", project_id=proj["id"]) if c.get("offer_id")}
        ids |= {o["id"] for o in self.store.find("offers", project_id=proj["id"])}
        offers = [self.store.get("offers", i) for i in sorted(ids)]
        found = [o for o in offers if o and o.get("status") == "accepted" and o.get("po_number")]
        return found[0] if len(found) == 1 else None

    def invoice_from_time(
        self, customer_id: str | None, project_id: str | None, date_from: str | None, date_to: str | None
    ) -> dict:
        d0, d1 = date_from or "0000-00-00", date_to or "9999-99-99"
        ctx = calc.context(self.store)
        # an invoice goes to exactly one customer: the one asked for, else the customer of the chosen project
        proj = ctx["projects"].get(project_id) if project_id else None
        if project_id and not proj:
            raise ServiceError(404, "Project not found")
        if proj and proj.get("kind") == "internal":
            raise ServiceError(422, "Internal projects cannot be billed")
        customer_id = customer_id or (proj or {}).get("customer_id")
        if not customer_id:
            raise ServiceError(422, "Choose a customer: an invoice goes to one customer only")
        if not self.store.get("customers", customer_id):
            raise ServiceError(404, "Customer not found")
        groups: dict = {}
        picked = []
        for e in self.store.list("entries"):
            if e.get("invoice_id") or not e.get("billable", True) or not (d0 <= e["date"] <= d1):
                continue
            p = ctx["projects"].get(e.get("project_id"))
            if not p or p.get("kind") == "internal":
                continue
            if project_id and p["id"] != project_id:
                continue
            if p.get("customer_id") != customer_id:
                continue
            rate = calc.rate_for(e, ctx)
            t = ctx["tasks"].get(e.get("task_id"))
            g = groups.setdefault((p["id"], (t or {}).get("id"), rate), dict(minutes=0, p=p, t=t, rate=rate))
            g["minutes"] += e["minutes"]
            picked.append(e)
        if not picked:
            raise ServiceError(400, "No unbilled time found for this selection")
        lines = [
            dict(
                description=g["p"]["name"] + (" – " + g["t"]["name"] if g["t"] else ""),
                qty=to_float(hours_from_minutes(g["minutes"])),
                unit="h",
                price=g["rate"],
            )
            for g in groups.values()
        ]
        dates = sorted(e["date"] for e in picked)
        inv = dict(
            customer_id=customer_id,
            lines=lines,
            date=date.today().isoformat(),
            service_from=dates[0],
            service_to=dates[-1],
            vat_rate=self.settings()["vat_rate"],
        )
        if project_id:
            inv["project_id"] = project_id
        inv = {k: v for k, v in inv.items() if v is not None}
        offer = self._unambiguous_po_offer(proj)
        for k in ("po_number", "po_date"):  # the customer's order of the project's offer is printed on its invoices
            if offer and offer.get(k):
                inv[k] = offer[k]
        check_project_customer(self.store, inv, None)
        with self.store.transaction():  # the invoice and the "billed" marks on the entries succeed or fail together
            inv = self.store.save("invoices", self.records.prepare_document(inv, None))
            for e in picked:
                e["invoice_id"] = inv["id"]
                self.store.save("entries", e)
        return inv
