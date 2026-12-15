"""Generic CRUD with role-based permissions (the scopes come from `core/rights.py`)."""

from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any

from permita38.core import calc, rights
from permita38.core.errors import ServiceError
from permita38.core.models import scenario_project_refs
from permita38.core.money import dec
from permita38.core.repository import COLLECTIONS, ID_RE, Repository
from permita38.core.rights import Scope
from permita38.core.settings import effective_settings
from permita38.core.validation import ALLOWED_VAT_RATES, MAX_MONEY

from .auth import public_user
from .expense_postings import WARNINGS_KEY, ExpensePostingService
from .numbering import NumberingService, _parse_date
from .planning_warnings import warning
from .project_customer import (
    PROJECT_CUSTOMER_COLLECTIONS,
    check_billable_project,
    check_project_customer,
    project_kind,
)

# collections where a LIMITED scope means "own records only" (write) / "own records or assigned projects" (read)
OWN_COLLECTIONS = {"entries", "absences"}
VIEW_COLLECTIONS = {"projects", "tasks"}

#: fields that only exist in responses
CANCELLED_UNSENT = "cancelled_unsent"
RESPONSE_ONLY = ("sanity_warnings", "planning_warnings", WARNINGS_KEY)


LAW_WEEKLY_HOURS = 48


def user_warnings(user: dict) -> list[dict]:
    """Advisory warnings on a saved user (S6): an employee's weekly hours above the Working Time Act's average."""
    hours = calc.fnum(user.get("weekly_hours"))
    if rights.normalize_role(user.get("role")) == rights.BOSS or hours <= LAW_WEEKLY_HOURS:
        return []
    h = ("%.2f" % hours).rstrip("0").rstrip(".")
    msg = f"{user.get('name') or user.get('username')} is set to {h} h a week; the Working Time Act allows 48 h on average (§3 ArbZG)."
    return [warning("user.weekly_hours_above_law", "warning", "weekly_hours", msg, {"user_id": user.get("id")})]


SCAN_PREFIX = "scan:"

_IMPORT_FIELDS = (
    "imported",
    "original_number",
    "external_id",
    "import_batch",
    "totals_unverified",
    "original_pdf",
    "original_pdf_sha256",
    "given_totals",
)


class RecordService:
    def __init__(self, store: Repository):
        self.store = store
        #: the sales service registers itself here: the ``invoices`` collection is frozen once issued and carries
        #: derived payment fields (docs/specs/credit-notes-payments.md 2); the generic routes reach that through it
        self.invoice_hook: Any = None
        #: expenses post to the journal on every write (docs/specs/accounting.md 9.4, 10); idle before initialisation
        self.expense_hook = ExpensePostingService(store)

    def _check(self, coll: str):
        if coll not in COLLECTIONS or coll == "users":
            raise ServiceError(404, "Unknown collection")

    def list_records(self, me: dict, coll: str) -> list[dict]:
        rows = self.list_stored(me, coll)
        if coll == "invoices" and self.invoice_hook:
            return self.invoice_hook.invoice_views(rows)
        return rows

    def list_stored(self, me: dict, coll: str) -> list[dict]:
        self._check(coll)
        sc = _scope(me, coll, "read")
        rows = self.store.list(coll)
        if coll == "expenses":
            rows = [_expense_view(r) for r in rows]
        if sc == Scope.ALL:
            return rows
        if sc == Scope.NONE or coll not in OWN_COLLECTIONS | VIEW_COLLECTIONS:
            raise ServiceError(403, "Forbidden")
        if coll in OWN_COLLECTIONS:
            rows = [r for r in rows if r.get("user_id") == me["id"]]
        elif coll == "projects":
            rows = [_member_project_view(p) for p in rows]
        elif coll == "tasks":
            rows = [_member_task_view(t) for t in rows]
        return rows

    def get(self, me: dict, coll: str, rid: str) -> dict:
        rec = self.get_stored(me, coll, rid)
        if coll == "invoices" and self.invoice_hook:
            return self.invoice_hook.invoice_view(rec)
        return rec

    def get_stored(self, me: dict, coll: str, rid: str) -> dict:
        self._check(coll)
        rec = self.store.get(coll, rid) if _valid_id(rid) else None
        if not rec:
            raise ServiceError(404, "Not found")
        if coll == "expenses":
            rec = _expense_view(rec)
        sc = _scope(me, coll, "read")
        if sc != Scope.ALL:
            if sc == Scope.NONE or coll not in OWN_COLLECTIONS | VIEW_COLLECTIONS:
                raise ServiceError(403, "Forbidden")
            if coll in OWN_COLLECTIONS and rec.get("user_id") != me["id"]:
                raise ServiceError(403, "Forbidden")
            if coll == "projects":
                return _member_project_view(rec)
            if coll == "tasks":
                return _member_task_view(rec)
        return rec

    def create(self, me: dict, coll: str, data: dict) -> dict:
        self._check(coll)
        data = {k: v for k, v in data.items() if k not in ("id", "created", "updated")}
        if coll == "order_confirmations":  # check and save in one transaction, like to-order-confirmation (R2.5)
            with self.store.transaction():
                return self._write(me, coll, data, None)
        return self._write(me, coll, data, None)

    def update(
        self,
        me: dict,
        coll: str,
        rid: str,
        data: dict,
        given: Mapping[str, Any] | None = None,
        nulls: Iterable[str] = (),
    ) -> dict:
        """``given`` / ``nulls``: the keys the client sent / sent as null (only an issued invoice needs them)."""
        if coll == "invoices" and self.invoice_hook:
            return self.invoice_hook.update_invoice(me, rid, data, given, nulls)
        return self.update_stored(me, coll, rid, data)

    def update_stored(self, me: dict, coll: str, rid: str, data: dict) -> dict:
        self._check(coll)
        old = self.store.get(coll, rid) if _valid_id(rid) else None
        if not old:
            raise ServiceError(404, "Not found")
        if coll != "invoices":
            return self._write(me, coll, {**data, "id": rid, "created": old.get("created")}, old)
        with self.store.transaction():  # R3.7: read, checks and save in one transaction; a finalize cannot slip in
            old = self.store.get(coll, rid)
            if not old:
                raise ServiceError(404, "Not found")
            return self._write(me, coll, {**data, "id": rid, "created": old.get("created")}, old)

    def adopt_expense(self, me: dict, expense: dict, supplier_id: str) -> dict:
        """adopt-vendors: the expense gets the supplier through the normal write rules; its vendor text stays as typed."""
        data = {k: v for k, v in expense.items() if k not in RESPONSE_ONLY}
        data["supplier_id"] = supplier_id
        return self._write(me, "expenses", data, expense, keep_vendor=True)

    def create_scanned(self, me: dict, data: dict, scan_id: str) -> dict:
        """Book a scanned receipt (docs/specs/receipt-scan.md): the normal expense write rules, and the only way to set
        ``external_id = "scan:<scan id>"``."""
        data = {k: v for k, v in data.items() if k not in ("id", "created", "updated")}
        return self._write(me, "expenses", data, None, scan_id=scan_id)

    def _write(
        self, me: dict, coll: str, data: dict, old: dict | None, keep_vendor: bool = False, scan_id: str | None = None
    ) -> dict:
        for k in RESPONSE_ONLY:  # advisory warnings are computed per response, never stored
            data.pop(k, None)
        sc = _scope(me, coll, "write")
        full = sc == Scope.ALL
        if not full:
            if sc == Scope.NONE or coll not in OWN_COLLECTIONS:
                raise ServiceError(403, "Forbidden")
            if old and old.get("user_id") != me["id"]:
                raise ServiceError(403, "Forbidden")
            data["user_id"] = me["id"]
            if (
                coll == "entries"
            ):  # billing fields are for full access/system only: a limited user must not set rates or hide hours
                for k in _ENTRY_BILLING_FIELDS:
                    data.pop(k, None)
                    if old and k in old:
                        data[k] = old[k]
        elif coll == "entries" and not data.get("user_id"):
            # time always belongs to a person: without one it would count for the project and as unbilled work but
            # appear in nobody's timesheet, Today list or weekly hours (an update without user_id keeps the owner)
            data["user_id"] = (old or {}).get("user_id") or me["id"]
        expense_warnings: list[dict[str, Any]] = []  # only an expense collects any
        if coll in _PROJECT_REF_COLLECTIONS:
            self._check_project_exists(data, old)
        if coll in PROJECT_CUSTOMER_COLLECTIONS:
            self._check_not_internal(data, old)
            check_project_customer(self.store, data, old)
        if coll in _DOCUMENT_COLLECTIONS:
            if coll == "invoices" and data.get("po_attachment"):
                raise ServiceError(422, "Invoices carry the PO number only.")
            if coll == "order_confirmations":
                self._check_order_confirmation_links(data, old)
                self._keep_order_confirmation_po(data, old)
            check_billable_project(self.store, data, old)
            self._check_vat_rates(data.get("vat_rate"), *(ln.get("vat") for ln in data.get("lines") or []))
            data = self.prepare_document(data, old, coll)
            self._check_document_amounts(data)
        elif coll == "expenses":
            # `scan:<id>` marks a booked receipt scan: a client can neither set nor drop it; other values are untouched
            if str(data.get("external_id") or "").startswith(SCAN_PREFIX):
                data.pop("external_id")
            if old and str(old.get("external_id") or "").startswith(SCAN_PREFIX):
                data["external_id"] = old["external_id"]
            if scan_id:
                data["external_id"] = SCAN_PREFIX + scan_id
            if data.get("trip_id"):  # a bill belongs to a trip the user may see (rights of the trips area)
                trip = self.store.get("trips", data["trip_id"])
                tsc = rights.scope_for(me, "trips", "read")
                visible = tsc == Scope.ALL or (
                    tsc == Scope.LIMITED and trip is not None and trip.get("user_id") == me["id"]
                )
                if trip is None or not visible:
                    raise ServiceError(422, "Unknown trip")
                if data.get("trip_item_id") and not any(
                    item.get("id") == data["trip_item_id"] for item in trip.get("items") or []
                ):
                    raise ServiceError(422, "Unknown trip item")
            elif data.get("trip_item_id"):  # an item belongs to a trip: it is only valid together with trip_id
                raise ServiceError(422, "Unknown trip item")
            self._link_supplier(data, keep_vendor)
            if data.get("lines"):
                self._check_vat_rates(*(ln.get("vat_rate") for ln in data["lines"]))
                data = calc.itemise_expense(data)  # server derives net/vat per line and overwrites the top level
            else:
                data.pop("lines", None)
                self._check_vat_rates(data.get("vat_rate"))
            expense_warnings = self.expense_hook.prepare(data, old)
        elif coll == "contracts":
            data.pop("user_ids", None)  # contracts are not assigned to people; the project carries the team
        elif coll == "projects":
            data.pop("personal", None)  # replaced by ``kind``
            data.pop("member_ids", None)  # replaced by allocations; old clients may still send it
            self._resolve_project_kind(data, old)
            # the extension history is server-managed: never taken from the request
            data.pop("extensions", None)
            if old and old.get("extensions") is not None:
                data["extensions"] = old["extensions"]
        elif coll == "entries":
            data["minutes"] = int(round(float(data.get("minutes") or 0)))
            data.setdefault("billable", True)
            # a PUT replaces the row: the project after the write is the one in ``data`` (absent or null = none), never
            # the old one (the request model drops null fields, so "no project" arrives as a missing key)
            pid = data.get("project_id")
            project = self.store.get("projects", pid) if pid else None
            if project and project_kind(project) == "internal":
                data["billable"] = False  # internal projects are never billed
            if old and old.get("invoice_id"):
                if not full:
                    raise ServiceError(403, "Entry already invoiced")
                data.setdefault("invoice_id", old["invoice_id"])
            self._check_day_total(data, old)
        if data.get("created") is None:
            data.pop("created", None)
        if coll == "expenses":
            with self.store.transaction():  # a refused repost (locked period) leaves the record unchanged
                saved = self.expense_hook.sync(self.store.save(coll, data), old, me)
            view = _expense_view(saved)
            return {**view, WARNINGS_KEY: expense_warnings} if expense_warnings else view
        return self.store.save(coll, data)

    def _resolve_project_kind(self, data: dict, old: dict | None) -> None:
        """``kind`` is derived from the customer only on create; an update that omits it keeps the stored kind."""
        given = data.get("kind")
        customer = data.get("customer_id")
        if given is None:
            data.pop("kind", None)
            if old is None:
                data["kind"] = "customer" if customer else "internal"
                return
            data["kind"] = project_kind(old)
            if data["kind"] == "customer" and not customer and not old.get("customer_id"):
                return  # a legacy customer project without a customer stays editable
        if data["kind"] == "customer" and not customer:
            raise ServiceError(422, "a customer project needs a customer_id")
        if data["kind"] == "internal" and customer:
            raise ServiceError(422, "an internal project cannot have a customer_id")
        if old is not None and data["kind"] == "internal" and project_kind(old) != "internal":
            pid = old["id"]
            if any(r.get("project_id") == pid for coll in PROJECT_CUSTOMER_COLLECTIONS for r in self.store.list(coll)):
                raise ServiceError(409, "This project has offers, contracts or invoices; it stays a customer project.")

    def _check_not_internal(self, data: dict, old: dict | None) -> None:
        """Offers, contracts and invoices never sit on an internal project (an unchanged legacy link stays editable)."""
        pid = data["project_id"] if "project_id" in data else (old or {}).get("project_id")
        if not pid or (old is not None and old.get("project_id") == pid):
            return
        project = self.store.get("projects", pid)
        if project and project_kind(project) == "internal":
            raise ServiceError(409, "Internal projects cannot have offers, contracts or invoices")

    def _link_supplier(self, data: dict, keep_vendor: bool = False) -> None:
        """Expense links (docs/contracts/subcontractors.md): the supplier must exist and gives ``vendor`` (a snapshot
        of its name); an allocation needs a supplier and must be an external allocation of that supplier."""
        if not data.get("reverse_charge"):
            data.pop("reverse_charge", None)  # false is the default: not stored
        sid, aid = data.get("supplier_id"), data.get("allocation_id")
        if sid:
            supplier = self.store.get("suppliers", sid)
            if not supplier:
                raise ServiceError(422, "Unknown supplier")
            if not keep_vendor:
                data["vendor"] = supplier.get("name") or data.get("vendor")
        if aid:
            if not sid:
                raise ServiceError(422, "allocation_id needs a supplier")
            alloc = self.store.get("allocations", aid)
            if not alloc:
                raise ServiceError(422, "Unknown allocation")
            if alloc.get("supplier_id") != sid:
                raise ServiceError(422, "The allocation belongs to another supplier")

    # -- sanity checks that need stored data or settings ---------------------------------------------
    def _check_vat_rates(self, *rates) -> None:
        allowed = {float(r) for r in ALLOWED_VAT_RATES}
        allowed.add(float(effective_settings(self.store.settings())["vat_rate"]))
        for rate in rates:
            if rate is not None and float(rate) not in allowed:
                shown = ", ".join(f"{r:g}" for r in sorted(allowed))
                raise ServiceError(422, f"VAT rate {float(rate):g} % is not allowed (allowed: {shown} %)")

    def _check_day_total(self, data: dict, old: dict | None) -> None:
        """One person cannot work more than 24 hours in a day."""
        total = data["minutes"]
        for e in self.store.list("entries"):
            same_day = e.get("user_id") == data.get("user_id") and e.get("date") == data.get("date")
            if same_day and e.get("id") != (old or {}).get("id"):
                total += int(e.get("minutes") or 0)
        if total > 1440:
            raise ServiceError(422, f"That would be {total / 60:.1f} hours on {data.get('date')}; a day has only 24")

    @staticmethod
    def _check_document_amounts(doc: dict) -> None:
        net = Decimal(0)
        for i, ln in enumerate(doc.get("lines") or [], 1):
            amount = dec(ln.get("amount"))
            if abs(amount) > Decimal(str(MAX_MONEY)):
                raise ServiceError(422, f"Line {i}: the amount is unrealistically large")
            net += amount
        if abs(net) > Decimal(str(MAX_MONEY)):
            raise ServiceError(422, "The document total is unrealistically large")

    def _check_order_confirmation_links(self, data: dict, old: dict | None) -> None:
        """offer_id is fixed once set, an offer has one live order confirmation, a quoted attachment must exist."""
        if old is not None:
            if (data.get("offer_id") or None) != (old.get("offer_id") or None):
                raise ServiceError(422, "The offer of an order confirmation cannot be changed.")
        elif data.get("offer_id"):
            live = [
                d
                for d in self.store.find("order_confirmations", offer_id=data["offer_id"])
                if d.get("status") != "cancelled"
            ]
            if live:
                raise ServiceError(409, f"The order confirmation {live[0].get('number') or 'draft'} already exists.")
        att = data.get("po_attachment")
        if att and (old is None or old.get("po_attachment") != att) and self.store.attachment_path(att) is None:
            raise ServiceError(422, "Unknown attachment")

    def _keep_order_confirmation_po(self, data: dict, old: dict | None) -> None:
        """The PO of an order confirmation is the offer's: kept on PUT, taken from the offer on a generic POST (R2.4)."""
        keys = ("po_number", "po_date", "po_attachment")
        for k in keys:
            data.pop(k, None)
        src = old
        if old is None:
            src = self.store.get("offers", data["offer_id"]) if data.get("offer_id") else None
        for k in keys:
            if src and src.get(k) is not None:
                data[k] = src[k]

    def _check_reactivation(self, old: dict) -> None:
        """cancelled -> sent is refused while another live order confirmation exists or the offer's PO differs."""
        offer_id = old.get("offer_id")
        if not offer_id:
            return
        for d in self.store.find("order_confirmations", offer_id=offer_id):
            if d["id"] != old["id"] and d.get("status") != "cancelled":
                raise ServiceError(409, f"The order confirmation {d.get('number') or 'draft'} already exists.")
        offer = self.store.get("offers", offer_id)
        if offer and (offer.get("po_number"), offer.get("po_date")) != (old.get("po_number"), old.get("po_date")):
            raise ServiceError(409, "The offer's PO differs from the one this order confirmation quotes.")

    def _check_invoice_transition(self, old: dict, doc: dict, coll: str = "invoices") -> None:
        """Status and date rules of an existing invoice (draft -> final -> sent/paid/cancelled; back only via reopen).

        An order confirmation follows the same rules without ``paid``, reopen and the invoice date-order rule N."""
        oc = coll == "order_confirmations"
        word = "order confirmation" if oc else "invoice"
        old_status = old.get("status") or "draft"
        new_status = doc.get("status") or old_status
        if new_status in ("accepted", "rejected"):
            raise ServiceError(
                422,
                "Invoices cannot be accepted or rejected."
                if not oc
                else "An order confirmation cannot be accepted or rejected.",
            )
        if oc and new_status == "paid":
            raise ServiceError(422, "An order confirmation cannot be paid.")
        if not oc and old.get(CANCELLED_UNSENT) and new_status != "cancelled":
            raise ServiceError(409, "The invoice is cancelled. Reopen it first.")
        if not old.get("number"):
            # only an unnumbered draft is forced to draft; legacy unnumbered sent/paid/cancelled keep their status
            doc["status"] = "draft" if old_status == "draft" else old_status
            return
        doc["status"] = new_status
        if new_status == "final" and old_status not in ("final", "draft"):  # a legacy numbered draft counts as final
            if oc:
                raise ServiceError(409, "A sent or cancelled order confirmation cannot go back to not sent.")
            raise ServiceError(409, 'Use "Back to not sent" (POST /api/invoices/{id}/reopen).')
        if oc and old_status == "cancelled" and new_status == "sent":
            self._check_reactivation(old)
        if new_status == "draft" and old_status != "draft":
            raise ServiceError(409, f"A numbered {word} cannot go back to draft.")
        old_day, new_day = _parse_date(old.get("date")), _parse_date(doc.get("date"))
        if old_day and new_day and old_day != new_day and old.get("kind") != "credit_note":
            numbering = NumberingService(self.store)
            period = numbering.date_change_allowed(coll, old["number"], old_day, new_day)
            if period:
                raise ServiceError(
                    409,
                    f"The number {old['number']} belongs to {period}; keep the date in that period or cancel the {word}.",
                )
            if not oc:  # rule N: invoices only
                err = numbering.date_order_error("invoices", old["number"], new_day, old.get("id"), old_day=old_day)
                if err:
                    raise err

    @staticmethod
    def _cancelled_unsent(doc: dict, old: dict) -> None:
        """The server-owned marker ``cancelled_unsent`` (docs/specs/alpha9-merge.md 1): a ``final`` invoice that is
        cancelled was never issued. A client can neither set nor clear it."""
        doc.pop(CANCELLED_UNSENT, None)
        if doc.get("status") == "cancelled" and (
            old.get(CANCELLED_UNSENT) or (old.get("status") or "draft") in ("draft", "final")
        ):
            doc[CANCELLED_UNSENT] = True

    def prepare_document(self, doc: dict, old: dict | None, coll: str = "invoices") -> dict:
        st = effective_settings(self.store.settings())
        if coll == "offers" and doc.get("status") == "final":
            raise ServiceError(422, "Offers have no status final.")
        if coll == "order_confirmations" and doc.get("status") in ("paid", "accepted", "rejected"):
            raise ServiceError(422, f"An order confirmation cannot be {doc['status']}.")
        for k in _IMPORT_FIELDS:  # owned by the importer: a client can neither forge nor drop them
            doc.pop(k, None)
        doc.pop("vat_date_override", None)  # set only by the automatic storno (ReviewApplier), never by a client
        if old:
            if "vat_date_override" in old:
                doc["vat_date_override"] = old["vat_date_override"]
            doc["number"] = old.get("number")  # numbers are only assigned via finalize
            if coll in ("invoices", "order_confirmations"):
                self._check_invoice_transition(old, doc, coll)
            elif not doc.get("status"):
                doc["status"] = old.get("status") or "draft"
            for k in _IMPORT_FIELDS:
                if k in old:
                    doc[k] = old[k]
            if coll == "invoices":
                self._cancelled_unsent(doc, old)
            if coll == "offers":  # the PO is owned by POST /offers/{id}/order
                for k in ("po_number", "po_date", "po_attachment"):
                    doc.pop(k, None)
                    if k in old:
                        doc[k] = old[k]
            doc["date"] = doc.get("date") or old.get("date") or _today()  # a document never loses its date
        else:
            doc["status"] = "draft"
            doc.pop("number", None)
            doc.pop(CANCELLED_UNSENT, None)
            if coll == "offers":  # the PO is owned by POST /offers/{id}/order, also on create
                for k in ("po_number", "po_date", "po_attachment"):
                    doc.pop(k, None)
            doc["date"] = doc.get("date") or _today()
        if not doc.get("template_id"):
            doc["template_id"] = st["default_template"]
        calc.doc_totals(doc, st)  # fills line amounts
        return {k: v for k, v in doc.items() if v is not None}

    def _check_project_exists(self, data: dict, old: dict | None) -> None:
        """A new or changed project reference must point to an existing project; an unchanged (legacy) one is left."""
        if "project_id" not in data:
            return
        pid = data["project_id"]
        if not pid or (old is not None and old.get("project_id") == pid):
            return
        if not _valid_id(pid) or not self.store.get("projects", pid):
            raise ServiceError(422, "Unknown project")

    def _project_usage(self, rid: str) -> list[tuple[int, str, str]]:
        """What still uses a project: (count, singular, plural) in the order of the refusal message."""
        find = self.store.find

        def count(coll: str) -> int:
            return len(find(coll, project_id=rid))

        scenarios = sum(
            1
            for sc in self.store.list("plan_scenarios")
            if any(pid == rid for _, pid in scenario_project_refs(sc.get("changes")))
        )
        running = [t for t in find("timers", project_id=rid) if t.get("running")]
        found = [
            (count("allocations"), "allocation", "allocations"),
            (count("tasks"), "task", "tasks"),
            (count("entries"), "time entry", "time entries"),
            (count("contracts"), "contract", "contracts"),
            (count("offers"), "offer", "offers"),
            (count("order_confirmations"), "order confirmation", "order confirmations"),
            (count("invoices"), "invoice", "invoices"),
            (count("expenses"), "expense", "expenses"),
            (count("incoming_offers"), "incoming offer", "incoming offers"),
            (count("trips"), "trip", "trips"),
            (scenarios, "planning scenario", "planning scenarios"),
            (len(running), "running timer", "running timers"),
        ]
        return [f for f in found if f[0]]

    def _refuse_used_project(self, rid: str) -> None:
        used = self._project_usage(rid)
        if used:
            parts = [f"{n} {one if n == 1 else many}" for n, one, many in used]
            names = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
            raise ServiceError(409, f"This project is still used by {names}; archive it instead.")

    def delete(self, me: dict, coll: str, rid: str):
        if coll == "invoices" and self.invoice_hook:
            return self.invoice_hook.delete_invoice(me, rid)
        return self.delete_stored(me, coll, rid)

    def delete_stored(self, me: dict, coll: str, rid: str):
        self._check(coll)
        old = self.store.get(coll, rid) if _valid_id(rid) else None
        if not old:
            return
        if coll == "invoices" and old.get("number"):  # gapless numbering: a numbered invoice is cancelled, not deleted
            raise ServiceError(
                409, "A numbered invoice cannot be deleted; cancel it instead (keeps the numbers gapless)"
            )
        if coll == "order_confirmations" and old.get("number"):
            raise ServiceError(
                409, "A numbered order confirmation cannot be deleted; cancel it instead (keeps the numbers gapless)"
            )
        sc = _scope(me, coll, "write")
        if sc != Scope.ALL:
            own = (
                sc == Scope.LIMITED
                and coll in OWN_COLLECTIONS
                and old.get("user_id") == me["id"]
                and not old.get("invoice_id")
            )
            if not own:
                raise ServiceError(403, "Forbidden")
        with self.store.transaction():
            if coll == "projects":
                self._refuse_used_project(rid)
                for t in self.store.find("timers", project_id=rid):  # legacy stopped timers: the row has no meaning
                    t.pop("project_id", None)
                    t.pop("task_id", None)
                    self.store.save("timers", t)
            if coll == "invoices":  # release billed time entries
                for e in self.store.list("entries"):
                    if e.get("invoice_id") == rid:
                        e.pop("invoice_id", None)
                        self.store.save("entries", e)
            if coll == "expenses":  # the scan row of a booked receipt goes with its expense (a re-upload works again)
                self.expense_hook.unpost(old, me)  # reversals only; 409 when a bill entry lies in a locked month
                self.store.delete_where("receipt_scans", expense_id=rid)
            self.store.delete(coll, rid)

    def list_users(self, me: dict) -> list[dict]:
        users = self.store.list("users")
        if rights.scope_for(me, "team") == Scope.ALL:
            return [public_user(u) for u in users]
        return [{"id": u["id"], "name": u.get("name"), "role": rights.normalize_role(u.get("role"))} for u in users]


_PROJECT_REF_COLLECTIONS = frozenset(
    {"entries", "contracts", "offers", "order_confirmations", "invoices", "tasks", "expenses"}
)
_DOCUMENT_COLLECTIONS = ("offers", "invoices", "order_confirmations")
_ENTRY_BILLING_FIELDS = ("rate", "invoice_id")
_MEMBER_PROJECT_KEYS = ("id", "name", "color", "status", "customer_id", "kind")


def _scope(me: dict, coll: str, op: rights.Op) -> Scope:
    return rights.scope_for(me, rights.COLLECTION_AREA[coll], op)


def _expense_view(expense: dict) -> dict:
    """An itemised bill with mixed VAT rates has ``vat_rate`` null. Storage drops NULLs, so the key is restored here
    (the API always states the field for itemised bills)."""
    if expense.get("lines") and "vat_rate" not in expense:
        return {**expense, "vat_rate": None}
    return expense


def _member_project_view(project: dict) -> dict:
    """Members see which projects exist for them, never rates, budgets or internal notes."""
    return {k: project[k] for k in _MEMBER_PROJECT_KEYS if k in project}


def _member_task_view(task: dict) -> dict:
    return {k: v for k, v in task.items() if k != "rate"}


def _valid_id(rid: str) -> bool:
    return bool(ID_RE.match(rid))


def _today() -> str:
    from datetime import date

    return date.today().isoformat()
