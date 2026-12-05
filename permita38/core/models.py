"""Typed records. `extra="allow"` keeps unknown fields so files written by newer versions or
other devices survive a round-trip through this version."""

import json
from datetime import date as _date
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StringConstraints,
    ValidationError,
    field_validator,
    model_serializer,
    model_validator,
)

from . import money
from . import validation as v
from .holidays import STATES
from .numbering import PatternError, parse_pattern


class Record(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str | None = None
    created: int | None = None
    updated: int | None = None


class Customer(Record):
    name: str
    customer_no: str | None = None
    street: str | None = None
    zip: str | None = None
    city: str | None = None
    country: str | None = None
    tax_number: str | None = None
    vat_id: str | None = None
    contact: str | None = None
    email: str | None = None
    phone: str | None = None
    notes: str | None = None
    rate: v.UnitPrice | None = None
    external_id: str | None = None
    import_batch: str | None = None


class Project(Record):
    name: str
    customer_id: str | None = None
    kind: str = "customer"
    rate: v.UnitPrice | None = None
    budget_hours: float | None = None
    status: str = "active"
    color: str | None = None
    notes: str | None = None
    offer_id: str | None = None
    start: str | None = None
    end: str | None = None
    extensions: list[dict] | None = None


class Task(Record):
    project_id: str
    name: str
    rate: v.UnitPrice | None = None


class Entry(Record):
    user_id: str | None = None
    date: str
    minutes: int
    project_id: str | None = None
    task_id: str | None = None
    note: str | None = None
    start: str | None = None
    end: str | None = None
    billable: bool = True
    invoice_id: str | None = None
    rate: v.UnitPrice | None = None


class Contract(Record):
    title: str
    customer_id: str | None = None
    project_id: str | None = None
    start: str
    end: str
    hours_per_week: float | None = None
    total_hours: float | None = None
    rate: v.UnitPrice | None = None
    status: str = "confirmed"
    user_ids: list[str] = []
    offer_id: str | None = None


class Absence(Record):
    user_id: str | None = None
    kind: str = "vacation"
    start: str
    end: str | None = None
    note: str | None = None


class ExpenseLine(BaseModel):
    """One line of an itemised bill (docs/specs/itemised-expenses.md). net/vat are derived by the server."""

    model_config = ConfigDict(extra="allow")
    description: str = ""
    gross: v.Money | None = None
    vat_rate: float | None = None
    net: v.Money | None = None
    vat: v.Money | None = None
    deductible: float = 100
    vat_deductible: float | None = None
    category: str | None = None


class Expense(Record):
    date: str
    net: v.Money
    vat: v.Money = 0
    vat_rate: float | None = None
    vendor: str | None = None
    description: str | None = None
    category: str | None = None
    project_id: str | None = None
    deductible: float = 100
    vat_deductible: float | None = None  # share of the input VAT that is reclaimed; None = same as `deductible`
    attachment: str | None = None
    external_id: str | None = None
    import_batch: str | None = None
    lines: list[ExpenseLine] | None = None  # itemised bill; absent for a classic single-amount expense
    trip_id: str | None = None  # the bill belongs to this business trip (its figures are not in the expense)
    trip_item_id: str | None = None  # the planned item of that trip this bill is booked against (or none)
    supplier_id: str | None = None  # docs/contracts/subcontractors.md; `vendor` is then the supplier's name (snapshot)
    allocation_id: str | None = None  # an external allocation of that supplier this bill is booked against
    reverse_charge: bool | None = None  # stored as sent; the VAT figures are not changed (open decision 6)
    paid_on: str | None = None  # docs/specs/receipt-scan.md: null = not given, counts as paid on the bill date `date`
    invoice_no: str | None = None  # the invoice number printed on the bill
    tax_treatment: str | None = None  # docs/specs/accounting.md 8.2; null reads as derived (section 16)
    service_date: str | None = None  # performance date (§ 13b); null reads as `date`
    bill_rev: int | None = None  # revision of the posted bill entry (server-owned; accounting.md 7, 9.4)
    pay_rev: int | None = None  # revision of the posted payment entry (server-owned)


class Line(BaseModel):
    model_config = ConfigDict(extra="allow")
    description: str = ""
    qty: float = 0
    unit: str | None = None
    price: v.UnitPrice = 0
    vat: float | None = None
    amount: v.Money | None = None


class Plan(BaseModel):
    model_config = ConfigDict(extra="allow")
    start: str | None = None
    end: str | None = None
    hours_per_week: float | None = None
    total_hours: float | None = None
    user_ids: list[str] = []
    rate: v.UnitPrice | None = None
    win_probability: float | None = None


class Payment(BaseModel):
    """One payment, refund or reversal of an invoice (docs/specs/credit-notes-payments.md 2.3 and 3). ``amount`` is
    signed: positive = money received, negative = money paid back. ``id`` is null for a legacy virtual payment."""

    model_config = ConfigDict(extra="allow")
    id: str | None = None
    document_id: str | None = None
    date: str | None = None
    amount: v.Money = 0
    kind: str = "payment"  # payment | refund | reversal
    method: str = "bank"
    note: str | None = None
    reverses_id: str | None = None
    created: int | None = None

    @field_validator("date", "amount", "created", mode="wrap")
    @classmethod
    def _lenient(cls, value: Any, handler: Any, info: Any) -> Any:
        """A stored malformed value must never fail a read: it reads as empty (date, created) or 0 (amount)."""
        try:
            return handler(value)
        except ValidationError:
            return 0.0 if info.field_name == "amount" else None


class CreditNoteSummary(BaseModel):
    """A credit note as listed on its invoice (``credit_notes`` of the invoice response)."""

    model_config = ConfigDict(extra="allow")
    id: str | None = None
    number: str | None = None  # null for write-offs (internal vouchers)
    date: str | None = None
    credit_kind: str | None = None
    gross: v.Money = 0
    reason: str | None = None


class IssuedRate(BaseModel):
    """One rate group of the issued snapshot (cent values are decimal strings in responses)."""

    model_config = ConfigDict(extra="allow")
    net: v.Money = 0
    vat: v.Money = 0
    gross: v.Money = 0


class IssuedCustomer(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str | None = None
    name: str | None = None
    vat_id: str | None = None
    country: str | None = None


class IssuedSnapshot(BaseModel):
    """The snapshot taken when an invoice is issued (accounting spec 9.1). Stored in integer cents and epoch seconds;
    responses show decimal strings and an ISO 8601 ``issued_at``. Never changed by a client."""

    model_config = ConfigDict(extra="allow")
    regime: str | None = None
    treatment: str | None = None
    rates: dict[str, IssuedRate] | None = None  # key = the rate in percent
    gross: v.Money | None = None
    perf: str | None = None
    customer: IssuedCustomer | None = None
    issued_at: str | None = None
    rules_version: str | None = None


class Document(Record):
    """An offer or an invoice."""

    number: str | None = None
    customer_id: str | None = None
    project_id: str | None = None
    status: str = "draft"
    date: str | None = None
    due_date: str | None = None
    valid_until: str | None = None
    paid_date: str | None = None
    service_from: str | None = None
    service_to: str | None = None
    title: str | None = None
    reference: str | None = None
    template_id: str | None = None
    language: str | None = None
    intro: str | None = None
    outro: str | None = None
    notes: str | None = None
    vat_rate: float | None = None
    lines: list[Line] = []
    plan: Plan | None = None
    offer_id: str | None = None
    po_number: str | None = None
    po_date: str | None = None
    po_attachment: str | None = None
    # set only by the document importer
    imported: bool | None = None
    original_number: str | None = None
    external_id: str | None = None
    import_batch: str | None = None
    totals_unverified: bool | None = None
    original_pdf: str | None = None
    # docs/specs/credit-notes-payments.md 2.3: stored by the accounting services, derived on output
    kind: str | None = None  # invoice | credit_note
    credit_kind: str | None = None
    corrects_id: str | None = None
    tax_treatment: str | None = None  # null reads as `standard`
    issued: IssuedSnapshot | None = None  # the snapshot taken when the invoice is issued
    paid_amount: v.Money | None = None
    credited_amount: v.Money | None = None
    open_amount: v.Money | None = None  # gross - credited - paid; negative = customer credit
    payments: list[Payment] | None = None
    credit_notes: list[CreditNoteSummary] | None = None
    creditable: dict[str, v.Money] | None = None  # per rate: the net still creditable


class Template(Record):
    name: str
    layout: str = "classic"
    accent: str = "#1f4e79"
    language: str = "de"
    show_logo: bool = True
    intro_offer: str | None = None
    outro_offer: str | None = None
    intro_order_confirmation: str | None = None
    outro_order_confirmation: str | None = None
    intro_invoice: str | None = None
    outro_invoice: str | None = None
    closing: str | None = None


class AuthInfo(BaseModel):
    model_config = ConfigDict(extra="allow")

    @model_serializer(mode="wrap")
    def _without_nulls(self, handler):
        return {k: val for k, val in handler(self).items() if val is not None}

    kind: Literal["session", "token"]
    token_id: str | None = Field(None, max_length=32)
    label: str | None = Field(None, max_length=80)
    read_only: bool | None = None
    expires_at: int | None = Field(None, ge=0, le=4_102_444_800 * 2)


class UserOut(Record):
    username: str | None = None
    name: str | None = None
    role: str | None = None
    weekly_hours: float | None = None
    workdays: list[int] | None = None
    default_rate: v.UnitPrice | None = None
    cost_rate: v.UnitPrice | None = None
    color: str | None = None
    tracking_start: str | None = None
    active: bool | None = None
    has_password: bool | None = None
    totp_enabled: bool | None = None
    permissions: dict[str, dict[str, Literal["none", "limited", "all"]]] | None = Field(
        None, description="read/write scope per area, derived from the role (never stored)"
    )
    work_start: str | None = None
    work_end: str | None = None
    timezone: str | None = None
    planning_warnings: list[dict] | None = Field(None, description="POST/PUT only: advisory, never stored")
    auth: AuthInfo | None = Field(
        None, description="how this request was authenticated (GET /auth/me only): a session or an API token"
    )


class UserIn(v.CheckedBody):
    model_config = ConfigDict(extra="ignore")
    id: str | None = None
    username: str = Field(max_length=64)
    name: v.Name
    role: Literal["boss", "employee", "accountant", "member"] = Field(
        "employee", description='"member" is the old name of "employee" and is still accepted'
    )
    password: str | None = Field(default=None, max_length=1000)
    weekly_hours: v.Hours = 40
    workdays: list[int] = Field(default=[0, 1, 2, 3, 4], min_length=1, max_length=7)
    default_rate: v.Rate | None = None
    cost_rate: v.Rate | None = None
    color: v.OptColor = None
    tracking_start: v.OptDate = None
    vacation_days_per_year: Annotated[float, Field(ge=0, le=366, allow_inf_nan=False)] | None = None
    vacation_carry_over: Annotated[float, Field(ge=0, le=366, allow_inf_nan=False)] | None = None
    active: bool = True
    work_start: v.OptTime = None  # working time used for calendar capacity (default 09:00)
    work_end: v.OptTime = None  # (default 17:00)
    timezone: v.OptTimeZone = None  # IANA zone of the working time (default Europe/Berlin)

    @field_validator("workdays")
    @classmethod
    def _workdays(cls, days: list[int]) -> list[int]:
        if any(d < 0 or d > 6 for d in days) or len(set(days)) != len(days):
            raise ValueError("must be unique weekday numbers 0 (Monday) to 6 (Sunday)")
        return sorted(days)


# ---------------------------------------------------------------- boss work limits (setting key work_limits.<user_id>)
_DayHours = Annotated[float, Field(ge=1, le=24, allow_inf_nan=False)]
_WeekHours = Annotated[float, Field(ge=1, le=168, allow_inf_nan=False)]


class WorkLimitsIn(v.CheckedBody):
    """The boss's own planning limits (S6); defaults as in the spec. Infos and warnings only, nothing is refused."""

    model_config = ConfigDict(extra="forbid")
    info_day: _DayHours = 10
    warn_day: _DayHours = 12
    max_day: _DayHours = 16
    info_week: _WeekHours = 60
    info_average: _WeekHours = 48

    @model_validator(mode="after")
    def _ordered(self):
        if not self.info_day <= self.warn_day <= self.max_day:
            raise ValueError("must satisfy info_day <= warn_day <= max_day")
        return self


class WorkLimits(BaseModel):
    model_config = ConfigDict(extra="allow")
    info_day: float = 10
    warn_day: float = 12
    max_day: float = 16
    info_week: float = 60
    info_average: float = 48
    stored: bool = False


#: tax inputs that moved into the personal tax profile; no longer settings
LEGACY_TAX_KEYS = ("social_monthly", "church_tax", "splitting", "other_income", "other_deductions")


class Settings(BaseModel):
    model_config = ConfigDict(extra="allow")
    company_name: str = ""
    owner_name: str = ""
    street: str = ""
    zip: str = ""
    city: str = ""
    email: str = ""
    phone: str = ""
    website: str = ""
    tax_number: str = ""
    vat_id: str = ""
    bank_name: str = ""
    iban: str = ""
    bic: str = ""
    logo: str | None = None
    company_type: str = "freiberufler"
    accounting: str = "eur"
    kleinunternehmer: bool = False
    vat_rate: float = 19
    state: str = ""
    hebesatz: float = 400
    default_rate: v.UnitPrice = 80
    payment_days: int = 14
    offer_valid_days: int = 30
    default_template: str = "classic"
    invoice_pattern: str = "RE-{year}-{n:04d}"
    offer_pattern: str = "AN-{year}-{n:04d}"
    credit_note_pattern: str = "RK-{year}-{n:04d}"
    credit_note_reset: str = "yearly"
    invoice_reset: str = "yearly"  # never | yearly | monthly (see core/numbering.py)
    offer_reset: str = "yearly"
    order_confirmation_pattern: str = "AB-{year}-{n:04d}"
    order_confirmation_reset: str = "yearly"
    numbering_shared: bool = False  # invoices and offers share one sequence
    planning_min_rate: v.UnitPrice = 0
    planning_default_win_probability: float = 100
    subcontractor_hint_hours_per_week: float = 30
    subcontractor_hint_weeks: int = 12
    customer_dominance_percent: float = 83
    # DATEV export (docs/specs/datev-export.md); lenient: a stored legacy string must not break the response
    datev_consultant_no: int | str | None = None
    datev_client_no: int | str | None = None
    datev_account_length: int | str = 4
    datev_label: str = ""


class TimelineAbsence(BaseModel):
    """One stored absence as the viewer may see it (``kind`` and ``label`` are null where the level hides them)."""

    model_config = ConfigDict(extra="allow")
    start: str
    end: str
    kind: str | None = None
    label: str | None = None


class TimelineAssignment(BaseModel):
    """An active employee allocation of one person (project and customer by name; null when gone)."""

    model_config = ConfigDict(extra="allow")
    id: str | None = None
    project_id: str | None = None
    project: str | None = None
    customer: str | None = None
    start: str
    end: str
    hours_per_week: float | None = None
    total_hours: float | None = None


class TimelinePerson(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    name: str | None = None
    color: str | None = None
    weekly_hours: float | None = None
    absences: list[TimelineAbsence] = []
    assignments: list[TimelineAssignment] = []


class TeamTimeline(BaseModel):
    """GET /api/team/timeline (docs/contracts/team-timeline.md)."""

    model_config = ConfigDict(extra="allow")
    level: str
    start: str
    end: str
    holidays: dict[str, str] = {}
    people: list[TimelinePerson] = []


class TimesheetPerson(BaseModel):
    model_config = ConfigDict(extra="allow")
    user_id: str | None = None
    name: str
    hours: float
    billable_hours: float
    unbilled_hours: float
    by_period: list[float] = []


class TimesheetTotal(BaseModel):
    model_config = ConfigDict(extra="allow")
    hours: float
    billable_hours: float
    unbilled_hours: float
    by_period: list[float] = []


class Timesheet(BaseModel):
    """GET /api/projects/{id}/timesheet (docs/specs/project-centric-planning.md, "Project time sheet")."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)
    project_id: str
    name: str | None = None
    from_: str | None = Field(None, alias="from")
    to: str | None = None
    group: str
    periods: list[str] = []
    people: list[TimesheetPerson] = []
    total: TimesheetTotal


# ======================================================================================================
# Strict request models. They accept exactly what is sane; the lenient classes above describe responses
# (a record stored by an older version or another device must never turn a *response* into an error).
# ======================================================================================================
DOC_STATUS = Literal["draft", "final", "sent", "accepted", "rejected", "paid", "cancelled"]


class CustomerIn(v.StrictRecord):
    name: v.Name
    customer_no: v.Short | None = None
    street: v.Short | None = None
    zip: Annotated[str, StringConstraints(max_length=20)] | None = None
    city: v.Short | None = None
    country: v.Short | None = None
    tax_number: Annotated[str, StringConstraints(max_length=50)] | None = None
    vat_id: Annotated[str, StringConstraints(max_length=30)] | None = None
    contact: v.Short | None = None
    email: Annotated[str, StringConstraints(max_length=254)] | None = None
    phone: Annotated[str, StringConstraints(max_length=50)] | None = None
    notes: v.Note | None = None
    rate: v.Rate | None = None


class ProjectIn(v.StrictRecord):
    name: v.Name
    customer_id: v.OptId = None
    kind: Literal["customer", "internal"] | None = None
    rate: v.Rate | None = None
    budget_hours: v.PositiveTotalHours | None = None
    status: Literal["active", "paused", "done", "archived"] = "active"
    color: v.OptColor = None
    notes: v.Note | None = None
    member_ids: v.IdList = []
    offer_id: v.OptId = None
    start: v.OptDate = None
    end: v.OptDate = None

    @model_validator(mode="before")
    @classmethod
    def _no_personal(cls, data: Any) -> Any:
        if isinstance(data, dict) and "personal" in data:
            raise ValueError("personal was removed; use kind (customer or internal)")
        return data

    @model_validator(mode="after")
    def _period(self):
        v.check_period(self.start, self.end, "project end")
        if self.kind is None:  # derived by the service on create; an update that omits it keeps the stored kind
            return self
        if self.kind == "customer" and not self.customer_id:
            raise ValueError("a customer project needs a customer_id")
        elif self.kind == "internal" and self.customer_id:
            raise ValueError("an internal project cannot have a customer_id")
        return self


class TaskIn(v.StrictRecord):
    project_id: v.ProjectId
    name: v.Name
    rate: v.Rate | None = None


class EntryIn(v.StrictRecord):
    user_id: v.OptId = None
    date: v.ISODate
    minutes: v.Minutes
    project_id: v.OptProjectId = None
    task_id: v.OptId = None
    note: v.Note | None = None
    start: v.OptTime = None
    end: v.OptTime = None
    billable: bool = True
    invoice_id: v.OptId = None
    rate: v.Rate | None = None


class ContractIn(v.StrictRecord):
    title: v.Name
    customer_id: v.OptId = None
    project_id: v.ProjectId
    start: v.ISODate
    end: v.ISODate
    hours_per_week: v.ContractHours | None = None
    total_hours: v.PositiveTotalHours | None = None
    rate: v.Rate | None = None
    status: Literal["confirmed", "done"] = "confirmed"
    user_ids: v.IdList = []
    offer_id: v.OptId = None

    @model_validator(mode="after")
    def _period(self):
        v.check_period(self.start, self.end)
        if (self.hours_per_week is None) == (self.total_hours is None):
            raise ValueError("give exactly one of hours_per_week and total_hours")
        return self


class AbsenceIn(v.StrictRecord):
    user_id: v.OptId = None
    kind: Literal["vacation", "holiday", "sick", "other"] = "vacation"
    start: v.ISODate
    end: v.OptDate = None
    note: v.Note | None = None

    @model_validator(mode="after")
    def _period(self):
        v.check_period(self.start, self.end)
        return self


class ExpenseLineIn(v.StrictRecord):
    """One line of an itemised bill. ``net`` and ``vat`` sent by a client are ignored (derived by the server)."""

    description: v.Desc = ""
    gross: v.NonNegAmount  # as printed on the bill, incl. VAT
    vat_rate: v.Percent
    deductible: v.Percent = 100
    vat_deductible: v.Percent | None = None
    category: v.Short | None = None

    @field_validator("gross")
    @classmethod
    def _whole_cents(cls, value: float) -> float:
        # decimal representation of the float (repr), never float arithmetic
        if Decimal(repr(value)) % Decimal("0.01") != 0:
            raise ValueError("must be a whole number of cents (a multiple of 0.01)")
        return value


# Fields the server owns: a client (also one that sends a whole record back) cannot set them. They are dropped
# silently before validation, so a round-tripped response is accepted and the stored value is never overwritten.
INTERNAL_EXPENSE_FIELDS = ("bill_rev", "pay_rev")
INTERNAL_TRIP_FIELDS = ("post_rev",)
INTERNAL_DOCUMENT_FIELDS = (
    "issued",
    "kind",
    "credit_kind",
    "corrects_id",
    "paid_amount",
    "credited_amount",
    "open_amount",
    "payments",
    "credit_notes",
    "creditable",
)


def _without(data: Any, names: tuple[str, ...]) -> Any:
    if isinstance(data, dict) and any(name in data for name in names):
        return {k: val for k, val in data.items() if k not in names}
    return data


class ExpenseIn(v.StrictRecord):
    date: v.ISODate
    net: v.NonNegAmount | None = None  # required without lines; with lines it is derived by the server
    vat: v.NonNegAmount = 0
    vat_rate: v.Percent | None = None
    vendor: v.Short | None = None
    description: v.Desc | None = None
    category: v.Short | None = None
    project_id: v.OptProjectId = None
    deductible: v.Percent = 100
    vat_deductible: v.Percent | None = None
    attachment: v.OptAttachment = None
    lines: Annotated[list[ExpenseLineIn], Field(max_length=v.MAX_EXPENSE_LINES)] | None = None
    trip_id: v.OptId = None
    trip_item_id: v.OptId = None  # a planned item of that trip (docs/specs/business-trips-wizard.md)
    supplier_id: v.OptId = None
    allocation_id: v.OptId = None
    reverse_charge: bool = False
    paid_on: v.OptDate = None  # null/empty = same as the bill date
    invoice_no: Annotated[str, StringConstraints(max_length=60)] | None = None
    tax_treatment: v.ExpenseTreatment | None = None  # docs/specs/accounting.md 8.2; null = derived by the server
    service_date: v.OptDate = None  # performance date for § 13b; null = same as the bill date

    @model_validator(mode="before")
    @classmethod
    def _drop_internal(cls, data: Any) -> Any:
        return _without(data, INTERNAL_EXPENSE_FIELDS)

    @model_validator(mode="after")
    def _net_or_lines(self):
        if not self.lines and self.net is None:
            raise ValueError("net is required for a bill without lines")
        if self.service_date and _date.fromisoformat(self.service_date) > _date.fromisoformat(self.date) + timedelta(
            days=366
        ):
            raise ValueError("service_date must not be more than 366 days after the bill date")
        return self


class ReceiptConfirmIn(ExpenseIn):
    """Saving a scanned receipt (docs/specs/receipt-scan.md): the expense plus the flags the user accepted."""

    accepted: Annotated[list[Literal["no_invoice_number", "total_differs"]], Field(max_length=2)] = []


class ReceiptScan(Record):
    """A scanned receipt: a flagged bill is not an expense until it is saved (lenient response model)."""

    status: str = "flagged"  # flagged | booked | known
    sha256: str | None = None
    invoice_key: str | None = None
    attachment: str | None = None
    filename: str | None = None
    engine: str | None = None
    draft: dict | None = None
    doc: dict | None = None
    flags: list | None = None
    expense_id: str | None = None
    created_by: str | None = None


_SCAN_RATES = (0, 5, 7, 16, 19)
ScanQty = Annotated[Decimal, Field(ge=-v.MAX_QTY, le=v.MAX_QTY, max_digits=18, decimal_places=6)]
ScanPrice = Annotated[Decimal, Field(ge=-v.MAX_MONEY, le=v.MAX_MONEY, max_digits=18, decimal_places=6)]


class DocumentScanLineIn(v.StrictRecord):
    description: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    quantity: ScanQty
    unit: Annotated[str, StringConstraints(max_length=30)] | None = None
    price: ScanPrice


class DocumentScanCustomerIn(v.StrictRecord):
    name: v.Name
    street: v.Short | None = None
    zip: Annotated[str, StringConstraints(max_length=20)] | None = None
    city: v.Short | None = None
    country: Annotated[str, StringConstraints(max_length=100)] | None = None
    vat_id: Annotated[str, StringConstraints(max_length=30)] | None = None
    email: Annotated[str, StringConstraints(max_length=254)] | None = None


class DocumentScanConfirmIn(v.StrictRecord):
    """Adding a scanned old offer or invoice (docs/specs/document-scan.md): the values the user checked."""

    kind: Literal["invoice", "offer"]
    number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
    date: v.ISODate
    due_date: v.OptDate = None
    valid_until: v.OptDate = None
    service_from: v.OptDate = None
    service_to: v.OptDate = None
    customer_id: v.OptId = None
    customer: DocumentScanCustomerIn | None = None
    vat_rate: Annotated[Decimal, Field(ge=0, le=100, max_digits=6, decimal_places=2)]
    lines: Annotated[list[DocumentScanLineIn], Field(min_length=1, max_length=200)]
    accept_totals_mismatch: bool = False  # needed when the lines do not give the printed totals

    @model_validator(mode="after")
    def _check(self):
        if (self.customer_id is None) == (self.customer is None):
            raise ValueError("give either customer_id or customer")
        if self.vat_rate not in _SCAN_RATES:
            raise ValueError("vat_rate must be one of 0, 5, 7, 16 or 19")
        v.check_period(self.service_from, self.service_to, "service period end")
        return self


class DocumentScan(Record):
    """A scanned old offer or invoice: a flagged one is not a document until it is added (lenient response model)."""

    status: str = "flagged"  # flagged | added | discarded | undone
    kind: str | None = None
    attachment: str | None = None
    filename: str | None = None
    engine: str | None = None
    draft: dict | None = None
    doc: dict | None = None
    flags: list | None = None
    notes: list | None = None
    record_coll: str | None = None
    record_id: str | None = None
    batch_id: str | None = None
    created_by: str | None = None


class LineIn(v.CheckedBody):
    model_config = ConfigDict(extra="allow")
    description: v.Desc = ""
    qty: v.Qty = 0
    unit: Annotated[str, StringConstraints(max_length=30)] | None = None
    price: v.Amount = 0
    vat: v.Percent | None = None
    amount: v.Amount | None = None  # ignored: always recomputed on the server


class PlanIn(v.CheckedBody):
    model_config = ConfigDict(extra="allow")
    start: v.OptDate = None
    end: v.OptDate = None
    hours_per_week: v.ContractHours | None = None
    total_hours: v.PositiveTotalHours | None = None
    user_ids: v.IdList = []
    rate: v.Rate | None = None
    win_probability: v.Percent | None = None

    @model_validator(mode="after")
    def _period(self):
        v.check_period(self.start, self.end)
        if self.hours_per_week is not None and self.total_hours is not None:
            raise ValueError("give at most one of hours_per_week and total_hours")
        return self


class ReopenIn(v.CheckedBody):
    """Reason for taking a numbered invoice back to "final" (not sent yet)."""

    model_config = ConfigDict(extra="forbid")
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class OrderIn(v.CheckedBody):
    """The customer's purchase order (PO) recorded on an offer."""

    model_config = ConfigDict(extra="forbid")
    po_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    po_date: v.ISODate
    po_attachment: v.OptAttachment = None


class DocumentIn(v.StrictRecord):
    """An offer or an invoice."""

    number: Annotated[str, StringConstraints(max_length=50)] | None = None
    customer_id: v.OptId = None
    project_id: v.OptProjectId = None
    status: DOC_STATUS | None = None  # omitted on an update: the old status stays (a new document starts as draft)
    date: v.OptDate = None
    due_date: v.OptDate = None
    valid_until: v.OptDate = None
    paid_date: v.OptDate = None
    service_from: v.OptDate = None
    service_to: v.OptDate = None
    title: v.Short | None = None
    reference: v.Short | None = None
    template_id: v.OptId = None
    language: Literal["", "de", "en"] | None = None
    intro: v.Note | None = None
    outro: v.Note | None = None
    notes: v.Note | None = None
    vat_rate: v.Percent | None = None
    lines: list[LineIn] = Field(default=[], max_length=v.MAX_LINES)
    plan: PlanIn | None = None
    offer_id: v.OptId = None
    po_number: v.Short | None = None
    po_date: v.OptDate = None
    po_attachment: v.OptAttachment = None

    @model_validator(mode="before")
    @classmethod
    def _drop_internal(cls, data: Any) -> Any:
        # an offer never has a tax treatment (InvoiceIn overrides this to keep it)
        return _without(data, (*INTERNAL_DOCUMENT_FIELDS, "tax_treatment"))

    @model_validator(mode="after")
    def _period(self):
        v.check_period(self.service_from, self.service_to, "service period end")
        return self


class InvoiceIn(DocumentIn):
    """The invoice body: an offer has no tax treatment (docs/specs/accounting.md 8, the column is on ``invoices`` only)."""

    tax_treatment: v.SalesTreatment | None = None  # null reads as `standard`; reserved values are refused

    @model_validator(mode="before")
    @classmethod
    def _drop_internal(cls, data: Any) -> Any:
        return _without(data, INTERNAL_DOCUMENT_FIELDS)


class PaymentIn(v.CheckedBody):
    """A payment or refund on an issued invoice (docs/specs/credit-notes-payments.md 3). The amount is positive; a
    refund is stored negative by the service."""

    date: v.ISODate
    amount: v.PaymentAmountIn
    kind: v.PaymentKindIn = "payment"
    method: v.PaymentMethod = "bank"
    note: Annotated[str, StringConstraints(max_length=200)] | None = None


class PaymentReverseIn(v.CheckedBody):
    """Reverse a payment entered by mistake; the date defaults to the payment date (service)."""

    date: v.OptDate = None
    note: Annotated[str, StringConstraints(max_length=200)] | None = None


class SettleDiscountIn(v.CheckedBody):
    """Settle an invoice with a cash discount: a discount credit note for the rest, then the payment."""

    date: v.ISODate
    amount_paid: v.PaymentAmountIn
    note: Annotated[str, StringConstraints(max_length=200)] | None = None


RateAmounts = Annotated[
    dict[v.RateKey, v.PositiveMoneyIn], BeforeValidator(v._unique_rate_keys), Field(max_length=v.MAX_CREDIT_RATES)
]


class CreditNoteIn(v.CheckedBody):
    """Issue a credit note on an invoice (docs/specs/credit-notes-payments.md 4). ``amounts`` maps a VAT rate to the
    net amount credited; it is required for ``partial`` and ignored by the service for the other kinds."""

    credit_kind: v.CreditNoteKindIn
    date: v.ISODate
    reason: Annotated[str, StringConstraints(min_length=1, max_length=500), AfterValidator(v._not_blank)]
    amounts: RateAmounts | None = None

    @model_validator(mode="after")
    def _amounts_for_partial(self):
        if self.credit_kind == "partial" and not self.amounts:
            raise ValueError("amounts is required for a partial credit note")
        return self


class TemplateIn(v.StrictRecord):
    name: v.Name
    layout: Literal["classic", "modern", "minimal"] = "classic"
    accent: v.Color = "#1f4e79"
    language: Literal["de", "en"] = "de"
    show_logo: bool = True
    intro_offer: v.Note | None = None
    outro_offer: v.Note | None = None
    intro_order_confirmation: v.Note | None = None
    outro_order_confirmation: v.Note | None = None
    intro_invoice: v.Note | None = None
    outro_invoice: v.Note | None = None
    closing: v.Short | None = None


TeamLevel = Literal["off", "away", "time-off", "full"]


class TeamTimelineVisibilityIn(v.StrictRecord):
    """``team_timeline_visibility`` of PUT /settings: the level per role. Only ``employee`` and ``accountant`` (the
    boss is always ``full``); any other key, the boss included, is rejected. A missing key keeps its value."""

    model_config = ConfigDict(extra="forbid")
    employee: TeamLevel = "away"
    accountant: TeamLevel = "off"


# ---------------------------------------------------------------- personal tax profile (settings key personal_tax)
_Count = v.StrictCount15


class ChildrenIn(v.StrictRecord):
    count: _Count = 0
    full_allowance: StrictBool = False
    pv_parent: StrictBool = False
    pv_children_under_25: _Count = 0


class HealthIn(v.StrictRecord):
    mode: Literal["gkv", "pkv", "none"] = "gkv"
    krankengeld: StrictBool = True
    zusatzbeitrag_percent: v.StrictPercent10 | None = None
    pkv_monthly: v.StrictMonthlyAmount = 0
    pkv_basis_monthly: v.StrictMonthlyAmount = 0
    pkv_care_monthly: v.StrictMonthlyAmount = 0
    pkv_employer_subsidy_monthly: v.StrictMonthlyAmount = 0

    @model_validator(mode="after")
    def _basis_within_premium(self):
        if self.pkv_basis_monthly > self.pkv_monthly:
            raise ValueError("pkv_basis_monthly must not exceed pkv_monthly")
        return self


class PensionIn(v.StrictRecord):
    mode: Literal["none", "statutory_income", "statutory_regular", "fixed"] = "none"
    fixed_monthly: v.StrictMonthlyAmount = 0


class UnemploymentIn(v.StrictRecord):
    mode: Literal["none", "voluntary", "voluntary_half"] = "none"


class EmploymentIn(v.StrictRecord):
    gross_year: v.StrictNonNegAmount
    sv_liable: StrictBool = True
    steuerklasse: v.StrictTaxClass | None = None
    bav_employee_year: v.StrictAmount100k = 0
    bav_employer_year: v.StrictAmount100k = 0
    vwl_employer_year: v.StrictAmount10k = 0
    werbungskosten_year: v.StrictNonNegAmount = 0
    withheld_year: v.StrictNonNegAmount | None = None


class PersonalTaxIn(v.StrictRecord):
    """PUT /settings/personal-tax: the whole profile (replaces the stored one)."""

    assessment: Literal["single", "joint"] = "single"
    church_tax_percent: v.StrictPercent15 = 0
    other_income_year: v.StrictNonNegAmount = 0
    other_deductions_year: v.StrictNonNegAmount = 0
    other_insurance_year: v.StrictNonNegAmount = 0
    children: ChildrenIn = Field(default_factory=ChildrenIn)
    health: HealthIn = Field(default_factory=HealthIn)
    pension: PensionIn = Field(default_factory=PensionIn)
    unemployment: UnemploymentIn = Field(default_factory=UnemploymentIn)
    employment: EmploymentIn | None = None


class PersonalTaxChildren(BaseModel):
    model_config = ConfigDict(extra="allow")
    count: int = 0
    full_allowance: bool = False
    pv_parent: bool = False
    pv_children_under_25: int = 0


class PersonalTaxHealth(BaseModel):
    model_config = ConfigDict(extra="allow")
    mode: str = "gkv"
    krankengeld: bool = True
    zusatzbeitrag_percent: float | None = None
    pkv_monthly: v.Money = 0
    pkv_basis_monthly: v.Money = 0
    pkv_care_monthly: v.Money = 0
    pkv_employer_subsidy_monthly: v.Money = 0


class PersonalTaxPension(BaseModel):
    model_config = ConfigDict(extra="allow")
    mode: str = "none"
    fixed_monthly: v.Money = 0


class PersonalTaxUnemployment(BaseModel):
    model_config = ConfigDict(extra="allow")
    mode: str = "none"


class PersonalTaxEmployment(BaseModel):
    model_config = ConfigDict(extra="allow")
    gross_year: v.Money = 0
    sv_liable: bool = True
    steuerklasse: int | None = None
    bav_employee_year: v.Money = 0
    bav_employer_year: v.Money = 0
    vwl_employer_year: v.Money = 0
    werbungskosten_year: v.Money = 0
    withheld_year: v.Money | None = None


class PersonalTax(BaseModel):
    """Response of the personal tax profile; ``stored`` is false when the defaults are shown."""

    model_config = ConfigDict(extra="allow")
    assessment: str = "single"
    church_tax_percent: float = 0
    other_income_year: v.Money = 0
    other_deductions_year: v.Money = 0
    other_insurance_year: v.Money = 0
    children: PersonalTaxChildren = Field(default_factory=PersonalTaxChildren)
    health: PersonalTaxHealth = Field(default_factory=PersonalTaxHealth)
    pension: PersonalTaxPension = Field(default_factory=PersonalTaxPension)
    unemployment: PersonalTaxUnemployment = Field(default_factory=PersonalTaxUnemployment)
    employment: PersonalTaxEmployment | None = None
    stored: bool = False
    warnings: list[str] | None = None


class SettingsIn(v.StrictRecord):
    """PUT /settings: any subset of the settings, each value checked."""

    company_name: v.Short = ""
    owner_name: v.Short = ""
    street: v.Short = ""
    zip: Annotated[str, StringConstraints(max_length=20)] = ""
    city: v.Short = ""
    email: Annotated[str, StringConstraints(max_length=254)] = ""
    phone: Annotated[str, StringConstraints(max_length=50)] = ""
    website: Annotated[str, StringConstraints(max_length=300)] = ""
    tax_number: Annotated[str, StringConstraints(max_length=50)] = ""
    vat_id: Annotated[str, StringConstraints(max_length=30)] = ""
    bank_name: v.Short = ""
    iban: Annotated[str, StringConstraints(max_length=40)] = ""
    bic: Annotated[str, StringConstraints(max_length=20)] = ""
    logo: v.OptAttachment = None
    company_type: Literal["freiberufler", "gewerbe", "gmbh"] = "freiberufler"
    accounting: Literal["eur", "accrual"] = "eur"
    kleinunternehmer: bool = False
    vat_rate: v.Percent = 19
    state: str = ""
    hebesatz: Annotated[float, Field(ge=0, le=1000, allow_inf_nan=False)] = 400
    default_rate: v.Rate = 80
    payment_days: Annotated[int, Field(ge=0, le=365)] = 14
    offer_valid_days: Annotated[int, Field(ge=0, le=365)] = 30
    default_template: v.Id = "classic"
    invoice_pattern: Annotated[str, StringConstraints(max_length=100)] = "RE-{year}-{n:04d}"
    offer_pattern: Annotated[str, StringConstraints(max_length=100)] = "AN-{year}-{n:04d}"
    credit_note_pattern: Annotated[str, StringConstraints(max_length=100)] = "RK-{year}-{n:04d}"
    credit_note_reset: Literal["never", "yearly", "monthly"] = "yearly"
    invoice_reset: Literal["never", "yearly", "monthly"] = "yearly"
    offer_reset: Literal["never", "yearly", "monthly"] = "yearly"
    order_confirmation_pattern: Annotated[str, StringConstraints(max_length=100)] = "AB-{year}-{n:04d}"
    order_confirmation_reset: Literal["never", "yearly", "monthly"] = "yearly"
    numbering_shared: bool = False
    planning_min_rate: v.Rate = 0
    planning_default_win_probability: v.Percent = 100
    subcontractor_hint_hours_per_week: Annotated[float, Field(ge=1, le=168, allow_inf_nan=False)] = 30
    subcontractor_hint_weeks: Annotated[int, Field(ge=1, le=104)] = 12
    customer_dominance_percent: Annotated[float, Field(ge=1, le=100, allow_inf_nan=False)] = 83
    datev_consultant_no: Annotated[int, Field(ge=1001, le=9999999)] | None = None
    datev_client_no: Annotated[int, Field(ge=1, le=99999)] | None = None
    datev_account_length: Annotated[int, Field(ge=4, le=8)] = 4
    datev_label: Annotated[str, StringConstraints(max_length=30)] = ""
    team_timeline_visibility: TeamTimelineVisibilityIn = TeamTimelineVisibilityIn()

    @model_validator(mode="before")
    @classmethod
    def _legacy_tax_keys_removed(cls, data):
        if isinstance(data, dict):
            for key in LEGACY_TAX_KEYS:
                if key in data:
                    raise ValueError(
                        f"{key} was removed; use the personal tax profile (PUT /api/settings/personal-tax)"
                    )
        return data

    @field_validator("state")
    @classmethod
    def _state(cls, value: str) -> str:
        if value not in STATES:
            raise ValueError("is not a German federal state code")
        return value

    @field_validator("invoice_pattern", "offer_pattern", "credit_note_pattern", "order_confirmation_pattern")
    @classmethod
    def _numbering_pattern(cls, value: str) -> str:
        try:
            parse_pattern(value, strict=False)  # stored legacy patterns must still round-trip
        except PatternError as e:
            raise ValueError(str(e)) from None
        return value


CalendarTitlePolicy = Literal["none", "redacted", "full"]


class CalendarIn(v.CheckedBody):
    """Connect a calendar: an https ICS link (``url``) or a file uploaded alongside these fields."""

    model_config = ConfigDict(extra="ignore")
    name: v.Name
    url: str | None = Field(default=None, max_length=2048)
    refresh_minutes: int = Field(default=360, ge=15, le=10080)
    title_policy: CalendarTitlePolicy = "none"
    all_day_blocks: bool = False
    include_keywords: list[v.Keyword] = Field(default=[], max_length=20)
    exclude_keywords: list[v.Keyword] = Field(default=[], max_length=20)
    busy_default: bool = True


class CalendarPatchIn(v.CheckedBody):
    model_config = ConfigDict(extra="ignore")
    name: v.Name | None = None
    refresh_minutes: int | None = Field(default=None, ge=15, le=10080)
    title_policy: CalendarTitlePolicy | None = None
    all_day_blocks: bool | None = None
    include_keywords: list[v.Keyword] | None = Field(default=None, max_length=20)
    exclude_keywords: list[v.Keyword] | None = Field(default=None, max_length=20)
    busy_default: bool | None = None


class CalendarOut(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    name: str | None = None
    kind: str | None = None
    url_masked: str | None = None  # the subscription address is a secret: only a masked form is returned
    refresh_minutes: int | None = None
    title_policy: str | None = None
    all_day_blocks: bool = False
    include_keywords: list[str] = []
    exclude_keywords: list[str] = []
    busy_default: bool = True
    last_fetched: int | None = None
    last_status: str | None = None
    last_error: str | None = None
    event_count: int = 0
    reupload_advised: bool = False  # an uploaded file whose stored period has run short: upload it again
    last_warnings: list[str] = []  # notes from the last import (unsupported rules, unknown zones ...), no user data


class CalendarEventOut(BaseModel):
    start: str
    end: str
    all_day: bool = False
    title: str | None = None  # only when the source's title policy allows it
    ooo: bool = False
    source_id: str | None = None
    source_name: str | None = None


# ---- planning: what-if changes and named scenarios -------------------------------------------------------------
class AbsenceChange(v.CheckedBody):
    """Changes one absence (``id`` given) or adds one (no ``id``). ``delete`` removes an existing one."""

    model_config = ConfigDict(extra="forbid")
    id: v.OptId = None
    delete: bool = False
    user_id: v.OptId = None
    kind: Literal["vacation", "holiday", "sick", "other"] = "vacation"
    start: v.OptDate = None
    end: v.OptDate = None

    @model_validator(mode="after")
    def _period(self):
        v.check_period(self.start, self.end)
        return self


class CommitmentChange(v.CheckedBody):
    """Overrides the period or hours of an existing contract or open offer. Omitted fields keep their value."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["contract", "offer"]
    id: v.Id
    start: v.OptDate = None
    end: v.OptDate = None
    hours_per_week: v.ContractHours | None = None
    total_hours: v.PositiveTotalHours | None = None

    @model_validator(mode="after")
    def _period(self):
        v.check_period(self.start, self.end)
        if self.hours_per_week is not None and self.total_hours is not None:
            raise ValueError("give at most one of hours_per_week and total_hours")
        return self


ALLOCATION_MAX_DAYS = 1830  # longest period of one allocation (about five years)


def _check_alloc_period(start: str | None, end: str | None) -> None:
    v.check_period(start, end)
    if (
        start
        and end
        and (datetime.strptime(end, "%Y-%m-%d") - datetime.strptime(start, "%Y-%m-%d")).days > ALLOCATION_MAX_DAYS
    ):
        raise ValueError(f"the period may be at most {ALLOCATION_MAX_DAYS} days")


class AllocationChange(v.CheckedBody):
    """What-if change of an employee allocation. ``id`` null = a new one; omitted fields keep the stored value."""

    model_config = ConfigDict(extra="forbid")
    id: v.OptId = None
    delete: bool = False
    user_id: v.OptId = None
    project_id: v.OptId = None  # never "unassigned": that scope is implicit
    start: v.OptDate = None
    end: v.OptDate = None
    hours_per_week: v.AllocHours | None = None
    total_hours: v.PositiveTotalHours | None = None

    @model_validator(mode="after")
    def _rules(self):
        _check_alloc_period(self.start, self.end)
        if self.hours_per_week is not None and self.total_hours is not None:
            raise ValueError("give at most one of hours_per_week and total_hours")
        if self.project_id == v.UNASSIGNED:
            raise ValueError("project_id must be a project")
        if self.delete and not self.id:
            raise ValueError("delete needs an id")
        if not self.id and not self.delete:
            missing = [k for k in ("user_id", "project_id", "start", "end") if getattr(self, k) is None]
            if self.hours_per_week is None and self.total_hours is None:
                missing.append("hours_per_week or total_hours")
            if missing:
                raise ValueError("a new allocation needs " + ", ".join(missing))
        return self


class ScenarioChanges(v.CheckedBody):
    model_config = ConfigDict(extra="forbid")
    absences: list[AbsenceChange] = Field(default=[], max_length=500)
    commitments: list[CommitmentChange] = Field(default=[], max_length=500)
    allocations: list[AllocationChange] = Field(default=[], max_length=500)


def scenario_project_refs(changes: Any) -> list[tuple[int, str]]:
    """``(position, project_id)`` of every ``changes.allocations[position].project_id`` of a saved planning scenario
    (the only place a scenario names a project). Accepts a dict or a JSON string; malformed values are skipped."""
    if isinstance(changes, str):
        try:
            changes = json.loads(changes)
        except ValueError:
            return []
    allocs = changes.get("allocations") if isinstance(changes, dict) else None
    if not isinstance(allocs, list):
        return []
    return [
        (i, a["project_id"])
        for i, a in enumerate(allocs)
        if isinstance(a, dict) and isinstance(a.get("project_id"), str) and a["project_id"]
    ]


class AllocationIn(v.CheckedBody):
    """An assignment: hours of one person (``user_id``) or subcontractor (``supplier_id``) given to one project for a
    period, as ``hours_per_week`` or as ``total_hours`` over the whole period. A subcontractor row needs a ``rate``."""

    model_config = ConfigDict(extra="forbid")
    user_id: v.OptId = None
    supplier_id: v.OptId = None
    project_id: v.Id  # never "unassigned": that scope is implicit
    start: v.ISODate
    end: v.ISODate  # end < start is a 409 of the service; a period beyond 1830 days is a 422
    hours_per_week: v.AllocHours | None = None
    total_hours: v.PositiveTotalHours | None = None
    rate: v.Rate | None = None

    @model_validator(mode="after")
    def _rules(self):
        if bool(self.user_id) == bool(self.supplier_id):
            raise ValueError("give exactly one of user_id and supplier_id")
        if (self.hours_per_week is None) == (self.total_hours is None):
            raise ValueError("give exactly one of hours_per_week and total_hours")
        if self.supplier_id and self.rate is None:
            raise ValueError("a subcontractor assignment needs a rate")
        if self.user_id and self.rate is not None:
            raise ValueError("an employee assignment has no rate")
        if self.project_id == v.UNASSIGNED:
            raise ValueError("project_id must be a project")
        if self.end >= self.start:
            _check_alloc_period(self.start, self.end)
        return self


class Allocation(BaseModel):
    """Response: an employee or (once the subcontractor feature exists) external allocation."""

    model_config = ConfigDict(extra="allow")
    id: str
    kind: Literal["employee", "external"]
    user_id: str | None = None
    supplier_id: str | None = None
    incoming_offer_id: str | None = None
    project_id: str
    contract_id: str | None = None
    customer_id: str | None = None
    start: str
    end: str
    hours_per_week: float | None = None
    total_hours: float | None = None
    rate: v.UnitPrice | None = None
    status: str = "active"
    cancelled_from: str | None = None
    cancel_reason: str | None = None
    created: int | None = None
    updated: int | None = None
    # response only
    project_name: str | None = None
    user_name: str | None = None
    supplier_name: str | None = None
    planned_hours: float | None = None
    planning_warnings: list[dict] | None = None  # only in POST/PUT answers
    # external allocations only (docs/contracts/subcontractors.md)
    planned_net: v.Money | None = None
    invoiced_net: v.Money | None = None
    open_net: v.Money | None = None
    offer_reference: str | None = None
    days: list[dict] | None = None  # GET /api/allocations/{allocation_id}


class TimerStartIn(v.CheckedBody):
    """Start the running timer of the current user (replaces a running one)."""

    project_id: v.OptProjectId = None
    task_id: v.OptId = None
    note: v.Note = ""


class TimerUpdateIn(v.CheckedBody):
    """Change project, task or note of the running timer; only the given fields change, the start time is kept."""

    model_config = ConfigDict(extra="forbid")

    project_id: v.OptProjectId = None
    task_id: v.OptId = None
    note: v.Note | None = None


class TimerStopIn(v.CheckedBody):
    """Stop the running timer and save it as a time entry; the note is optional.

    With discard=true the timer is reset and no entry is written.
    """

    model_config = ConfigDict(extra="forbid")

    note: v.Note | None = None
    discard: bool = False


class ScenarioIn(v.StrictRecord):
    name: v.Name
    changes: ScenarioChanges = ScenarioChanges()


class PlanScenario(Record):
    name: str
    user_id: str | None = None
    changes: dict = {}


# -- business trips (docs/specs/business-trips.md) -------------------------------------------------------------
TRIP_MAX_DAYS = 90
TRIP_MAX_PLACES = 20
TRIP_MAX_MILEAGE = 100
TRIP_MAX_LEGS = 60
TRIP_MAX_ITEMS = 100
TRIP_LEG_MODES = Literal["train", "flight", "car", "taxi", "bus", "other"]
TRIP_ITEM_CATEGORIES = Literal[
    "hotel",
    "train",
    "flight",
    "taxi",
    "other",
    "meals",
    "parking",
    "toll",
    "rental_car",
    "fuel",
    "local_transport",
    "baggage",
    "seat_booking",
    "visa",
    "event_ticket",
    "phone",
    "insurance",
    "tips",
    "fees",
    "gift",
]


class TripPlace(BaseModel):
    """The destination from a given day on (the first entry is the outbound destination)."""

    model_config = ConfigDict(extra="allow")
    from_date: str
    country: str
    city: str | None = None


class TripMeal(BaseModel):
    model_config = ConfigDict(extra="allow")
    date: str
    breakfast: bool = False
    lunch: bool = False
    dinner: bool = False


class TripMileage(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)
    date: str
    from_: str | None = Field(None, alias="from")
    to: str | None = None
    km: float
    purpose: str | None = None


class TripLeg(BaseModel):
    """One leg of the itinerary (docs/specs/business-trips-wizard.md, section 3)."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)
    depart: str
    from_: str | None = Field(None, alias="from")
    to: str | None = None
    country: str | None = None
    mode: str | None = None
    note: str | None = None


class TripItem(BaseModel):
    """A planned expense of the trip (docs/specs/business-trips-wizard.md, section 4); ``expected`` is planning only."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)
    id: str
    date: str
    date_to: str | None = None
    category: str | None = None
    from_: str | None = Field(None, alias="from")
    to: str | None = None
    text: str | None = None
    expected: v.Money | None = None


class TripReduction(BaseModel):
    model_config = ConfigDict(extra="allow")
    meal: Literal["breakfast", "lunch", "dinner"]
    amount: v.Money


class TripDay(BaseModel):
    """One calendar day of the trip (stored with the trip, returned by preview and the trip)."""

    model_config = ConfigDict(extra="allow")
    date: str
    country: str  # the country whose rate row was used (LU after fallback)
    city: str | None = None  # omitted when the place has no city
    absence_hours: float
    base: v.Money
    reductions: list[TripReduction] = []
    amount: v.Money
    note: str = ""


class TripBills(BaseModel):
    """The linked bills (expenses with this trip_id): count and sums of their net and VAT."""

    count: int = 0
    net: v.Money = 0
    vat: v.Money = 0


class TripChecklistItem(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    label: str
    hint: str
    state: Literal["added", "open", "not_needed"]
    count: int = 0
    sum: v.Money = 0


class TripFigures(BaseModel):
    """Computed figures; the same numbers the trip stores, preview returns them without saving."""

    model_config = ConfigDict(extra="allow")
    days: list[TripDay] = []
    allowance_total: v.Money = 0
    mileage_km: float = 0
    mileage_rate: v.UnitPrice | None = None
    mileage_total: v.Money = 0
    rules_version: str | None = None


class Trip(Record):
    user_id: str | None = None
    title: str | None = None
    purpose: str | None = None
    customer_id: str | None = None
    project_id: str | None = None
    start: str | None = None
    end: str | None = None
    origin: str | None = None
    destination: str | None = None
    destination_country: str | None = None
    places: list[TripPlace] = []
    meals_provided: list[TripMeal] = []
    mileage: list[TripMileage] = []
    itinerary: list[TripLeg] = []
    items: list[TripItem] = []
    not_needed: list[str] = []
    cost_centre: Literal["project", "general"] | None = None
    status: Literal["draft", "final"] = "draft"
    allowance_total: v.Money | None = None
    mileage_km: float | None = None
    mileage_total: v.Money | None = None
    mileage_rate: v.UnitPrice | None = None
    rules_version: str | None = None
    days: list[TripDay] = []
    bills: TripBills | None = None  # response-only, computed on every read
    checklist: list[TripChecklistItem] | None = None  # response-only, computed on every read
    items_expected_total: v.Money | None = None  # response-only: sum of the items' expected (planning only)
    items_actual_total: v.Money | None = None  # response-only: gross of all linked bills (planned and unplanned)
    post_rev: int | None = None  # server-owned: the highest journal revision posted (docs/specs/accounting.md 9.5)


class TripPlaceIn(v.StrictRecord):
    from_date: v.ISODate
    country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]  # ISO 3166-1 alpha-2, e.g. DE, AT
    city: v.Short | None = None


class TripMealIn(v.StrictRecord):
    date: v.ISODate
    breakfast: bool = False
    lunch: bool = False
    dinner: bool = False


class TripMileageIn(v.StrictRecord):
    date: v.ISODate
    from_: v.Short | None = Field(None, alias="from")
    to: v.Short | None = None
    km: Annotated[float, Field(ge=0.1, le=5000, allow_inf_nan=False)]
    purpose: v.Short | None = None

    @field_validator("km")
    @classmethod
    def _one_decimal(cls, value: float) -> float:
        if Decimal(repr(value)) % Decimal("0.1") != 0:
            raise ValueError("must have at most one decimal place (0.1 km)")
        return value


class TripLegIn(v.StrictRecord):
    depart: v.LocalDateTime
    from_: v.Short = Field(alias="from")
    to: v.Short
    country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")] | None = None
    mode: TRIP_LEG_MODES | None = None
    note: v.Short | None = None


def _whole_cents_expected(value: float | None) -> float | None:
    if value is not None and Decimal(repr(value)) % Decimal("0.01") != 0:
        raise ValueError("must be a whole number of cents (a multiple of 0.01)")
    return value


class TripItemIn(v.StrictRecord):
    id: v.OptId = None  # generated by the server when missing; kept on PUT
    date: v.ISODate
    date_to: v.OptDate = None
    category: TRIP_ITEM_CATEGORIES
    from_: v.Short | None = Field(None, alias="from")
    to: v.Short | None = None
    text: v.Short
    expected: Annotated[v.NonNegAmount | None, AfterValidator(_whole_cents_expected)] = None


class TripIn(v.StrictRecord):
    """A business trip. Figures (allowance, mileage, days) are computed by the server, never taken from the client."""

    title: v.Short | None = None
    purpose: v.Name
    customer_id: v.OptId = None
    project_id: v.OptProjectId = None
    origin: v.Short | None = None  # start place of the trip (docs/specs/business-trips-wizard.md, section 2)
    destination: v.Short | None = None
    destination_country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")] | None = None
    start: v.LocalDateTime
    end: v.LocalDateTime
    places: Annotated[list[TripPlaceIn], Field(max_length=TRIP_MAX_PLACES)] = []
    meals_provided: Annotated[list[TripMealIn], Field(max_length=90)] = []
    mileage: Annotated[list[TripMileageIn], Field(max_length=TRIP_MAX_MILEAGE)] = []
    itinerary: Annotated[list[TripLegIn], Field(max_length=TRIP_MAX_LEGS)] = []
    items: Annotated[list[TripItemIn], Field(max_length=TRIP_MAX_ITEMS)] = []
    not_needed: Annotated[list[v.Short], Field(max_length=20)] = []
    cost_centre: Literal["project", "general"] | None = None
    status: Literal["draft", "final"] = "draft"

    @model_validator(mode="before")
    @classmethod
    def _drop_internal(cls, data: Any) -> Any:
        return _without(data, INTERNAL_TRIP_FIELDS)

    @model_validator(mode="after")
    def _period(self):
        from .trips_calc import effective_last  # an end of exactly 00:00 belongs to the day before

        start = datetime.strptime(self.start, "%Y-%m-%dT%H:%M")
        end = datetime.strptime(self.end, "%Y-%m-%dT%H:%M")
        if end <= start:
            raise ValueError("end must be after start")
        last = effective_last(start, end)
        days = (last - start.date()).days + 1
        if days > TRIP_MAX_DAYS:
            raise ValueError(f"a trip may cover at most {TRIP_MAX_DAYS} calendar days (this one covers {days})")
        for meal in self.meals_provided:
            if not start.date().isoformat() <= meal.date <= last.isoformat():
                raise ValueError(f"meal date {meal.date} is outside the trip")
        for row in self.mileage:
            if not start.date().isoformat() <= row.date <= last.isoformat():
                raise ValueError(f"mileage date {row.date} is outside the trip")
        for leg in self.itinerary:
            if not start <= datetime.strptime(leg.depart, "%Y-%m-%dT%H:%M") <= end:
                raise ValueError(f"itinerary leg departing {leg.depart} is outside the trip")
        # the stored order is by departure; a stable sort keeps the order of legs departing at the same time
        self.itinerary = sorted(self.itinerary, key=lambda leg: leg.depart)
        for item in self.items:
            if item.date_to is not None and item.date_to < item.date:
                raise ValueError("item date_to is before date")
        ids = [item.id for item in self.items if item.id]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate trip item id")
        if self.cost_centre == "project" and not (self.project_id or self.customer_id):
            raise ValueError("Choose a customer or project, or general")
        return self


class ExportRequest(v.CheckedBody):
    """Options of POST /api/data/export (docs/contracts/data-export.md). Unknown fields are refused."""

    model_config = ConfigDict(extra="forbid")

    scope: Literal["full", "master_data"] = "full"
    include_accounts: bool = False
    include_attachments: bool = True

    @model_validator(mode="after")
    def _master_data_is_plain(self) -> "ExportRequest":
        if self.scope == "master_data" and (self.include_accounts or "include_attachments" in self.model_fields_set):
            raise ValueError("include_accounts and include_attachments cannot be used with scope master_data")
        return self


# ---------------------------------------------------------------- API tokens (docs/contracts/api-tokens.md)
API_TOKEN_MAX_ACTIVE = 20
API_TOKEN_LABEL_MAX = 80
API_TOKEN_MAX_DAYS = 365
API_TOKEN_DEFAULT_DAYS = 90
EPOCH_MAX = 4_102_444_800  # 2100-01-01


def _token_label(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be empty")
    if len(value) > API_TOKEN_LABEL_MAX:
        raise ValueError(f"must be at most {API_TOKEN_LABEL_MAX} characters")
    if any(ord(c) < 32 or ord(c) == 127 or 0x80 <= ord(c) < 0xA0 for c in value):
        raise ValueError("must not contain control characters")
    return value


class ApiTokenCreateIn(v.CheckedBody):
    """Create an API token for the signed-in user (the secret is in the response, once)."""

    model_config = ConfigDict(extra="forbid")
    label: Annotated[str, Field(max_length=400), AfterValidator(_token_label)]
    expires_in_days: Annotated[StrictInt, Field(ge=1, le=API_TOKEN_MAX_DAYS)] = API_TOKEN_DEFAULT_DAYS
    read_only: StrictBool = True


class ApiTokenOut(BaseModel):
    """A token as listed: never the secret and never the hash."""

    model_config = ConfigDict(extra="allow")
    id: str = Field(max_length=32)
    user_id: str = Field(max_length=32)
    label: str = Field(max_length=400)
    hint: str = Field(max_length=16)
    read_only: bool
    created: int
    expires_at: int
    last_used_at: int | None = None
    revoked_at: int | None = None
    status: Literal["active", "expired", "revoked"]
    owner_name: str | None = Field(None, max_length=400, description="only with ?all=true")


class ApiTokenCreated(BaseModel):
    token: str = Field(description="the secret, shown only in this response", max_length=64)
    item: ApiTokenOut


class RevokeAllResult(BaseModel):
    revoked: int


class AuditEntryOut(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str = Field(max_length=32)
    at: int
    token_id: str = Field(max_length=32)
    user_id: str = Field(max_length=32)
    method: str = Field(max_length=16)
    route: str = Field(max_length=255)
    status: int


class AuditPage(BaseModel):
    items: list[AuditEntryOut]
    next: int | None = Field(None, description="`before` value for the next page, null at the end")
    next_id: str | None = Field(None, description="`before_id` value for the next page (with `next`), null at the end")


# ---- suppliers, subcontractors and incoming offers (docs/contracts/subcontractors.md) ------------------------
SupplierKind = Literal["company", "person", "person-capacity"]
VatMode = Literal["domestic", "eu_reverse_charge", "third_country_reverse_charge", "small_business"]
CAPACITY_FIELDS = ("weekly_hours", "workdays", "rate", "unavailable")


class UnavailableIn(v.CheckedBody):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    start: v.ISODate = Field(alias="from")
    end: v.ISODate = Field(alias="to")
    note: v.Short | None = None

    @model_validator(mode="after")
    def _period(self):
        v.check_period(self.start, self.end)
        return self


class SupplierIn(v.StrictRecord):
    name: v.Name
    supplier_no: v.Short | None = None  # a duplicate is a warning
    kind: SupplierKind = "company"
    active: bool = True
    street: v.Short | None = None
    zip: Annotated[str, StringConstraints(max_length=20)] | None = None
    city: v.Short | None = None
    country: v.Country = "DE"
    vat_id: Annotated[str, StringConstraints(max_length=30)] | None = None
    tax_number: Annotated[str, StringConstraints(max_length=50)] | None = None
    vat_mode: VatMode | None = None  # omitted: derived from the country and stored
    contact: v.Short | None = None
    email: Annotated[str, StringConstraints(max_length=254)] | None = None
    phone: Annotated[str, StringConstraints(max_length=50)] | None = None
    notes: v.Note | None = None
    iban: v.Iban = None
    bic: Annotated[str, StringConstraints(max_length=11)] | None = None
    bank_name: v.Short | None = None
    payment_terms_days: v.PayDays | None = None
    payment_terms_note: v.Short | None = None
    tags: v.Tags = []
    # capacity attributes: only for kind "person-capacity"
    weekly_hours: v.Hours | None = None
    workdays: v.Weekdays | None = None
    rate: v.Rate | None = None
    unavailable: Annotated[list[UnavailableIn], Field(max_length=50)] = []
    login_user_id: None = None  # reserved; any non-null value is 422

    @model_validator(mode="after")
    def _capacity(self):
        if self.kind == "person-capacity":
            if not self.weekly_hours:
                raise ValueError("weekly_hours is required (and above 0) for a subcontractor")
        else:
            given = [k for k in CAPACITY_FIELDS if getattr(self, k) not in (None, [])]
            if given:
                raise ValueError("capacity fields are only for kind person-capacity: " + ", ".join(given))
        return self


class Supplier(Record):
    """Lenient response."""

    name: str
    supplier_no: str | None = None
    kind: str = "company"
    active: bool = True
    street: str | None = None
    zip: str | None = None
    city: str | None = None
    country: str | None = None
    vat_id: str | None = None
    tax_number: str | None = None
    vat_mode: str | None = None
    contact: str | None = None
    email: str | None = None
    phone: str | None = None
    notes: str | None = None
    iban: str | None = None
    bic: str | None = None
    bank_name: str | None = None
    payment_terms_days: int | None = None
    payment_terms_note: str | None = None
    tags: list[str] = []
    weekly_hours: float | None = None
    workdays: list[int] | None = None
    rate: v.UnitPrice | None = None
    unavailable: list[dict] | None = None
    login_user_id: str | None = None
    external_id: str | None = None
    import_batch: str | None = None


class SupplierResult(Supplier):
    sanity_warnings: list[dict] | None = None  # POST/PUT only


class SupplierLimited(BaseModel):
    """The employee's view of a supplier."""

    id: str
    name: str
    kind: str
    tags: list[str] = []
    active: bool = True


class IncomingLineIn(v.CheckedBody):
    model_config = ConfigDict(extra="forbid")
    description: v.Desc = ""
    quantity: v.NonNegQty
    unit: Literal["h", "flat"]
    unit_price: v.NonNegAmount


INCOMING_MAX_DAYS = 1830


class IncomingPlanIn(v.CheckedBody):
    model_config = ConfigDict(extra="forbid")
    start: v.ISODate
    end: v.ISODate
    hours_per_week: v.AllocHours | None = None
    total_hours: v.PositiveTotalHours | None = None

    @model_validator(mode="after")
    def _rules(self):
        _check_alloc_period(self.start, self.end)
        return self


class IncomingOfferIn(v.StrictRecord):
    supplier_id: v.Id
    reference: v.Short | None = None
    title: v.Short | None = None
    received_on: v.ISODate
    valid_until: v.OptDate = None
    lines: Annotated[list[IncomingLineIn], Field(min_length=1, max_length=50)]
    vat_rate: Literal[0, 5, 7, 16, 19] | None = None
    vat_mode: VatMode | None = None
    plan: IncomingPlanIn | None = None
    project_id: v.OptProjectId = None
    contract_id: v.OptId = None
    attachment: v.OptAttachment = None
    decision_note: v.Note | None = None
    notes: v.Note | None = None

    @model_validator(mode="after")
    def _period(self):
        if self.valid_until and self.valid_until < self.received_on:
            raise ValueError("valid_until must not be before received_on")
        return self


class IncomingOffer(Record):
    """Lenient response."""

    supplier_id: str
    supplier_name: str | None = None
    reference: str | None = None
    title: str | None = None
    received_on: str
    valid_until: str | None = None
    lines: list[dict] = []
    hours: float = 0.0
    net_total: v.Money | None = None
    vat_rate: float | None = None
    vat: v.Money | None = None
    gross_total: v.Money | None = None
    vat_mode: str | None = None
    plan: dict | None = None
    project_id: str | None = None
    project_name: str | None = None
    contract_id: str | None = None
    customer_id: str | None = None
    attachment: str | None = None
    status: str = "received"
    effective_status: str = "received"
    status_changed_at: str | None = None
    decided_by: str | None = None
    decision_note: str | None = None
    allocation_id: str | None = None
    notes: str | None = None
    external_id: str | None = None
    import_batch: str | None = None
    planning_warnings: list[dict] | None = None  # POST/PUT only


class AcceptIn(v.CheckedBody):
    model_config = ConfigDict(extra="forbid")
    confirm_expired: bool = False
    confirm_warnings: Annotated[list[Annotated[str, StringConstraints(max_length=80)]], Field(max_length=20)] = []
    project_id: v.OptProjectId = None
    contract_id: v.OptId = None
    decision_note: v.Note | None = None


class RejectIn(v.CheckedBody):
    model_config = ConfigDict(extra="forbid")
    reason: v.Note | None = None


class CancelAllocationIn(v.CheckedBody):
    model_config = ConfigDict(extra="forbid")
    effective_from: v.ISODate
    reason: v.Short | None = None


class AdoptVendorItemIn(v.CheckedBody):
    model_config = ConfigDict(extra="forbid")
    vendors: Annotated[
        list[Annotated[str, StringConstraints(min_length=1, max_length=200)]], Field(min_length=1, max_length=50)
    ]
    supplier_id: v.OptId = None
    create: SupplierIn | None = None

    @model_validator(mode="after")
    def _one_of(self):
        if bool(self.supplier_id) == (self.create is not None):
            raise ValueError("give exactly one of supplier_id and create")
        return self


class AdoptVendorsIn(v.CheckedBody):
    model_config = ConfigDict(extra="forbid")
    dry_run: bool = True
    items: Annotated[list[AdoptVendorItemIn], Field(min_length=1, max_length=200)]


# ---------------------------------------------------------------------------------------------------------------------
# Accounting journal, fiscal years, VAT returns and ZM (docs/specs/accounting.md 4, 7a, 8.1, 9.8, 11, 16, 18;
# ustva.md "Data model" and "API"; zm.md "Records" and "API"). Models only; the services follow.
# Sign convention of every journal amount: DEBIT POSITIVE, CREDIT NEGATIVE (like ``amount_cents``), so an entry balances
# when its amounts sum to 0. Responses carry money as decimal strings; the stored ``*_cents`` integers are converted.
# ---------------------------------------------------------------------------------------------------------------------


def _cents_to_money(cents: Any) -> Decimal | None:
    """A stored cents value (int, numeric string, float-like) as exact euros; only an unparseable value gives None."""
    if isinstance(cents, bool) or cents is None:
        return None
    try:
        return money.dec(cents, default=None).scaleb(-2)
    except ValueError:
        return None


def _from_cents(data: Any, pairs: dict[str, str]) -> Any:
    """Stored ``<name>_cents`` (int) -> ``<name>`` (Money). A value already given under the new name is kept."""
    if not isinstance(data, dict) or not any(k in data for k in pairs):
        return data
    out = dict(data)
    for old, new in pairs.items():
        if old in out:
            cents = out.pop(old)
            if new not in out:
                out[new] = _cents_to_money(cents)
    return out


class FiscalYearIn(v.CheckedBody):
    """Open a fiscal year (accounting.md 4). Rules that need the company type (GmbH must use accrual) and 'a change only
    before the first entry' are service rules."""

    year: v.FiscalYearNo
    chart: v.Chart
    income_basis: v.IncomeBasis
    vat_basis: v.VatBasis = "soll"
    vat_frequency: v.VatFrequency = "month"
    dauerfrist: StrictBool = False
    small_business: StrictBool = False
    vat_regular_from: v.OptDate = None

    @model_validator(mode="after")
    def _regular_from(self):
        if self.vat_regular_from:
            if not self.small_business:
                raise ValueError("vat_regular_from needs small_business")
            if int(self.vat_regular_from[:4]) != self.year:
                raise ValueError("vat_regular_from must lie in the fiscal year")
        return self


class FiscalYear(Record):
    year: int
    chart: str | None = None
    income_basis: str | None = None
    vat_basis: str | None = None
    vat_frequency: str | None = None
    dauerfrist: bool | None = None
    small_business: bool | None = None
    vat_regular_from: str | None = None
    rules_version: str | None = None
    opened_at: int | None = None
    opened_by: str | None = None
    closed_at: int | None = None
    closed_by: str | None = None
    closing_hash: str | None = None
    closing_entry_no: int | None = None


class JournalLine(BaseModel):
    """One debit (positive) or credit (negative) of an entry. ``amount_cents`` / ``tax_base_cents`` are accepted from
    storage and answered as decimal strings ``amount`` / ``tax_base``."""

    model_config = ConfigDict(extra="allow")
    id: str | None = None
    entry_id: str | None = None
    line_no: int | None = None
    role: str | None = None
    account: str
    amount: v.Money = 0
    tax_key: str | None = None
    tax_kind: str | None = None
    tax_rate: str | None = None
    tax_base: v.Money | None = None
    vat_date: str | None = None
    income_date: str | None = None
    open_item_id: str | None = None
    treatment: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _cents(cls, data: Any) -> Any:
        return _from_cents(data, {"amount_cents": "amount", "tax_base_cents": "tax_base"})


class JournalEntry(Record):
    fiscal_year: int | None = None
    entry_no: int | None = None
    document_date: str | None = None
    booking_date: str | None = None
    event: str | None = None
    event_key: str | None = None
    source_coll: str | None = None
    source_id: str | None = None
    source_number: str | None = None
    reverses_id: str | None = None
    reversed_by: str | None = None  # id of the reversal of this entry (computed in the journal listing, not stored)
    counterparty_id: str | None = None
    cp_vat_id: str | None = None
    cp_country: str | None = None
    text: str | None = None
    origin: str | None = None  # auto | manual | opening
    created_at: int | None = None
    created_by: str | None = None
    prev_hash: str | None = None
    hash: str | None = None
    warnings: list[str] = []  # VAT drift warnings (not hashed)
    lines: list[JournalLine] = []


class ManualLineIn(v.StrictRecord):
    """One line of a manual entry. ``amount`` is signed: debit positive, credit negative; a zero amount is only allowed
    on a ``base_only`` line (statistical). Exactly one of ``account`` and ``role``."""

    account: v.AccountNo | None = None
    role: v.RoleName | None = None
    amount: v.MoneyIn
    tax_key: v.TaxKeyName | None = None
    tax_kind: v.TaxKind | None = None
    tax_rate: v.TaxRateText | None = None
    tax_base: v.MoneyIn | None = None  # in the sign of the VAT effect (accounting.md 6)
    vat_date: v.OptDate = None
    income_date: v.OptDate = None

    @model_validator(mode="after")
    def _rules(self):
        if bool(self.account) == bool(self.role):
            raise ValueError("give exactly one of account and role")
        taxed = self.tax_key is not None and self.tax_key != "NONE"
        if not taxed and (self.tax_kind or self.tax_base is not None or self.tax_rate or self.vat_date):
            raise ValueError("tax_kind, tax_rate, tax_base and vat_date need a tax_key other than NONE")
        if taxed:
            if self.tax_kind is None:
                raise ValueError("a line with a tax_key needs tax_kind")
            if not self.vat_date:
                raise ValueError("a line with a tax_key needs vat_date")
            if self.tax_kind in ("tax", "base_only") and self.tax_base is None:
                raise ValueError("a tax or base_only line needs tax_base")
        if self.amount == 0 and self.tax_kind != "base_only":
            raise ValueError("amount must not be 0 (except on a base_only line)")
        return self


class ManualEntryIn(v.CheckedBody):
    """A free, balanced entry (accounting.md 9.8): at least two lines, amounts sum to 0, text required."""

    date: v.ISODate  # document date; the service books it on max(date, first open day)
    text: v.EntryText
    lines: Annotated[list[ManualLineIn], Field(min_length=2, max_length=200)]

    @model_validator(mode="after")
    def _balanced(self):
        if sum((line.amount for line in self.lines), Decimal(0)) != 0:
            raise ValueError("the entry is not balanced: the amounts must sum to 0 (debit positive, credit negative)")
        return self


class EntryReverseIn(v.CheckedBody):
    date: v.OptDate = None
    text: Annotated[str, StringConstraints(max_length=200)] | None = None


class PeriodLockIn(v.CheckedBody):
    """Lock a month (and, by the service's order rule, every earlier one)."""

    year: v.FiscalYearNo
    month: v.MonthNo


class YearCloseProvisionIn(v.CheckedBody):
    """A tax provision the user confirms for the year closing (accounting.md 9.7, 13): ``amount`` is the estimate
    already net of the prepayments expensed in the year."""

    kind: Literal["trade_tax", "corporate_tax"]
    amount: v.PositiveMoneyIn


class YearCloseIn(v.CheckedBody):
    """Close a fiscal year (accounting.md 13). Accrual: the provisions the user confirms are posted first; EÜR takes
    none. At most one provision per kind."""

    provisions: Annotated[list[YearCloseProvisionIn], Field(max_length=2)] = []

    @model_validator(mode="after")
    def _one_per_kind(self):
        kinds = [p.kind for p in self.provisions]
        if len(set(kinds)) != len(kinds):
            raise ValueError("at most one provision per kind")
        return self


class PeriodLock(Record):
    year: int
    month: int
    locked_at: int | None = None
    locked_by: str | None = None
    reason: str | None = None


class VatReturnCreateIn(v.CheckedBody):
    year: v.FiscalYearNo
    kind: v.VatPeriodKind
    no: Annotated[int, Field(ge=1, le=12, strict=True)]
    amends_id: v.OptId = None

    @model_validator(mode="after")
    def _no_in_range(self):
        if self.kind == "quarter" and self.no > 4:
            raise ValueError("no must be 1..4 for a quarter")
        return self


class VatReturnFiledIn(v.CheckedBody):
    filed_on: v.ISODate
    reference: v.Reference | None = None
    note: v.LongNote | None = None


class VatReturnPaymentIn(v.CheckedBody):
    """Payment (to the tax office) or refund (from it) of Kz 83; the amount is positive, the kind gives the direction."""

    date: v.ISODate
    amount: v.PositiveMoneyIn
    kind: Literal["payment", "refund"]


class SpecialPrepaymentIn(v.CheckedBody):
    year: v.FiscalYearNo
    amount: v.NonNegMoneyIn
    paid_on: v.OptDate = None


class VatBox(BaseModel):
    """One Kennzahl: base/tax (with booked figures) or a single amount, all decimal strings."""

    model_config = ConfigDict(extra="allow")
    base: v.Money | None = None
    tax: v.Money | None = None
    booked_base: v.Money | None = None
    booked_tax: v.Money | None = None
    amount: v.Money | None = None
    flag: int | None = None  # Kz 10 (amended return): the marker 1


class VatPayment(BaseModel):
    """One payment or refund of Kz 83 read from the journal (accounting.md 9.6); reversed ones are listed, flagged."""

    model_config = ConfigDict(extra="allow")
    entry_id: str | None = None
    event_key: str | None = None
    date: str | None = None
    kind: Literal["payment", "refund"] = "payment"
    amount: v.Money = 0
    reversed: bool = False


class SpecialPrepaymentPayment(BaseModel):
    """The booked payment of a Sondervorauszahlung."""

    model_config = ConfigDict(extra="allow")
    entry_key: str | None = None
    paid_on: str | None = None
    amount: v.Money | None = None
    reversed: bool = False


class SpecialPrepaymentOut(BaseModel):
    """Sondervorauszahlung of a year: proposal, entered amount and the booked payment (docs/specs/ustva.md)."""

    model_config = ConfigDict(extra="allow")
    year: int
    dauerfrist: bool = False
    applies: bool = False
    proposal: v.Money = 0
    months: int | None = None
    previous_kz83: v.Money = 0
    previous_kz39: v.Money = 0
    amount: v.Money | None = None
    due_date: str | None = None
    payment: SpecialPrepaymentPayment | None = None


class VatReturn(Record):
    year: int
    period_kind: str | None = None
    period_no: int | None = None
    from_date: str | None = None
    to_date: str | None = None
    due_date: str | None = None
    status: str = "draft"
    basis: str | None = None
    frequency: str | None = None
    dauerfrist: bool | None = None
    small_business: bool | None = None
    rules_version: str | None = None
    boxes: dict[str, VatBox] = {}
    source_lines: list[str] | None = None
    result: v.Money | None = None  # Kz 83
    special_prepayment_credit: v.Money | None = None  # Kz 39
    rounding_difference: v.Money | None = None
    filed_on: str | None = None
    reference: str | None = None
    note: str | None = None
    amends_id: str | None = None
    amends_key: str | None = None
    replaced_by: str | None = None
    external: bool | None = None
    finalised_at: int | None = None
    finalised_by: str | None = None
    payments: list[VatPayment] | None = None
    paid: v.Money | None = None  # net paid so far (payments minus refunds, reversed ones excluded)
    open: v.Money | None = None  # Kz 83 minus paid
    payment_state: Literal["none", "open", "paid", "overpaid"] | None = None

    @model_validator(mode="before")
    @classmethod
    def _cents(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("boxes"), dict):
            data = {**data, "boxes": {k: b for k, b in data["boxes"].items() if isinstance(b, dict)}}
        return _from_cents(
            data,
            {
                "result_cents": "result",
                "special_prepayment_credit_cents": "special_prepayment_credit",
                "rounding_difference_cents": "rounding_difference",
            },
        )


class ZmCreateIn(v.CheckedBody):
    year: v.FiscalYearNo
    quarter: v.QuarterNo
    amends_id: v.OptId = None


class ZmFiledIn(v.CheckedBody):
    filed_on: v.ISODate
    reference: v.Reference | None = None
    note: v.LongNote | None = None


class ZmLine(BaseModel):
    model_config = ConfigDict(extra="allow")
    vat_id: str
    country: str
    amount: v.Money = 0
    kind: str = "S"


class ZmDriftLine(BaseModel):
    """A late ``EU_SVC`` line of a final report (zm.md "Drift"); the base is a decimal string."""

    model_config = ConfigDict(extra="allow")
    line_id: str
    entry_id: str | None = None
    entry_no: int | None = None
    booking_date: str | None = None
    document: str | None = None
    vat_id: str = ""
    vat_date: str | None = None
    base: v.Money = 0

    @model_validator(mode="before")
    @classmethod
    def _cents(cls, data: Any) -> Any:
        return _from_cents(data, {"base_cents": "base"})


class ZmDrift(BaseModel):
    model_config = ConfigDict(extra="allow")
    entries: int = 0
    lines: list[ZmDriftLine] = []


class ZmReport(Record):
    year: int
    quarter: int
    status: str = "draft"
    due_date: str | None = None
    lines: list[ZmLine] = []
    source_lines: list[str] | None = None
    rules_version: str | None = None
    filed_on: str | None = None
    reference: str | None = None
    note: str | None = None
    amends_id: str | None = None
    amends_key: str | None = None
    replaced_by: str | None = None
    finalised_at: int | None = None
    finalised_by: str | None = None
    drift: ZmDrift | None = None

    @model_validator(mode="before")
    @classmethod
    def _skip_bad_lines(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("lines"), list):
            # the stored exact ``cents`` of a line stay in storage; a response carries money as decimal strings only
            data = {
                **data,
                "lines": [{k: x[k] for k in x if k != "cents"} for x in data["lines"] if isinstance(x, dict)],
            }
        return data


class OpeningBalanceIn(v.CheckedBody):
    """One opening balance of an accrual start; ``amount`` signed like a journal line (debit positive)."""

    account: v.AccountNo | None = None
    role: v.RoleName | None = None
    amount: v.MoneyIn

    @model_validator(mode="after")
    def _one_of(self):
        if bool(self.account) == bool(self.role):
            raise ValueError("give exactly one of account and role")
        return self


class ReviewResolutionIn(v.CheckedBody):
    """The user's answer to one row of the initialisation review list (accounting.md 16 step 9)."""

    key: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    action: Literal["treatment", "confirm", "credit_note", "date"]
    treatment: v.ExpenseTreatment | None = None
    date: v.OptDate = None

    @model_validator(mode="after")
    def _arguments(self):
        if (self.action == "treatment") != (self.treatment is not None):
            raise ValueError("treatment is required for, and only for, the action treatment")
        if (self.action == "date") != (self.date is not None):
            raise ValueError("date is required for, and only for, the action date")
        return self


_Kz39In: Any = v.money_in("0", "1000000000")


class ExternalReturnIn(v.CheckedBody):
    """A VAT return of a period on/after the accounting start that was filed outside the app (accounting.md 16 step
    5b): the filed Kz 83 (and Kz 39) and the filing date; or ``none_filed`` (nothing was filed for the period)."""

    year: Annotated[int, Field(ge=2000, le=2100)]
    kind: Literal["month", "quarter"]
    no: Annotated[int, Field(ge=1, le=12)]
    none_filed: StrictBool = False
    kz83: v.MoneyIn | None = None
    kz39: _Kz39In = Decimal(0)  # type: ignore[valid-type]
    filed_on: v.OptDate = None

    @model_validator(mode="after")
    def _figures(self):
        if self.none_filed:
            if self.kz83 is not None or self.filed_on is not None or self.kz39 != 0:
                raise ValueError("none_filed excludes kz83, kz39 and filed_on")
        elif self.kz83 is None or self.filed_on is None:
            raise ValueError("kz83 and filed_on are required unless none_filed")
        if self.kind == "quarter" and self.no > 4:
            raise ValueError("a quarter is 1..4")
        return self


class AccountingInitIn(v.CheckedBody):
    """Initialisation request (accounting.md 16 step 1 and 9)."""

    chart: v.Chart
    income_basis: v.IncomeBasis
    vat_basis: v.VatBasis = "soll"
    frequency: v.VatFrequency = "month"
    dauerfrist: StrictBool = False
    small_business: StrictBool = False
    accounting_start: v.OptDate = None  # null = 1 January of the current year (service)
    opening_balances: Annotated[list[OpeningBalanceIn], Field(max_length=200)] = []
    review_resolutions: Annotated[list[ReviewResolutionIn], Field(max_length=5000)] = []
    external_returns: Annotated[list[ExternalReturnIn], Field(max_length=200)] = []

    @model_validator(mode="after")
    def _no_duplicates(self):
        periods = [(r.year, r.kind, r.no) for r in self.external_returns]
        if len(periods) != len(set(periods)):
            raise ValueError("external_returns: duplicate period")
        keys = [r.key for r in self.review_resolutions]
        if len(keys) != len(set(keys)):
            raise ValueError("review_resolutions: duplicate key")
        targets = [("account", b.account) if b.account else ("role", b.role) for b in self.opening_balances]
        if len(targets) != len(set(targets)):
            raise ValueError("opening_balances: duplicate account or role")
        return self


# collection -> (response model: lenient, request model: strict) of the typed CRUD collections
RECORD_MODELS: dict[str, tuple[type[Record], type[BaseModel]]] = {
    "customers": (Customer, CustomerIn),
    "projects": (Project, ProjectIn),
    "tasks": (Task, TaskIn),
    "entries": (Entry, EntryIn),
    "contracts": (Contract, ContractIn),
    "absences": (Absence, AbsenceIn),
    "offers": (Document, DocumentIn),
    "invoices": (Document, InvoiceIn),
    "order_confirmations": (Document, DocumentIn),
    "expenses": (Expense, ExpenseIn),
    "templates": (Template, TemplateIn),
}
