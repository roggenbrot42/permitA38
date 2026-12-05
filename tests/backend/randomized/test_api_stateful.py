"""Model-based random testing of the HTTP API.

A hypothesis RuleBasedStateMachine plays boss, members and strangers at random. Every response is compared
with an independent reference model (see oracle.py) and after each step invariants cross-check the whole
state through the API.

Replay a failure: re-run with the printed `@reproduce_failure(...)` blob, or `pytest --hypothesis-seed=N`.
"""

import copy
import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, precondition, rule

from permita38.api.server import get_app
from permita38.core.config import Config
from permita38.core.service import auth as auth_module
from permita38.core.service import throttle as throttle_module
from permita38.core.service import tokens as tokens_module
from permita38.core.settings import LEGACY_TAX_KEYS

from . import oracle
from .conftest import FakeClock

TODAY = date.today()
YEAR = TODAY.year
TTL = 12 * 3600
SECRET_WORDS = ("password_hash", "pw_changed", "pbkdf2_sha256")
BOSS_ONLY = ("customers", "contracts", "expenses", "templates", "offers", "order_confirmations", "invoices")
DOCS = ("offers", "order_confirmations", "invoices")  # the document collections the model knows
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
MEMBER_OWN = ("entries", "absences")
CRUD = ("customers", "projects", "tasks", "entries", "contracts", "absences", "expenses", "templates")
DEAD_ID = "deadbeef0000"  # valid id format, never exists
SESSION_ONLY = "This route cannot be used with an API token"
TOKEN_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
# name -> (method, path, safe method, session-only route); {tok} = the token's own id
TOKEN_CALLS = {
    "me": ("GET", "/auth/me", True, False),
    "get_customers": ("GET", "/customers", True, False),
    "get_entries": ("GET", "/entries", True, False),
    "get_projects": ("GET", "/projects", True, False),
    "get_settings": ("GET", "/settings", True, False),
    "get_users": ("GET", "/users", True, True),
    "list_tokens": ("GET", "/tokens", True, True),
    "post_customer": ("POST", "/customers", False, False),
    "delete_customer": ("DELETE", "/customers/{cid}", False, False),
    "put_settings": ("PUT", "/settings", False, True),
    "create_token": ("POST", "/tokens", False, True),
    "revoke_self": ("POST", "/tokens/{tok}/revoke", False, True),
}

# top-level keys that are absent (None) unless set; defaults apply otherwise
OPTIONAL = {
    "customers": ("customer_no", "street", "zip", "city", "country", "tax_number", "vat_id", "contact", "email",
                  "phone", "notes", "rate"),
    "projects": ("customer_id", "rate", "budget_hours", "color", "notes", "offer_id"),
    "tasks": ("rate",),
    "entries": ("user_id", "project_id", "task_id", "note", "start", "end", "invoice_id", "rate"),
    "contracts": ("customer_id", "project_id", "hours_per_week", "total_hours", "rate", "offer_id"),
    "absences": ("user_id", "end", "note"),
    "expenses": ("vat_rate", "vendor", "description", "category", "project_id", "attachment"),
    "templates": ("intro_offer", "outro_offer", "intro_invoice", "outro_invoice", "closing"),
    "offers": ("number", "customer_id", "project_id", "due_date", "valid_until", "paid_date", "service_from",
               "service_to", "title", "reference", "language", "intro", "outro", "notes", "vat_rate", "plan",
               "offer_id", "po_number", "po_date", "po_attachment"),
}  # fmt: skip
OPTIONAL["invoices"] = OPTIONAL["offers"]
OPTIONAL["order_confirmations"] = OPTIONAL["offers"]
DEFAULTS = {
    "customers": {}, "tasks": {}, "absences": {"kind": "vacation"},
    "projects": {"status": "active"},
    "entries": {"billable": True}, "contracts": {"status": "confirmed", "user_ids": []},
    "expenses": {"vat": Decimal(0), "deductible": 100.0},
    "templates": {"layout": "classic", "accent": "#1f4e79", "language": "de", "show_logo": True},
    "offers": {"status": "draft", "lines": []}, "invoices": {"status": "draft", "lines": []},
    "order_confirmations": {"status": "draft", "lines": []},
}  # fmt: skip


@dataclass
class Session:
    token: str
    user_id: str | None
    iat: int
    ver: int = 0  # the user's `pw_changed` when the token was issued (the API's `pwv` claim)


def settle_default_date(exp: dict, act: dict, days: set[str]) -> None:
    """A document sent without a date is stamped by the server on its own clock. The model cannot know which side of
    midnight that clock was on, so it accepts the day before or after the call (`days`) and takes the server's value."""
    if "date" not in exp:
        assert act.get("date") in days, f"date: expected one of {sorted(days)}, got {act.get('date')!r}"
        exp["date"] = act["date"]


class Money(Decimal):
    """A money value of the model. The API answers it as a decimal string; a request sends it as a JSON number or as
    a decimal string (`as_str`), both of which the API must accept (spec decimal-money-api, rule 2)."""

    as_str: bool = False

    def __new__(cls, value, as_str: bool = False):
        self = super().__new__(cls, value)
        self.as_str = as_str
        return self


def M(value, as_str: bool = False) -> Money:
    """A literal money value: ``M("60")``, ``M("90.5", True)``."""
    return Money(Decimal(value), as_str)


def money_st(cents):
    """Money from a strategy of whole cents, sent as a number or as a string at random."""
    return st.tuples(cents, st.booleans()).map(lambda t: Money(Decimal(t[0]).scaleb(-2), t[1]))


def unit_price_st(thousandths):
    """A unit price (line price, hourly rate) of up to three decimals, sent as a number or as a string at random."""
    return st.tuples(thousandths, st.booleans()).map(lambda t: Money(Decimal(t[0]).scaleb(-3), t[1]))


def wire(obj):
    """The JSON body as it goes over the wire: a Money goes as a number or a string, a plain Decimal as a string."""
    if isinstance(obj, Money) and not obj.as_str:
        return float(obj)
    if isinstance(obj, Decimal):
        return format(obj, "f")
    if isinstance(obj, dict):
        return {k: wire(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [wire(v) for v in obj]
    return obj


MONEY_STR = re.compile(r"-?[0-9]+\.[0-9]{2,6}")


def dec(act, path="") -> Decimal:
    """The Decimal of a money string the API sent (and nothing else: a JSON number is a failure)."""
    assert isinstance(act, str) and MONEY_STR.fullmatch(act), f"{path}: not a decimal money string: {act!r}"
    return Decimal(act)


def approx(a, b) -> bool:
    """Tolerant comparison for hours and other non-money numbers; money is always compared exactly."""
    assert not isinstance(a, Decimal) and not isinstance(b, Decimal), f"money reached approx(): {a!r} vs {b!r}"
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= 0.011
    return a == b


def subset_eq(exp, act, path="") -> None:
    if isinstance(exp, dict):
        assert isinstance(act, dict), f"{path}: expected object, got {act!r}"
        for k, v in exp.items():
            if k in ("planning_warnings", "sanity_warnings"):
                continue  # response-only hints on write responses, never stored
            assert k in act, f"{path}.{k} missing in {act}"
            subset_eq(v, act[k], f"{path}.{k}")
    elif isinstance(exp, list):
        assert isinstance(act, list) and len(exp) == len(act), f"{path}: {exp!r} != {act!r}"
        for i, (x, y) in enumerate(zip(exp, act)):
            subset_eq(x, y, f"{path}[{i}]")
    elif isinstance(exp, Decimal):
        assert dec(act, path) == exp, f"{path}: expected {format(exp, 'f')!r}, got {act!r}"
    else:
        assert approx(exp, act), f"{path}: expected {exp!r}, got {act!r}"


# ---------------------------------------------------------------------------- strategies
def iso_days(lo=-20, hi=7):
    return st.integers(lo, hi).map(lambda n: (TODAY + timedelta(days=n)).isoformat())


DATES = st.one_of(iso_days(), iso_days(), iso_days(), st.sampled_from([f"{YEAR - 1}-12-31", f"{YEAR}-01-01"]))
TEXT = st.text(alphabet=st.characters(blacklist_categories=("Cs", "Cc")), min_size=1, max_size=18).filter(
    lambda t: t.strip()
)  # names must not be blank
HOURS_BUDGET = st.sampled_from([0, 25, 60, 80, 95, 130, 42.5])  # hours, not money
# hourly rates and line prices are unit prices: whole cents or up to three decimals (decimal-money-api rule 1)
RATE = st.one_of(
    money_st(st.sampled_from([0, 2500, 6000, 8000, 9500, 13000, 4250])),
    unit_price_st(st.sampled_from([24999, 59995, 80125, 129995, 42505])),
)
QTY = st.integers(1, 160).map(lambda n: n / 4)  # quarter units; qty x price is rounded half-up to cents per line
PRICE = st.one_of(money_st(st.integers(0, 30000)), unit_price_st(st.integers(0, 300000)))
VATS = st.sampled_from([0, 7, 19])
# hour fields of a contract (exactly one is required: 0 < hpw <= 10000, 0 < total <= 100000) and of an offer plan (at
# most one); the first entries are valid, the rest are what the API refuses with 422
HOURS = st.sampled_from(
    [{"hours_per_week": 20}, {"total_hours": 120}, {"hours_per_week": 42.5}, {"total_hours": 80.5}, {"hours_per_week": 5},
     {"hours_per_week": 10000}, {"total_hours": 100000}, {"hours_per_week": 0}, {"total_hours": 0}, {},
     {"hours_per_week": 20, "total_hours": 100}, {"hours_per_week": 10001}, {"total_hours": 100001}]
)  # fmt: skip
PLAN_HOURS = st.sampled_from(
    [{}, {}, {"hours_per_week": 20}, {"total_hours": 120}, {"hours_per_week": 42.5}, {"total_hours": 80.5},
     {"hours_per_week": 0}, {"total_hours": 0}, {"hours_per_week": 20, "total_hours": 100}]
)  # fmt: skip
_PW_CHARS = st.characters(blacklist_categories=("Cs", "Cc"))
PASSWORDS = st.one_of(st.text(_PW_CHARS, min_size=8, max_size=16), st.text(_PW_CHARS, max_size=7))  # long (valid) first
BASE_USERNAME = st.from_regex(r"[a-z0-9][a-z0-9._-]{1,12}", fullmatch=True)
USERNAMES = st.one_of(
    BASE_USERNAME, BASE_USERNAME, BASE_USERNAME.map(str.upper), BASE_USERNAME.map(lambda s: f"  {s} "),
    st.sampled_from(["a", "x" * 33, "has space", "ümlaut", "-dash", "", "   ", "a/b", "a@b.de"]),
)  # fmt: skip


def maybe_none(strategy):
    """An optional field that may also be sent explicitly as null."""
    return st.one_of(st.none(), strategy)


# ---------------------------------------------------------------- personal tax profile (PUT /settings/personal-tax)
def _euros(top: int, bottom: int = 0):
    """Money between ``bottom`` and ``top`` euros in exact cents."""
    return money_st(st.integers(bottom * 100, top * 100))


_ZERO = Decimal(0)
PT_DEFAULTS = {
    "assessment": "single",
    "church_tax_percent": 0,
    "other_income_year": _ZERO,
    "other_deductions_year": _ZERO,
    "other_insurance_year": _ZERO,
    "children": {"count": 0, "full_allowance": False, "pv_parent": False, "pv_children_under_25": 0},
    "health": {
        "mode": "gkv",
        "krankengeld": True,
        "zusatzbeitrag_percent": None,
        "pkv_monthly": _ZERO,
        "pkv_basis_monthly": _ZERO,
        "pkv_care_monthly": _ZERO,
        "pkv_employer_subsidy_monthly": _ZERO,
    },
    "pension": {"mode": "none", "fixed_monthly": _ZERO},
    "unemployment": {"mode": "none"},
    "employment": None,
}
_AMOUNT = _euros(5000)


@st.composite
def _health(draw):
    out = draw(
        st.fixed_dictionaries(
            {},
            optional={
                "mode": st.sampled_from(["gkv", "pkv", "none"]),
                "krankengeld": st.booleans(),
                "zusatzbeitrag_percent": st.sampled_from([None, 0, 1.5, 2.9, 10]),
                "pkv_care_monthly": _AMOUNT,
                "pkv_employer_subsidy_monthly": _AMOUNT,
            },
        )
    )
    if draw(st.booleans()):  # the basis share may not exceed the premium, so both are given together
        monthly = draw(_AMOUNT)
        out |= {"pkv_monthly": monthly, "pkv_basis_monthly": draw(money_st(st.integers(0, int(monthly.scaleb(2)))))}
    return out


_EMPLOYMENT = st.fixed_dictionaries(
    {"gross_year": _euros(200_000)},
    optional={
        "sv_liable": st.booleans(),
        "steuerklasse": st.sampled_from([None, 1, 3, 4, 6]),
        "bav_employee_year": _euros(8000),
        "bav_employer_year": _euros(8000),
        "vwl_employer_year": _euros(480),
        "werbungskosten_year": _euros(5000),
        "withheld_year": st.one_of(st.none(), _euros(50_000)),
    },
)
PROFILE = st.fixed_dictionaries(
    {},
    optional={
        "assessment": st.sampled_from(["single", "joint"]),
        "church_tax_percent": st.sampled_from([0, 8, 9]),
        "other_income_year": _AMOUNT,
        "other_deductions_year": _AMOUNT,
        "other_insurance_year": _AMOUNT,
        "children": st.fixed_dictionaries(
            {},
            optional={
                "count": st.integers(0, 15),
                "full_allowance": st.booleans(),
                "pv_parent": st.booleans(),
                "pv_children_under_25": st.integers(0, 15),
            },
        ),
        "health": _health(),
        "pension": st.fixed_dictionaries(
            {},
            optional={
                "mode": st.sampled_from(["none", "statutory_income", "statutory_regular", "fixed"]),
                "fixed_monthly": _AMOUNT,
            },
        ),
        "unemployment": st.fixed_dictionaries(
            {}, optional={"mode": st.sampled_from(["none", "voluntary", "voluntary_half"])}
        ),
        "employment": st.one_of(st.none(), _EMPLOYMENT),
    },
)


def assert_profile(got: dict, sent: dict) -> None:
    """``got`` is the sent profile over the defaults (replace, never merge with an earlier profile)."""
    for key, default in PT_DEFAULTS.items():
        value = sent.get(key, default)
        if isinstance(default, dict):
            value = default | value
        if key == "employment" and value is not None:
            value = {"sv_liable": True, "steuerklasse": None, "bav_employee_year": _ZERO, "bav_employer_year": _ZERO,
                     "vwl_employer_year": _ZERO, "werbungskosten_year": _ZERO, "withheld_year": None} | value  # fmt: skip
        exact_eq(got[key], value, key)


def exact_eq(act, exp, path="") -> None:
    """Equality of a whole structure; a Decimal in ``exp`` is a money value the API sends as a decimal string."""
    if isinstance(exp, dict):
        assert isinstance(act, dict) and act.keys() == exp.keys(), (path, act, exp)
        for k, v in exp.items():
            exact_eq(act[k], v, f"{path}.{k}")
    elif isinstance(exp, Decimal):
        assert dec(act, path) == exp, (path, act, exp)
    else:
        assert act == exp, (path, act, exp)


class ApiMachine(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        self.counters: dict[tuple[str, int], int] = {}  # (prefix, year of the document date) -> last number given
        self.tmp = Path(tempfile.mkdtemp(prefix="p38-stateful-"))
        self.clock = FakeClock(time.time())
        self._real_time = auth_module.time
        auth_module.time = self.clock.as_module()
        self._real_throttle_time = throttle_module.time
        throttle_module.time = self.clock.as_module()
        self._real_tokens_time = tokens_module.time
        tokens_module.time = self.clock.as_module()
        # trust_proxy: invariant probes come from their own (fake) client address so they never feed the throttle
        # that the token rules model for the default address
        cfg = Config(data_dir=self.tmp / "data", secret_key="stateful-secret-key", web_dir=None, trust_proxy=True)
        self.app = get_app(cfg)
        self.http = TestClient(self.app)
        self.http.__enter__()  # one event-loop portal for the whole run (much faster than one per request)
        self.sessions: list[Session] = []
        self.fails: dict[str, list[float]] = {}
        self.tokens: list[dict] = []  # API tokens: secret, id, user_id, read_only, expires_at, revoked
        self.tok_fails: list[float] = []  # failed token requests from the default address (invalid-token throttle)
        self.probe_n = 0
        self.dirty: set[str] = set()
        self.steps = 0
        self.timers: dict[str, dict | None] = {}
        self.allocs: dict[
            str, dict
        ] = {}  # id -> stored fields (user_id or supplier_id, project_id, start, end, hours_per_week or total_hours, rate)
        self.sup: dict[str, dict] = {}  # suppliers: id -> {name, kind, active}
        self.inc: dict[str, dict] = {}  # incoming offers: id -> {supplier_id, project_id, status, allocation_id, ...}
        self.ext_allocs: dict[
            str, str
        ] = {}  # offer-linked assignments (from accepted incoming offers): id -> incoming offer id
        self.m: dict[str, dict] = {c: {} for c in (*CRUD, *DOCS, "users")}
        self.attachments: list[str] = []  # uploaded PO files (names)
        self.bodies: dict[str, dict] = {}  # last submitted body per document id
        self.settings = {"kleinunternehmer": False, "accounting": "eur"}
        # invoice id -> totals frozen at finalize (the `issued` snapshot, accounting.md 9.1): a later change of the
        # Kleinunternehmer flag does not reprice an issued invoice, so finance figures read these, not the live flag
        self.frozen: dict[str, dict] = {}
        self.personal_tax: dict | None = None  # the stored profile (PUT /settings/personal-tax), boss session only
        self.graveyard: list[str] = []
        self.pw_of_boss = "boss-password-1"
        r = self.call("POST", "/auth/setup", json={"username": "boss", "name": "Bea Boss", "password": self.pw_of_boss})
        assert r.status_code == 200, r.text
        u = r.json()
        self.m["users"][u["id"]] = dict(
            id=u["id"], username="boss", name="Bea Boss", role="boss", active=True, weekly_hours=40.0,
            workdays=[0, 1, 2, 3, 4], password=self.pw_of_boss, pw_changed=self.now,
        )  # fmt: skip
        self.boss_id = u["id"]
        assert (
            self.call("POST", "/auth/setup", json={"username": "x1", "name": "x", "password": "password1"}).status_code
            == 400
        )
        self.do_login("boss", self.pw_of_boss)

    def teardown(self):
        auth_module.time = self._real_time
        throttle_module.time = self._real_throttle_time
        tokens_module.time = self._real_tokens_time
        self.http.__exit__(None, None, None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------------------------------------------------ plumbing
    @property
    def now(self) -> int:
        return int(self.clock.now)

    def tick(self, seconds=1):
        self.clock.advance(seconds)
        self.steps += 1
        self.refresh_sessions()

    def refresh_sessions(self):
        """Long time jumps expire every token; make sure a boss (and a member) can still act afterwards."""
        for role in ("boss", "employee"):
            users = [u for u in self.m["users"].values() if u["role"] == role and u["active"]]
            if users and not any(self.valid(s) and self.role_of(s) == role for s in self.sessions):
                if self.do_login(users[0]["username"], users[0]["password"]) is None:  # throttled: mint one
                    self.sessions.append(self.mint(users[0]["id"]))

    def call(self, method, path, session: Session | None = None, **kw):
        headers = dict(kw.pop("headers", {}))
        if session is not None:
            headers["Authorization"] = "Bearer " + session.token
        self.http.cookies.clear()  # the login cookie must not turn anonymous calls into authenticated ones
        if "json" in kw:
            kw["json"] = wire(kw["json"])
        r = self.http.request(method, "/api" + path, headers=headers, **kw)
        self.http.cookies.clear()
        assert r.status_code < 500, f"{method} {path} -> {r.status_code}: {r.text[:300]}"
        # a value the client itself sent (e.g. a note that reads "password_hash") may be echoed back, also when it was
        # sent by an earlier request and is stored on a record: everything sent so far counts as the client's own text
        self.sent_text = getattr(self, "sent_text", "") + repr(kw)
        for word in SECRET_WORDS:
            assert word in self.sent_text or word not in r.text, f"secret field {word!r} leaked by {method} {path}"
        if r.status_code >= 400:
            assert r.headers["content-type"].startswith("application/json"), (path, r.status_code, r.text[:100])
            assert "detail" in r.json(), (path, r.status_code, r.text[:100])
        return r

    def valid(self, s: Session | None) -> bool:
        # API rule (auth.user_from_token): the token's `pwv` must EQUAL the user's `pw_changed`, so every token issued
        # before a password change dies, even within the same second.
        if s is None or s.user_id is None:
            return False
        u = self.m["users"].get(s.user_id)
        return bool(u and u["active"] and s.iat + TTL >= self.clock.now and s.ver == u["pw_changed"])

    def role_of(self, s: Session) -> str:
        return self.m["users"][s.user_id]["role"]

    def gate(self, s: Session | None, boss_only: bool = False) -> int | None:
        """Expected status if authentication/authorisation already decides the outcome."""
        if not self.valid(s):
            return 401
        if boss_only and self.role_of(s) != "boss":
            return 403
        return None

    def admin_id(self) -> str:
        """An active boss for invariant checks: the first boss may have been deactivated or deleted since the setup."""
        return next(u["id"] for u in self.m["users"].values() if u["role"] == "boss" and u["active"])

    def mint(self, user_id: str) -> Session:
        """A fresh valid session for invariant checks, independent of the login flow."""
        svc = self.app.state.services
        return Session(
            svc.auth.create_token(svc.store.get("users", user_id)),
            user_id,
            self.now,
            self.m["users"][user_id]["pw_changed"],
        )

    def do_login(self, username, password) -> Session | None:
        r = self.call("POST", "/auth/login", json={"username": username, "password": password})
        key = username.strip().lower()
        recent = [t for t in self.fails.get(key, []) if self.clock.now - t < 300]
        self.fails[key] = recent
        user = next((u for u in self.m["users"].values() if u["username"] == key), None)
        if len(recent) >= 5:
            assert r.status_code == 429, r.text
            return None
        if user and user["active"] and user["password"] == password:
            assert r.status_code == 200, r.text
            self.fails.pop(key, None)
            body = r.json()
            assert body["user"]["username"] == key and body["user"]["role"] == user["role"]
            assert body["user"]["has_password"] is True
            s = Session(body["token"], user["id"], self.now, user["pw_changed"])
            self.sessions.append(s)
            me = self.call("GET", "/auth/me", s)
            assert me.status_code == 200 and me.json()["id"] == user["id"]
            return s
        assert r.status_code == 401, r.text
        self.fails.setdefault(key, []).append(self.clock.now)
        return None

    # ------------------------------------------------------------------ strategies bound to the model
    def actor(self):
        boss = [s for s in self.sessions if self.valid(s) and self.role_of(s) == "boss"]
        member = [s for s in self.sessions if self.valid(s) and self.role_of(s) == "employee"]
        stale = [s for s in self.sessions if not self.valid(s)]
        junk = [None, Session("not.a.token", None, 0), Session("a.b", None, 0)]
        opts = []  # most likely (and, for hypothesis' simplest examples, first) choices are valid sessions
        if boss:
            opts += [st.sampled_from(boss)] * 8
        if member:
            opts += [st.sampled_from(member)] * 4
        if stale:
            opts.append(st.sampled_from(stale))
        opts.append(st.sampled_from(junk))
        return st.one_of(*opts)

    def boss_actor(self):
        bosses = [s for s in self.sessions if self.valid(s) and self.role_of(s) == "boss"]
        return st.sampled_from(bosses) if bosses else self.actor()

    def ref(self, coll, none=True, dangling=True):
        opts = []
        if self.m[coll]:
            opts += [st.sampled_from(list(self.m[coll]))] * 3
        if none:
            opts.append(st.none())
        if dangling:
            opts.append(st.just(DEAD_ID))
        return st.one_of(*opts) if opts else st.none()

    def user_ref(self):
        return st.sampled_from(list(self.m["users"]))

    def body_st(self, coll, new=True):
        opt = {}
        if coll == "customers":
            req = {"name": TEXT}
            opt = {k: maybe_none(TEXT) for k in OPTIONAL[coll] if k != "rate"} | {"rate": maybe_none(RATE)}
        elif coll == "projects":
            req = {"name": TEXT}
            opt = dict(customer_id=self.ref("customers"), rate=maybe_none(RATE), budget_hours=maybe_none(HOURS_BUDGET),
                       color=maybe_none(st.just("#2563eb")), notes=maybe_none(TEXT),
                       kind=st.sampled_from([None, None, "customer", "internal"]),
                       status=st.sampled_from(["active", "paused", "done", "archived"]))  # fmt: skip
            # `personal` is refused (422); `member_ids` is accepted and ignored
            return st.tuples(st.fixed_dictionaries(req, optional=opt), st.integers(0, 19), self.user_ref()).map(
                lambda t: t[0] | ({"personal": t[1] == 0} if t[1] == 0 else {"member_ids": [t[2]]} if t[1] == 1 else {})
            )
        elif coll == "tasks":
            req = {"name": TEXT, "project_id": self.ref("projects", none=False)}
            opt = {"rate": maybe_none(RATE)}
        elif coll == "entries":
            req = {"date": DATES, "minutes": st.integers(1, 600), "user_id": maybe_none(self.user_ref())}
            opt = dict(note=maybe_none(TEXT), billable=st.sampled_from([True, True, True, False]),
                       rate=st.one_of(st.none(), st.none(), st.none(), RATE),
                       start=maybe_none(st.just("09:00")), end=maybe_none(st.just("10:00")))  # fmt: skip
            pairs = [(t["project_id"], tid) for tid, t in self.m["tasks"].items()]
            pairs += [(pid, None) for pid in self.m["projects"]] + [(None, None), (DEAD_ID, DEAD_ID)]
            return st.tuples(st.fixed_dictionaries(req, optional=opt), st.sampled_from(pairs)).map(
                lambda t: {**t[0], "project_id": t[1][0], "task_id": t[1][1]}
            )
        elif coll == "contracts":
            req = {"title": TEXT.filter(lambda t: t.strip()), "start": iso_days(-10, 5), "end": iso_days(6, 90)}
            opt = dict(rate=maybe_none(RATE), customer_id=self.ref("customers"),
                       status=st.sampled_from(["confirmed", "done"]),
                       user_ids=st.lists(self.user_ref(), max_size=2, unique=True))  # fmt: skip
            # a contract needs a project and exactly one of the two hour fields (mostly valid, sometimes not)
            pid = st.one_of(*[self.ref("projects", none=False)] * 6, st.none())
            return st.tuples(st.fixed_dictionaries(req, optional=opt), pid, HOURS).map(
                lambda t: t[0] | ({"project_id": t[1]} if t[1] is not None else {}) | t[2]
            )
        elif coll == "absences":
            req = {"start": iso_days(-10, 10), "user_id": self.user_ref()}
            opt = dict(end=maybe_none(iso_days(11, 20)), note=maybe_none(TEXT),
                       kind=st.sampled_from(["vacation", "holiday", "sick", "other"]))  # fmt: skip
        elif coll == "expenses":
            req = {"date": DATES, "net": money_st(st.integers(0, 2000).map(lambda n: n * 25))}
            opt = dict(vat=money_st(st.integers(0, 400).map(lambda n: n * 25)), vat_rate=maybe_none(VATS),
                       vendor=maybe_none(TEXT), category=maybe_none(TEXT), project_id=self.ref("projects"),
                       deductible=st.sampled_from([100, 70, 50, 0]))  # fmt: skip
        elif coll == "templates":
            req = {"name": TEXT}
            opt = dict(layout=st.sampled_from(["classic", "modern", "minimal"]), language=st.sampled_from(["de", "en"]),
                       closing=maybe_none(TEXT), show_logo=st.booleans())  # fmt: skip
        else:
            raise AssertionError(coll)
        return st.fixed_dictionaries(req, optional=opt)

    def doc_st(self, coll):
        line = st.fixed_dictionaries(
            {"description": TEXT, "qty": QTY, "price": PRICE},
            optional={"unit": st.sampled_from(["h", "pcs"]), "vat": maybe_none(VATS)},
        )
        opt = dict(
            project_id=self.ref("projects"), title=maybe_none(TEXT), date=DATES, vat_rate=maybe_none(VATS),
            reference=maybe_none(TEXT), notes=maybe_none(TEXT), service_from=maybe_none(iso_days()),
        )  # fmt: skip
        if coll == "offers":
            plan = st.fixed_dictionaries(
                {"start": iso_days(0, 10), "end": iso_days(20, 120)},
                optional=dict(rate=maybe_none(RATE), user_ids=st.lists(self.user_ref(), max_size=2, unique=True)),
            ).flatmap(lambda p: PLAN_HOURS.map(lambda h: p | h))  # fmt: skip
            opt["plan"] = plan
            opt["valid_until"] = maybe_none(iso_days(5, 40))
        else:
            opt["due_date"] = maybe_none(iso_days(5, 40))
        return st.fixed_dictionaries(
            {"customer_id": self.ref("customers", dangling=False, none=False) if self.m["customers"] else st.none(),
             "lines": st.lists(line, min_size=0, max_size=4)},
            optional=opt,
        )  # fmt: skip

    # ------------------------------------------------------------------ expectations
    def expected(self, coll, body, old, actor_user):
        exp = {k: v for k, v in body.items() if v is not None}
        for k, v in DEFAULTS[coll].items():
            exp.setdefault(k, v)
        if coll == "projects":
            exp.pop("personal", None)
            exp.pop("member_ids", None)  # accepted and ignored
            exp["kind"] = self.project_kind_for(body, old)
        elif coll == "contracts":
            exp["user_ids"] = []  # contracts are not assigned to people: the field is ignored
        if coll in ("entries", "absences") and actor_user["role"] != "boss":
            exp["user_id"] = actor_user["id"]
        elif coll == "entries" and not exp.get("user_id"):  # an entry without a person belongs to its writer
            exp["user_id"] = (old or {}).get("user_id") or actor_user["id"]
        # "internal, never billable" follows the project after the write: the given one (null clears it), else the stored one
        pid = body["project_id"] if "project_id" in body else (old or {}).get("project_id")
        if coll == "entries" and self.is_internal(pid):
            exp["billable"] = False  # internal projects are never billed, whatever the request says
        if coll == "entries" and actor_user["role"] != "boss":
            # billing fields are boss/system-only: a member can neither set nor change them
            for k in ("rate", "invoice_id"):
                exp.pop(k, None)
                if old and k in old:
                    exp[k] = old[k]
        if coll == "entries" and old and old.get("invoice_id") and "invoice_id" not in exp:
            exp["invoice_id"] = old["invoice_id"]
        return exp

    @staticmethod
    def is_issued(coll, doc) -> bool:
        """Mirror of ``invoice_state.is_issued`` (alpha9-merge.md 1): only Mark as sent issues an invoice, so in this
        model (no legacy rows) an invoice is issued exactly when it is ``sent`` or ``paid``. ``draft``, ``final`` and a
        ``cancelled`` one (it was cancelled from final) are not issued: no snapshot, no posting, no receivable."""
        return coll == "invoices" and doc["status"] in ("sent", "paid")

    @staticmethod
    def transition_refusal(coll, body, old):
        """Detail of the 409 for a status change of a numbered invoice (draft -> final -> sent/paid/cancelled; back to
        final only via reopen), None when the PUT is allowed. An omitted status keeps the old one."""
        if coll != "invoices" or not old.get("number"):
            return None
        old_status = old.get("status") or "draft"
        new_status = body.get("status") or old_status
        if new_status == "final" and old_status != "final":
            return 'Use "Back to not sent" (POST /api/invoices/{id}/reopen).'
        if new_status == "draft":
            return "A numbered invoice cannot go back to draft."
        return None

    @staticmethod
    def status_refusal(coll, body) -> str | None:
        """Detail of the 422 for a status the document type does not have (checked before any transition rule)."""
        status = body.get("status")
        if coll == "offers" and status == "final":
            return "Offers have no status final."
        if coll == "invoices" and status in ("accepted", "rejected"):
            return "Invoices cannot be accepted or rejected."
        return None

    @staticmethod
    def oc_refusal(body, old) -> tuple[int, str] | None:
        """(status, detail) of a PUT on an order confirmation the rules of section 1.3 refuse, else None: the invoice
        rules without paid, accepted, rejected and reopen; a numbered one keeps its year (the number's period)."""
        old_status = old.get("status") or "draft"
        new_status = body.get("status") or old_status
        if new_status in ("paid", "accepted", "rejected"):
            return 422, f"An order confirmation cannot be {new_status}."
        if not old.get("number"):
            return None
        if new_status == "final" and old_status not in ("final", "draft"):
            return 409, "A sent or cancelled order confirmation cannot go back to not sent."
        if new_status == "draft" and old_status != "draft":
            return 409, "A numbered order confirmation cannot go back to draft."
        new_day = body.get("date") or old.get("date")
        if new_day != old.get("date") and new_day[:4] != old["date"][:4]:  # the pattern is AB-{year}-{n}, yearly
            return 409, (
                f"The number {old['number']} belongs to {old['date'][:4]}; "
                "keep the date in that period or cancel the order confirmation."
            )
        return None

    def live_oc(self, offer_id):
        """The order confirmations of the offer that are not cancelled (a draft or a numbered one)."""
        return [o for o in self.m["order_confirmations"].values() if o.get("offer_id") == offer_id
                and o["status"] != "cancelled"]  # fmt: skip

    def revives_second_live_oc(self, old, status) -> bool:
        return bool(
            old["status"] == "cancelled" and status not in (None, "cancelled") and old.get("offer_id")
            and self.live_oc(old["offer_id"])
        )  # fmt: skip

    def check_record(self, coll, exp, act):
        assert act["id"] == exp["id"]
        if coll == "invoices":  # the snapshot exists exactly while the invoice is issued, and it is the frozen one
            if exp["status"] in ("sent", "paid"):
                assert dec(act["issued"]["gross"], "gross") == self.frozen[exp["id"]]["gross"], act.get("issued")
            else:
                assert not act.get("issued"), (exp["status"], act.get("issued"))
        subset_eq({k: v for k, v in exp.items() if k not in ("id", "created", "updated")}, act)
        for k in OPTIONAL[coll]:
            if k not in exp:
                assert k not in act, f"{coll}.{k} should be absent, got {act[k]!r}"

    @staticmethod
    def line_to_model(ln: dict) -> dict:
        """A document line as the API sent it (money as strings) in the model's own types."""
        return {k: (dec(v, k) if k in ("price", "amount") else v) for k, v in ln.items()}

    def doc_expected(self, coll, body, old):
        exp = {k: v for k, v in body.items() if v is not None}
        exp.setdefault("status", "draft")
        exp.setdefault("lines", [])
        if old is None:
            exp["status"] = "draft"  # no default date here: settle_default_date takes the server's stamp
        else:
            if coll in ("invoices", "order_confirmations") and not old.get("number"):
                exp["status"] = "draft"  # an invoice or order confirmation without a number is not finalized
            else:
                exp["status"] = body.get("status") or old.get("status") or "draft"  # an omitted status is kept
            exp.pop("number", None)
            if old.get("number"):
                exp["number"] = old["number"]
            if exp.get("date") or old.get("date"):  # a PUT cannot drop the date
                exp["date"] = exp.get("date") or old.get("date")
        if coll == "invoices":  # server-owned: a cancelled invoice was cancelled from final, so it was never issued
            exp.pop("cancelled_unsent", None)
            if exp["status"] == "cancelled":
                exp["cancelled_unsent"] = True
        exp.setdefault("template_id", "classic")
        lines = []
        for ln in exp["lines"]:
            nl = {k: v for k, v in ln.items() if v is not None}
            nl["amount"] = oracle.line_amount(nl)
            lines.append(nl)
        exp["lines"] = lines
        if exp.get("plan") is not None:
            exp["plan"] = {k: v for k, v in exp["plan"].items() if v is not None}
            exp["plan"].setdefault("user_ids", [])
        return exp

    # ------------------------------------------------------------------ seed
    @initialize(data=st.data())
    def seed_world(self, data):
        """Start from a populated workspace so every rule is reachable from step one."""
        boss = self.sessions[0]
        for i in range(2):
            self.op_create_user(boss, f"member{i}", "member-pass-1", "employee", 40.0, [0, 1, 2, 3, 4], None)
        self.refresh_sessions()
        for coll, n in (("customers", 2), ("projects", 3), ("tasks", 2), ("entries", 5), ("absences", 1), ("expenses", 2),
                        ("contracts", 1), ("templates", 1)):  # fmt: skip
            for _ in range(n):
                self.op_create(boss, coll, data.draw(self.body_st(coll)))
        for coll in ("offers", "invoices", "invoices"):
            self.op_create_doc(boss, coll, data.draw(self.doc_st(coll)))
        self.dirty |= set(self.m)

    # ------------------------------------------------------------------ rules: time & auth
    @rule(secs=st.sampled_from([1, 5, 60, 900, 3600]))
    def time_passes(self, secs):
        self.tick(secs)

    @precondition(lambda self: self.steps % 9 == 0)
    @rule(secs=st.sampled_from([TTL - 5, TTL + 5, 2 * TTL]))
    def tokens_expire(self, secs):
        """Tokens are valid for exactly 12 h: just inside the window they still work, just outside they do not."""
        self.tick(secs)
        for sess in self.sessions[-3:]:
            r = self.call("GET", "/auth/me", sess)
            assert r.status_code == (200 if self.valid(sess) else 401), (secs, sess.iat, self.now)

    @rule(data=st.data())
    def login(self, data):
        self.tick()
        users = [u for u in self.m["users"].values()]
        pick = data.draw(st.sampled_from(users)) if users else None
        kind = data.draw(st.sampled_from(["right", "right", "wrong", "unknown", "case"]))
        if kind == "unknown":
            name, pw = data.draw(USERNAMES), data.draw(PASSWORDS)
        elif kind == "wrong":
            name, pw = pick["username"], pick["password"] + "x"
        elif kind == "case":
            name, pw = f" {pick['username'].upper()} ", pick["password"]
        else:
            name, pw = pick["username"], pick["password"]
        self.do_login(name, pw)

    @rule(data=st.data())
    def logout(self, data):
        self.tick()
        r = self.call("POST", "/auth/logout", data.draw(self.actor()))
        assert r.status_code == 204

    @rule(data=st.data(), new=PASSWORDS)
    def change_own_password(self, data, new):
        self.tick()
        s = data.draw(self.actor())
        wrong = data.draw(st.booleans()) and self.valid(s)
        old_pw = self.m["users"][s.user_id]["password"] if self.valid(s) else "whatever1"
        r = self.call(
            "POST",
            "/auth/change-password",
            s,
            json={"old_password": old_pw + ("!" if wrong else ""), "new_password": new},
        )
        if not self.valid(s):
            assert r.status_code == 401
        elif wrong or len(new) < 8:
            assert r.status_code == 400, r.text
        else:
            assert r.status_code == 200, r.text
            u = self.m["users"][s.user_id]
            # API rule (auth.next_session_version): strictly greater than the old version
            u["password"], u["pw_changed"] = new, max(self.now, u["pw_changed"] + 1)
            self.sessions.append(Session(r.json()["token"], s.user_id, self.now, u["pw_changed"]))

    @rule(data=st.data())
    def anonymous_and_forged_probes(self, data):
        """Protected endpoints must answer 401 without a valid token - whatever else is in the request."""
        self.tick()
        s = data.draw(st.sampled_from([None, Session("x.y.z", None, 0), Session("", None, 0)]))
        method, path, kw = data.draw(st.sampled_from([
            ("GET", "/customers", {}), ("GET", "/users", {}), ("GET", "/bootstrap", {}), ("GET", "/settings", {}),
            ("GET", "/finance", {}), ("GET", "/dashboard", {}), ("GET", "/timer", {}), ("GET", "/plan", {}),
            ("GET", "/auth/me", {}), ("POST", "/customers", {"json": {"name": "x"}}),
            ("DELETE", f"/invoices/{DEAD_ID}", {}), ("PUT", f"/entries/{DEAD_ID}", {"json": {"date": "2026-01-01", "minutes": 5}}),
            ("POST", "/users", {"json": {"username": "evil", "name": "e", "password": "password1", "role": "boss"}}),
            ("POST", "/timer/start", {"json": {}}), ("GET", f"/attachments/{DEAD_ID}.pdf", {}),
        ]))  # fmt: skip
        r = self.call(method, path, s, **kw)
        assert r.status_code == 401, (method, path, r.status_code, r.text)

    @rule(data=st.data())
    def member_probes(self, data):
        """Members never see boss-only data."""
        self.tick()
        members = [s for s in self.sessions if self.valid(s) and self.role_of(s) == "employee"]
        if not members:
            return
        s = data.draw(st.sampled_from(members))
        path = data.draw(st.sampled_from(
            ["/customers", "/contracts", "/expenses", "/templates", "/offers", "/invoices", "/settings", "/finance",
             "/project-report", "/plan", f"/attachments/{DEAD_ID}.pdf"]))  # fmt: skip
        assert self.call("GET", path, s).status_code == 403, path

    @rule(data=st.data(), attempts=st.integers(5, 8))
    def brute_force(self, data, attempts):
        """Hammer one account with wrong passwords: from the 6th try within 5 minutes the server must say 429,
        even for the right password, and recover once the window has passed."""
        self.tick()
        u = data.draw(st.sampled_from(list(self.m["users"].values())))
        for _ in range(attempts):
            self.do_login(u["username"], u["password"] + "?")
        self.do_login(u["username"], u["password"])
        self.tick(301)
        self.do_login(u["username"], u["password"])

    @rule(data=st.data())
    def member_tampering(self, data):
        """A member books time and plans absences for somebody else, or edits/deletes other people's records."""
        self.tick()
        members = [x for x in self.sessions if self.valid(x) and self.role_of(x) == "employee"]
        if not members:
            return
        s = data.draw(st.sampled_from(members))
        other = data.draw(st.sampled_from([u for u in self.m["users"] if u != s.user_id]))
        coll = data.draw(st.sampled_from(["entries", "absences"]))
        body = data.draw(self.body_st(coll)) | {"user_id": other}
        self.op_create(s, coll, body)  # must be stored for the member, not for `other`
        foreign = [i for i, rec in self.m[coll].items() if rec.get("user_id") not in (None, s.user_id)]
        if foreign:
            rid = data.draw(st.sampled_from(foreign))
            assert self.call("PUT", f"/{coll}/{rid}", s, json=body).status_code == 403
            assert self.call("DELETE", f"/{coll}/{rid}", s).status_code == 403
            assert self.call("GET", f"/{coll}/{rid}", s).status_code == 403
        self.dirty.add(coll)

    # ------------------------------------------------------------------ rules: timer
    @rule(data=st.data())
    def timer_start(self, data):
        self.tick()
        s = data.draw(self.actor())
        body = {
            "project_id": data.draw(self.ref("projects")),
            "task_id": data.draw(self.ref("tasks")),
            "note": data.draw(TEXT),
        }
        r = self.call("POST", "/timer/start", s, json=body)
        if (g := self.gate(s)) is not None:
            assert r.status_code == g
            return
        if self.unknown_project(body):
            self.assert_unknown_project(r)
            return
        assert r.status_code == 200 and r.json()["running"] is True and r.json()["note"] == body["note"]
        uid = s.user_id
        if self.timers.get(uid):  # starting while running stops the old one and books it
            self._booked_entry(uid, self.timers[uid], None)
        self.timers[uid] = dict(body)
        self.dirty |= {"entries"}

    @rule(data=st.data(), note=maybe_none(TEXT))
    def timer_stop(self, data, note):
        self.tick()
        s = data.draw(self.actor())
        before = {e["id"] for e in self.call("GET", "/entries", self.mint(self.admin_id())).json()}
        days = {date.today().isoformat()}  # the server stamps the entry date; accept the day before/after the call
        r = self.call("POST", "/timer/stop", s, json={"note": note})
        days.add(date.today().isoformat())
        if (g := self.gate(s)) is not None:
            assert r.status_code == g
            return
        assert r.status_code == 200
        t = self.timers.get(s.user_id)
        if not t:
            assert r.json() == {"running": False}
            return
        e = r.json()["entry"]
        assert e["id"] not in before and e["user_id"] == s.user_id
        assert e["billable"] is (not self.is_internal(t["project_id"]))  # internal projects are never billable
        assert e["date"] in days and 1 <= e["minutes"] <= 2
        assert e.get("project_id") == t["project_id"] and e.get("task_id") == t["task_id"]
        assert e["note"] == (note if note is not None else t["note"])
        self.m["entries"][e["id"]] = {k: v for k, v in e.items() if v is not None and k not in ("created", "updated")}
        self.timers[s.user_id] = None
        self.dirty |= {"entries"}
        assert self.call("GET", "/timer", s).json()["running"] is False

    def is_internal(self, pid) -> bool:
        return self.m["projects"].get(pid, {}).get("kind") == "internal"

    @rule(data=st.data(), note=maybe_none(TEXT), has=st.tuples(st.booleans(), st.booleans(), st.booleans()))
    def timer_update(self, data, note, has):
        """PATCH /timer: only the given fields change, the start is kept; a project change without a task clears
        the task; 409 without a running timer; unknown project/task and a foreign task are 422."""
        self.tick()
        s = data.draw(self.actor())
        body = {}
        if has[0]:
            body["project_id"] = data.draw(self.ref("projects"))
        if has[1]:
            body["task_id"] = data.draw(self.ref("tasks"))
        if has[2]:
            body["note"] = note
        r = self.call("PATCH", "/timer", s, json=body)
        if (g := self.gate(s)) is not None:
            assert r.status_code == g
            return
        cur = self.timers.get(s.user_id)
        if not cur:
            assert r.status_code == 409 and r.json() == {"detail": "No timer is running"}, r.text
            return
        pid = body["project_id"] if "project_id" in body else cur["project_id"]
        tid = body["task_id"] if "task_id" in body else cur["task_id"]
        if "project_id" in body and "task_id" not in body and pid != cur["project_id"]:
            tid = None
        task_rec = self.m["tasks"].get(tid)
        if pid and pid not in self.m["projects"]:
            self._assert_detail(r, 422, "Unknown project")
            return
        if tid and task_rec is None:
            self._assert_detail(r, 422, "Unknown task")
            return
        if tid and task_rec.get("project_id") != pid:
            self._assert_detail(r, 422, "The task does not belong to the project")
            return
        assert r.status_code == 200, r.text
        got = r.json()
        assert got["running"] is True and got.get("project_id") == pid and got.get("task_id") == tid
        new_note = body["note"] if body.get("note") is not None else cur["note"]
        assert got["note"] == new_note
        self.timers[s.user_id] = {"project_id": pid, "task_id": tid, "note": new_note}

    def _assert_detail(self, r, code, detail):
        assert r.status_code == code and r.json() == {"detail": detail}, r.text

    @rule(data=st.data(), note=maybe_none(TEXT))
    def timer_discard(self, data, note):
        """POST /timer/stop with discard=true resets the timer and writes no entry."""
        self.tick()
        s = data.draw(self.actor())
        before = {e["id"] for e in self.call("GET", "/entries", self.mint(self.admin_id())).json()}
        r = self.call("POST", "/timer/stop", s, json={"discard": True, "note": note})
        if (g := self.gate(s)) is not None:
            assert r.status_code == g
            return
        assert r.status_code == 200 and r.json() == {"running": False}, r.text
        after = {e["id"] for e in self.call("GET", "/entries", self.mint(self.admin_id())).json()}
        assert after == before
        self.timers[s.user_id] = None
        assert self.call("GET", "/timer", s).json()["running"] is False

    def _booked_entry(self, uid, t, note):
        boss = self.mint(self.admin_id())
        mine = [e for e in self.call("GET", "/entries", boss).json() if e.get("user_id") == uid]
        known = {i for i in self.m["entries"]}
        new = [e for e in mine if e["id"] not in known]
        assert len(new) == 1, new
        e = new[0]
        self.m["entries"][e["id"]] = {k: v for k, v in e.items() if k not in ("created", "updated")}

    # ------------------------------------------------------------------ rules: generic CRUD
    @precondition(lambda self: sum(len(v) for v in self.m.values()) < 70)
    @rule(data=st.data(), coll=st.sampled_from(CRUD))
    def create(self, data, coll):
        self.tick()
        self.op_create(data.draw(self.actor()), coll, data.draw(self.body_st(coll)))

    def mismatch(self, coll, body, old=None) -> bool:
        """Mirror of the project/customer rule: a write of offers, invoices or contracts is refused (422) when both
        customer and project are set, the project has a customer, and the customer or project changed vs the record.
        A field the request leaves out (or sends as null) keeps the stored value."""
        if coll not in ("offers", "order_confirmations", "invoices", "contracts"):
            return False
        old = old or {}
        cid = body.get("customer_id") if body.get("customer_id") is not None else old.get("customer_id")
        pid = body.get("project_id") if body.get("project_id") is not None else old.get("project_id")
        if not cid or not pid:
            return False
        if old and old.get("customer_id") == cid and old.get("project_id") == pid:
            return False
        proj = self.m["projects"].get(pid)
        return bool(proj and proj.get("customer_id") and proj["customer_id"] != cid)

    def unknown_project(self, body, old=None) -> bool:
        """Mirror of the reference check: a project_id that is new or changed vs the stored record must name a live
        project (422 "Unknown project"); an unchanged id is not re-checked, null keeps the stored value."""
        pid = body.get("project_id")
        if pid is None or (old and old.get("project_id") == pid):
            return False
        return pid not in self.m["projects"]

    def assert_unknown_project(self, r):
        assert r.status_code == 422 and r.json() == {"detail": "Unknown project"}, r.text

    def project_users(self, pid) -> bool:
        """Does anything in the model still reference the project (so that deleting it is refused)?"""
        return (
            any(
                r.get("project_id") == pid
                for c in ("entries", "contracts", "offers", "order_confirmations", "invoices", "tasks", "expenses")
                for r in self.m[c].values()
            )
            or any(o.get("project_id") == pid for o in self.inc.values())
            or any(a["project_id"] == pid for a in self.allocs.values())
            or any(t and t.get("project_id") == pid for t in self.timers.values())
        )

    def assert_refused_by_rule(self, r):
        assert r.status_code == 422 and r.json() == {"detail": "Project belongs to another customer"}, r.text

    def day_over_24h(self, body, old, actor_user, rid=None) -> bool:
        """Mirror of the day-total rule: one person cannot book more than 24 hours on a day."""
        exp = self.expected("entries", body, old, actor_user)
        total = int(round(float(exp.get("minutes") or 0)))
        for eid, e in self.m["entries"].items():
            if eid != rid and e.get("user_id") == exp.get("user_id") and e.get("date") == exp.get("date"):
                total += int(e.get("minutes") or 0)
        return total > 1440

    def assert_refused_day_total(self, r):
        assert r.status_code == 422 and "a day has only 24" in r.json()["detail"], r.text

    @staticmethod
    def project_kind_for(body, old) -> str:
        """``kind`` as stored: the given one, else derived from the customer on create, else the stored one."""
        if body.get("kind") is not None:
            return body["kind"]
        if old is None:
            return "customer" if body.get("customer_id") else "internal"
        return old["kind"]

    def invalid(self, coll, body) -> bool:
        """Mirror of the strict request models: what the API refuses with 422 before any service rule."""
        if coll == "projects":
            kind, cust = body.get("kind"), body.get("customer_id")
            return (
                "personal" in body
                or (body.get("budget_hours") is not None and body["budget_hours"] <= 0)
                or (kind == "customer" and not cust)
                or (kind == "internal" and bool(cust))
            )
        if coll == "contracts":
            hpw, total = body.get("hours_per_week"), body.get("total_hours")
            return (
                body.get("project_id") is None
                or (hpw is None) == (total is None)
                or (hpw is not None and not 0 < hpw <= 10_000)
                or (total is not None and not 0 < total <= 100_000)
            )
        plan = body.get("plan") if coll == "offers" else None
        if plan:
            hpw, total = plan.get("hours_per_week"), plan.get("total_hours")
            return (
                (hpw is not None and total is not None)
                or (hpw is not None and not 0 < hpw <= 10_000)
                or (total is not None and not 0 < total <= 100_000)
            )
        return False

    def project_refusal(self, body, old) -> int | None:
        """The project service rules after validation: kind against customer (422), and a project that has offers,
        contracts or invoices cannot become internal (409)."""
        kind, cust = self.project_kind_for(body, old), body.get("customer_id")
        if (
            body.get("kind") is None
            and old is not None
            and kind == "customer"
            and not cust
            and not old.get("customer_id")
        ):
            return (
                None  # a customer project without a customer (made by accepting a customer-less offer) stays editable
            )
        if (kind == "customer" and not cust) or (kind == "internal" and cust):
            return 422
        if old is not None and kind == "internal" and old["kind"] != "internal":
            pid = old["id"]
            if any(r.get("project_id") == pid for c in ("offers", "order_confirmations", "contracts", "invoices")
                   for r in self.m[c].values()):  # fmt: skip
                return 409
        return None

    def internal_conflict(self, coll, body, old=None) -> bool:
        """Offers, contracts and invoices cannot be put on an internal project (409); an unchanged link is not checked
        again (a field the request leaves out keeps the stored value)."""
        if coll not in ("offers", "order_confirmations", "invoices", "contracts"):
            return False
        old = old or {}
        pid = body.get("project_id") if body.get("project_id") is not None else old.get("project_id")
        if not pid or (old and old.get("project_id") == pid):
            return False
        return self.m["projects"].get(pid, {}).get("kind") == "internal"

    def assert_refused_internal(self, r):
        assert r.status_code == 409, r.text
        assert r.json() == {"detail": "Internal projects cannot have offers, contracts or invoices"}, r.text

    def assert_refused_unbillable(self, r):
        assert r.status_code == 422 and r.json() == {"detail": "Internal projects cannot be billed"}, r.text

    def op_create(self, s, coll, body):
        r = self.call("POST", f"/{coll}", s, json=body)
        if (g := self.gate(s, boss_only=coll not in MEMBER_OWN)) is not None:
            assert r.status_code == g, (coll, r.status_code, r.text)
            return
        if self.invalid(coll, body):
            assert r.status_code == 422, (coll, body, r.text)
            return
        if coll == "projects" and (code := self.project_refusal(body, None)):
            assert r.status_code == code, (body, r.text)
            return
        if coll in ("entries", "contracts", "tasks", "expenses") and self.unknown_project(body):
            self.assert_unknown_project(r)
            return
        if self.internal_conflict(coll, body):
            self.assert_refused_internal(r)
            return
        if self.mismatch(coll, body):
            self.assert_refused_by_rule(r)
            return
        if coll == "entries" and self.day_over_24h(body, None, self.m["users"][s.user_id]):
            self.assert_refused_day_total(r)
            return
        assert r.status_code == 200, r.text
        exp = self.expected(coll, body, None, self.m["users"][s.user_id]) | {"id": r.json()["id"]}
        self.check_record(coll, exp, r.json())
        self.m[coll][exp["id"]] = exp
        self.dirty.add(coll)

    @precondition(lambda self: any(self.m[c] for c in CRUD))
    @rule(data=st.data(), coll=st.sampled_from(CRUD))
    def update(self, data, coll):
        self.tick()
        s = data.draw(self.actor())
        ids = list(self.m[coll]) + [DEAD_ID]
        rid = data.draw(st.sampled_from(ids))
        body = data.draw(self.body_st(coll))
        r = self.call("PUT", f"/{coll}/{rid}", s, json=body)
        if (g := self.gate(s)) is not None:
            assert r.status_code == g
            return
        old = self.m[coll].get(rid)
        me = self.m["users"][s.user_id]
        if me["role"] != "boss" and coll not in MEMBER_OWN:
            assert r.status_code == 403  # the area check comes before the lookup: nothing is revealed
            return
        if self.invalid(coll, body):
            assert r.status_code == 422, (coll, body, r.text)  # validation comes before the lookup
            return
        if old is None:
            assert r.status_code == 404
            return
        if me["role"] != "boss" and (coll not in MEMBER_OWN or old.get("user_id") != me["id"]):
            assert r.status_code == 403
            return
        if coll == "entries" and old.get("invoice_id") and me["role"] != "boss":
            assert r.status_code == 403
            return
        if coll == "projects" and (code := self.project_refusal(body, old)):
            assert r.status_code == code, (body, r.text)
            return
        if coll in ("entries", "contracts", "tasks", "expenses") and self.unknown_project(body, old):
            self.assert_unknown_project(r)
            return
        if self.internal_conflict(coll, body, old):
            self.assert_refused_internal(r)
            return
        if self.mismatch(coll, body, old):
            self.assert_refused_by_rule(r)
            return
        if coll == "entries" and self.day_over_24h(body, old, me, rid):
            self.assert_refused_day_total(r)
            return
        assert r.status_code == 200, r.text
        exp = self.expected(coll, body, old, me) | {"id": rid}
        self.check_record(coll, exp, r.json())
        self.m[coll][rid] = exp
        self.dirty.add(coll)

    @precondition(lambda self: any(self.m[c] for c in (*CRUD, *DOCS)))
    @rule(data=st.data(), coll=st.sampled_from((*CRUD, *DOCS)))
    def delete(self, data, coll):
        self.tick()
        s = data.draw(self.actor())
        rid = data.draw(st.sampled_from(list(self.m[coll]) + [DEAD_ID]))
        r = self.call("DELETE", f"/{coll}/{rid}", s)
        if (g := self.gate(s)) is not None:
            assert r.status_code == g
            return
        old = self.m[coll].get(rid)
        if coll == "invoices" and old is not None and (old.get("number") or old["status"] != "draft"):
            assert r.status_code == 409  # issued invoices are credited, never deleted (gapless numbering)
            return
        if coll == "order_confirmations" and old is not None and old.get("number"):
            assert r.status_code == 409  # numbered order confirmations are cancelled, never deleted
            return
        me = self.m["users"][s.user_id]
        if me["role"] != "boss" and coll not in MEMBER_OWN:
            assert r.status_code == 403
            return
        if old is not None and me["role"] != "boss":
            own = coll in MEMBER_OWN and old.get("user_id") == me["id"] and not old.get("invoice_id")
            if not own:
                assert r.status_code == 403
                return
        if coll == "projects" and old is not None and self.project_users(rid):
            # a project still used by entries, contracts, offers, invoices, tasks, expenses, incoming offers, allocations or a
            # timer cannot be deleted (the machine never creates trips, saved scenarios or legacy timers)
            assert r.status_code == 409 and "archive it instead" in r.text, r.text
            return
        assert r.status_code == 204
        if old is None:
            return
        del self.m[coll][rid]
        self.graveyard.append(rid)
        if coll == "invoices":
            for e in self.m["entries"].values():
                if e.get("invoice_id") == rid:
                    del e["invoice_id"]
            self.dirty.add("entries")
        self.dirty.add(coll)

    @precondition(lambda self: any(self.m[c] for c in (*CRUD, *DOCS)))
    @rule(data=st.data(), coll=st.sampled_from((*CRUD, *DOCS)))
    def get_one(self, data, coll):
        self.tick()
        s = data.draw(self.actor())
        rid = data.draw(st.sampled_from(list(self.m[coll]) + [DEAD_ID]))
        r = self.call("GET", f"/{coll}/{rid}", s)
        if (g := self.gate(s)) is not None:
            assert r.status_code == g
            return
        old, me = self.m[coll].get(rid), self.m["users"][s.user_id]
        if me["role"] != "boss" and coll not in ("projects", "tasks", "entries", "absences"):
            assert r.status_code == 403  # the area check comes before the lookup
        elif old is None:
            assert r.status_code == 404
        elif me["role"] != "boss" and coll in ("projects", "tasks"):
            # every user sees every project and task, without rates, budgets and notes
            assert r.status_code == 200
            body = r.json()
            assert body["id"] == rid
            assert not ({"rate", "notes", "budget_hours"} & set(body)), body
        elif me["role"] != "boss" and (
            coll not in ("projects", "tasks", "entries", "absences")
            or (coll in MEMBER_OWN and old.get("user_id") != me["id"])
        ):
            assert r.status_code == 403
        else:
            assert r.status_code == 200
            self.check_record(coll, old, r.json()) if coll not in DOCS else None

    # ------------------------------------------------------------------ rules: offers & invoices
    @precondition(lambda self: len(self.m["offers"]) + len(self.m["invoices"]) < 14)
    @rule(data=st.data(), coll=st.sampled_from(["offers", "invoices"]))
    def create_doc(self, data, coll):
        self.tick()
        self.op_create_doc(data.draw(self.actor()), coll, data.draw(self.doc_st(coll)))

    def op_create_doc(self, s, coll, body):
        days = {date.today().isoformat()}  # the server stamps a missing date: accept the day before/after the call
        r = self.call("POST", f"/{coll}", s, json=body)
        days.add(date.today().isoformat())
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        if self.invalid(coll, body):
            assert r.status_code == 422, (coll, body, r.text)
            return
        if self.unknown_project(body):
            self.assert_unknown_project(r)
            return
        if self.internal_conflict(coll, body):
            self.assert_refused_internal(r)
            return
        if self.mismatch(coll, body):
            self.assert_refused_by_rule(r)
            return
        assert r.status_code == 200, r.text
        exp = self.doc_expected(coll, body, None) | {"id": r.json()["id"]}
        settle_default_date(exp, r.json(), days)
        self.check_record(coll, exp, r.json())
        self.m[coll][exp["id"]] = exp
        self.bodies[exp["id"]] = body
        self.dirty.add(coll)

    @precondition(lambda self: self.m["offers"] or self.m["invoices"] or self.m["order_confirmations"])
    @rule(
        data=st.data(),
        coll=st.sampled_from(DOCS),
        status=st.sampled_from([None, "draft", "final", "sent", "paid", "cancelled", "accepted", "rejected"]),
        paid=DATES,
    )
    def update_doc(self, data, coll, status, paid):
        """PUT replaces the document; this also covers 'mark as paid' and every status change."""
        self.tick()
        if not self.m[coll]:
            return
        s = data.draw(self.actor())
        rid = data.draw(st.sampled_from(list(self.m[coll])))
        issued = self.is_issued(coll, self.m[coll][rid])
        if issued:
            # an issued invoice is frozen (spec 2.1): the body repeats the stored one, with at most the changeable
            # fields (due_date, notes, reference) moved, or one frozen field changed on purpose
            fresh = copy.deepcopy(self.bodies[rid])
            mode = data.draw(st.sampled_from(["same", "allowed", "allowed", "frozen"]))
            if mode == "allowed":
                for k, gen in (("due_date", maybe_none(iso_days(5, 40))), ("notes", maybe_none(TEXT)),
                               ("reference", maybe_none(TEXT))):  # fmt: skip
                    if data.draw(st.booleans()):
                        fresh[k] = data.draw(gen)
            elif mode == "frozen":
                fresh["title"] = (fresh.get("title") or "") + "!"
        else:
            fresh = data.draw(self.doc_st(coll)) if data.draw(st.booleans()) else None
        self.op_update_doc(s, coll, rid, status, paid, fresh)

    def op_update_doc(self, s, coll, rid, status, paid, fresh=None):
        if coll == "order_confirmations" and self.revives_second_live_oc(self.m[coll][rid], status):
            return  # two live order confirmations of one offer: what the PO routes then do is not specified
        issued = self.is_issued(coll, self.m[coll][rid])
        body = copy.deepcopy(fresh if fresh is not None else self.bodies[rid])
        body.pop("paid_date", None)
        if status is None:
            body.pop("status", None)  # an omitted status keeps the old one
        else:
            body["status"] = status
        if status == "paid":
            body["paid_date"] = paid
        days = {date.today().isoformat()}  # the server stamps a missing date: accept the day before/after the call
        r = self.call("PUT", f"/{coll}/{rid}", s, json=body)
        days.add(date.today().isoformat())
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        if self.invalid(coll, body):
            assert r.status_code == 422, (coll, body, r.text)
            return
        old = self.m[coll][rid]
        if coll == "invoices" and not old.get("number") and status not in (None, "draft"):
            # spec 2.1: an unnumbered draft only changes through finalize
            assert r.status_code == 409 and "finalize the draft instead" in r.text, r.text
            return
        if issued:
            self.check_issued_update(rid, body, r)
            return
        if coll == "invoices" and old["status"] == "cancelled" and status in ("sent", "paid"):
            return  # a cancelled (never issued) invoice goes back to final only via reopen: see the open decision
        if coll == "invoices" and old["status"] == "final" and status in ("sent", "paid"):
            self.check_issue_from_final(rid, body, r, days)
            return
        if self.unknown_project(body, self.m[coll][rid]):
            self.assert_unknown_project(r)
            return
        if self.internal_conflict(coll, body, self.m[coll][rid]):
            self.assert_refused_internal(r)
            return
        if self.mismatch(coll, body, self.m[coll][rid]):
            self.assert_refused_by_rule(r)
            return
        if (refusal := self.status_refusal(coll, body)) is not None:
            assert (r.status_code, r.json()) == (422, {"detail": refusal}), (coll, body.get("status"), r.text)
            return
        if coll == "order_confirmations" and (refusal := self.oc_refusal(body, self.m[coll][rid])) is not None:
            assert (r.status_code, r.json()) == (refusal[0], {"detail": refusal[1]}), (body.get("status"), r.text)
            return
        if (detail := self.transition_refusal(coll, body, self.m[coll][rid])) is not None:
            assert r.status_code == 409 and r.json() == {"detail": detail}, (body.get("status"), r.status_code, r.text)
            return
        assert r.status_code == 200, r.text
        exp = self.doc_expected(coll, body, self.m[coll][rid]) | {"id": rid}
        settle_default_date(exp, r.json(), days)
        self.check_record(coll, exp, r.json())
        self.m[coll][rid], self.bodies[rid] = exp, body
        self.dirty.add(coll)

    def check_issue_from_final(self, rid, body, r, days):
        """PUT ``sent`` / ``paid`` on a ``final`` invoice is Mark as sent (alpha9-merge.md 1): the edits go through the
        normal write rules first (as ``final``), then the snapshot is taken from the document as it is now and, for
        ``paid``, a payment of the open amount dated ``paid_date`` is booked."""
        old = self.m["invoices"][rid]
        want_paid = body["status"] == "paid"
        as_final = {k: v for k, v in body.items() if k != "paid_date"} | {"status": "final"}
        day = body.get("date") or old["date"]
        if want_paid and (body["paid_date"] < day or body["paid_date"] > date.today().isoformat()):
            assert r.status_code == 422, (body["paid_date"], day, r.status_code, r.text)
            return
        if self.unknown_project(as_final, old):
            self.assert_unknown_project(r)
            return
        if self.internal_conflict("invoices", as_final, old):
            self.assert_refused_internal(r)
            return
        if self.mismatch("invoices", as_final, old):
            self.assert_refused_by_rule(r)
            return
        if (refusal := self.status_refusal("invoices", as_final)) is not None:
            assert (r.status_code, r.json()) == (422, {"detail": refusal}), r.text
            return
        assert r.status_code == 200, (body.get("status"), r.status_code, r.text)
        exp = self.doc_expected("invoices", as_final, old) | {"id": rid}
        settle_default_date(exp, r.json(), days)
        exp["status"] = "sent"
        exp.setdefault("paid_date", None)  # the key is always present on an issued invoice
        totals = oracle.doc_totals(exp, self.settings["kleinunternehmer"])
        self.frozen[rid] = totals  # the snapshot is taken now, from the document as it stands after the edit
        if want_paid and totals["gross"] != 0:  # nothing open: no payment, the status stays
            exp["status"], exp["paid_date"] = "paid", body["paid_date"]
        self.check_record("invoices", exp, r.json())
        self.m["invoices"][rid] = exp
        self.bodies[rid] = {k: v for k, v in as_final.items() if k != "status"} | {"status": exp["status"]}
        self.dirty.add("invoices")

    def check_issued_update(self, rid, body, r):
        """PUT of an issued invoice (spec 2.1, 2.2): only due_date / notes / reference move; a legacy ``paid`` request
        books a payment of the open amount; a label (sent/accepted/rejected) only while nothing is paid."""
        old = self.m["invoices"][rid]
        known = ("customer_id", "project_id", "lines", "title", "date", "vat_rate", "service_from")
        if any(k in body and not self.same_frozen(k, body[k], old.get(k)) for k in known):
            assert r.status_code == 409, r.text
            return
        req, cur = body["status"], old["status"]
        new_status, new_paid = cur, old.get("paid_date")
        err = None
        if req == cur:
            if req == "paid" and body["paid_date"] != old.get("paid_date"):
                err = 409  # the payment date cannot be changed
        elif req == "paid":
            if oracle.doc_totals(old, False)["gross"] == 0:
                pass  # nothing is open: no payment, the status stays
            elif body["paid_date"] < old["date"] or body["paid_date"] > date.today().isoformat():
                err = 422
            else:
                new_status, new_paid = "paid", body["paid_date"]
        elif req in ("sent", "accepted", "rejected"):
            if cur == "paid":
                err = 409  # reverse the payment instead
            else:
                new_status = req
        else:
            err = 409  # draft / cancelled
        if err:
            assert r.status_code == err, (err, r.status_code, r.text)
            return
        assert r.status_code == 200, r.text
        exp = {**old, "status": new_status, "paid_date": new_paid}
        for k in ("due_date", "notes", "reference"):
            if k in body:
                if body[k] is None:
                    exp.pop(k, None)
                else:
                    exp[k] = body[k]
        self.check_record("invoices", exp, r.json())
        self.m["invoices"][rid] = exp
        self.bodies[rid] = {**body, "status": new_status}
        self.bodies[rid].pop("paid_date", None)
        self.dirty.add("invoices")

    @staticmethod
    def same_frozen(key, new, old):
        if key == "lines":

            def norm(ls):
                return [{k: v for k, v in ln.items() if k != "amount" and v is not None} for ln in ls]

            return norm(new) == norm(old)
        return (new or None) == (old or None)

    def next_number(self, coll, year):
        """Sequences are per document type and per year of the document date; a counter never moves back."""
        prefix = {"invoices": "RE", "offers": "AN", "order_confirmations": "AB"}[coll]  # AB: its own counter
        n = self.counters.get((prefix, year), 0) + 1
        self.counters[(prefix, year)] = n
        return f"{prefix}-{year}-{n:04d}"

    @precondition(lambda self: self.m["offers"] or self.m["invoices"] or self.m["order_confirmations"])
    @rule(data=st.data(), coll=st.sampled_from(DOCS))
    def finalize(self, data, coll):
        self.tick()
        s = data.draw(self.actor())
        self.op_finalize(s, coll, data.draw(st.sampled_from(list(self.m[coll]) + [DEAD_ID])))

    def op_finalize(self, s, coll, rid):
        r = self.call("POST", f"/{coll}/{rid}/finalize", s)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        doc = self.m[coll].get(rid)
        if doc is None:
            assert r.status_code == 404
            return
        if not doc.get("customer_id") or not doc["lines"]:
            assert r.status_code == 400
            return
        assert r.status_code == 200, r.text
        new = dict(doc)
        base = date.fromisoformat(new["date"]) if new.get("date") else TODAY
        if not new.get("number"):
            new["number"] = self.next_number(coll, base.year)
        if new["status"] == "draft":
            new["status"] = "sent" if coll == "offers" else "final"  # a finalized invoice is not sent yet
        if coll == "invoices":
            # no snapshot here (alpha9-merge.md 1): Mark as sent takes it, see check_issue_from_final
            if self.is_issued(coll, new):
                new.setdefault("paid_date", None)  # the key is always present on an issued invoice
            new.setdefault("due_date", (base + timedelta(days=14)).isoformat())
        elif coll == "offers":
            new.setdefault("valid_until", (base + timedelta(days=30)).isoformat())
        self.check_record(coll, new, r.json())
        self.m[coll][rid] = new
        self.bodies[rid] = {**self.bodies[rid], "status": new["status"]}
        self.dirty.add(coll)

    @precondition(lambda self: any(i["status"] == "final" for i in self.m["invoices"].values()))
    @rule(data=st.data(), status=st.sampled_from(["sent", "sent", "paid", "cancelled"]), paid=DATES)
    def mark_final_invoice(self, data, status, paid):
        """Mark as sent / sent-and-paid / cancel a ``final`` invoice as stored: sent and paid issue it (snapshot taken
        now), cancelled never issues it (alpha9-merge.md 1)."""
        self.tick()
        s = data.draw(self.actor())
        rid = data.draw(st.sampled_from([k for k, i in self.m["invoices"].items() if i["status"] == "final"]))
        self.op_update_doc(s, "invoices", rid, status, paid)

    @precondition(lambda self: self.m["invoices"])
    @rule(data=st.data(), what=st.sampled_from(["payment", "storno", "partial", "write_off", "settle"]))
    def money_on_unsent_invoice(self, data, what):
        """Payments, credit notes, write-offs and settle-discount need an issued invoice: on a draft, final or
        cancelled one they are 409 ``The invoice is not sent yet. Mark it as sent first.`` and change nothing."""
        self.tick()
        open_ids = [k for k, i in self.m["invoices"].items() if not self.is_issued("invoices", i)]
        if not open_ids:
            return
        rid = data.draw(st.sampled_from(open_ids))
        boss, day = self._boss(), date.today().isoformat()
        if what == "payment":
            r = self.call("POST", f"/invoices/{rid}/payments", boss, json={"date": day, "amount": "1.00"})
        elif what == "settle":
            r = self.call("POST", f"/invoices/{rid}/settle-discount", boss, json={"date": day, "amount_paid": "1.00"})
        else:
            body = {"credit_kind": what, "date": day, "reason": "test"}
            if what == "partial":
                body["amounts"] = {"19": "1.00"}
            r = self.call("POST", f"/invoices/{rid}/credit-notes", boss, json=body)
        assert (r.status_code, r.json()) == (409, {"detail": "The invoice is not sent yet. Mark it as sent first."}), (
            what,
            self.m["invoices"][rid]["status"],
            r.status_code,
            r.text,
        )

    @precondition(lambda self: self.m["invoices"])
    @rule(
        data=st.data(),
        reason=st.sampled_from(["never left my hands", "  padded  ", "a" * 500, "", "   ", "a" * 501]),
        as_token=st.booleans(),
    )
    def reopen(self, data, reason, as_token):
        """POST /invoices/{id}/reopen: boss session only; sent or cancelled -> final (not sent yet), nothing else."""
        self.tick()
        rid = data.draw(st.sampled_from(list(self.m["invoices"]) + [DEAD_ID]))
        live = [t for t in self.tokens if not self.tok_dead(t)]
        if as_token and live:
            r = self.call("POST", f"/invoices/{rid}/reopen", Session(live[0]["secret"], None, 0), json={"reason": reason},
                          headers={"X-Forwarded-For": "10.7.0.1"})  # fmt: skip
            assert r.status_code == 403, r.text  # session-only: an API token never reopens, whatever its scope
            return
        s = data.draw(self.actor())
        r = self.call("POST", f"/invoices/{rid}/reopen", s, json={"reason": reason})
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g, r.text
            return
        if not reason.strip() or len(reason.strip()) > 500:
            assert r.status_code == 422, r.text  # the body is validated before the lookup
            return
        inv = self.m["invoices"].get(rid)
        if inv is None:
            assert r.status_code == 404, r.text
            return
        old_status = inv["status"]
        if old_status == "paid":
            assert r.status_code == 409 and r.json() == {"detail": "Reverse the payment first: set the status to sent."}
            return
        if old_status == "final":
            assert r.status_code == 409 and r.json() == {"detail": "The invoice is not sent yet."}, r.text
            return
        if old_status not in ("sent", "cancelled") or not inv.get("number"):
            assert r.status_code == 409, (old_status, r.text)
            return
        assert r.status_code == 200, r.text
        new = {**inv, "status": "final"}  # number, date and every other field stay
        new.pop("cancelled_unsent", None)  # reopen clears the marker and (not posted) drops the snapshot
        self.frozen.pop(rid, None)
        self.check_record("invoices", new, r.json())
        self.m["invoices"][rid] = new
        self.bodies[rid] = {**self.bodies[rid], "status": "final"}
        self.dirty.add("invoices")

    @precondition(lambda self: self.m["offers"] or self.m["invoices"] or self.m["order_confirmations"])
    @rule(data=st.data(), coll=st.sampled_from(DOCS))
    def fetch_pdf(self, data, coll):
        self.tick()
        s = data.draw(self.actor())
        rid = data.draw(st.sampled_from(list(self.m[coll]) + [DEAD_ID]))
        r = self.call("GET", f"/{coll}/{rid}/pdf", s)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
        elif rid not in self.m[coll]:
            assert r.status_code == 404
        else:
            assert r.status_code == 200 and r.content.startswith(b"%PDF-") and r.content.rstrip().endswith(b"%%EOF")
            assert r.headers["content-type"] == "application/pdf"

    def entry_rate(self, e):
        return oracle.resolve_rate(e, self.m["tasks"], self.m["projects"], self.m["customers"], self.m["users"], 80)

    @rule(
        data=st.data(),
        by_customer=st.booleans(),
        by_project=st.booleans(),
        lo=maybe_none(iso_days(-25, 0)),
        hi=maybe_none(iso_days(-3, 8)),
    )
    def invoice_from_time(self, data, by_customer, by_project, lo, hi):
        self.tick()
        s = data.draw(self.actor())
        cust = data.draw(self.ref("customers", none=False)) if by_customer else None
        proj = data.draw(self.ref("projects", none=False)) if by_project else None
        days = {date.today().isoformat()}  # server-stamped invoice date: accept the day before/after the call
        r = self.call(
            "POST", "/invoices/from-time", s, json={"customer_id": cust, "project_id": proj, "from": lo, "to": hi}
        )
        days.add(date.today().isoformat())
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        # one customer per invoice: the one asked for, else the chosen project's customer
        prec = self.m["projects"].get(proj) if proj else None
        if proj and prec is None:
            assert r.status_code == 404, r.text
            return
        if prec and prec["kind"] == "internal":
            self.assert_refused_unbillable(r)
            return
        cust = cust or (prec or {}).get("customer_id")
        if not cust:
            assert r.status_code == 422, r.text
            return
        if cust not in self.m["customers"]:
            assert r.status_code == 404, r.text
            return
        picked, groups = [], {}
        for e in self.m["entries"].values():
            p = self.m["projects"].get(e.get("project_id"))
            if e.get("invoice_id") or not e["billable"] or not p or p["kind"] == "internal":
                continue
            if (lo and e["date"] < lo) or (hi and e["date"] > hi):
                continue
            if (proj and p["id"] != proj) or p.get("customer_id") != cust:
                continue
            t = self.m["tasks"].get(e.get("task_id"))
            key = (p["id"], t["id"] if t else None, self.entry_rate(e))
            groups.setdefault(key, [0, p, t])[0] += e["minutes"]
            picked.append(e)
        if not picked:
            assert r.status_code == 400, r.text
            return
        assert r.status_code == 200, r.text
        inv = r.json()
        want = sorted((p["name"] + (" – " + t["name"] if t else ""), round(mins / 60, 2), rate, "h")
                      for (_, _, rate), (mins, p, t) in groups.items())  # fmt: skip
        got = sorted((ln["description"], ln["qty"], dec(ln["price"], "price"), ln["unit"]) for ln in inv["lines"])
        assert len(want) == len(got) and all(a[0] == b[0] and approx(a[1], b[1]) and a[2] == b[2] and a[3] == b[3]
                                             for a, b in zip(want, got)), (want, got)  # fmt: skip
        assert sum(dec(ln["amount"], "amount") for ln in inv["lines"]) == sum(
            oracle.line_amount(ln) for ln in inv["lines"]
        )
        dates = sorted(e["date"] for e in picked)
        assert inv["status"] == "draft" and inv["service_from"] == dates[0] and inv["service_to"] == dates[-1]
        assert inv["vat_rate"] == 19 and inv["date"] in days and ("number" not in inv)
        assert inv["customer_id"] == cust
        assert inv.get("project_id") == proj if proj else "project_id" not in inv
        for e in picked:
            e["invoice_id"] = inv["id"]
        offer = self.m["offers"].get((prec or {}).get("offer_id"))
        for k in ("po_number", "po_date"):  # the customer's order of the project's offer is printed on its invoices
            assert inv.get(k) == (offer or {}).get(k), (k, inv, offer)
        body = {k: v for k, v in inv.items() if k not in ("id", "created", "updated", "number")}
        body["lines"] = [self.line_to_model(ln) for ln in body["lines"]]
        exp = self.doc_expected("invoices", {**body, "status": "draft"}, None) | {"id": inv["id"]}
        self.m["invoices"][inv["id"]] = exp
        self.bodies[inv["id"]] = body
        self.dirty |= {"entries", "invoices"}

    @precondition(lambda self: self.m["offers"])
    @rule(data=st.data())
    def accept_offer(self, data):
        self.tick()
        s = data.draw(self.actor())
        rid = data.draw(st.sampled_from(list(self.m["offers"])))
        r = self.call("POST", f"/offers/{rid}/accept", s)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        if not self.m["offers"][rid].get("number") or self.m["offers"][rid]["status"] not in ("sent", "accepted"):
            assert r.status_code == 409 and r.json() == {"detail": "Finalize and send the offer first."}, r.text
            return
        if any(c.get("offer_id") == rid for c in self.m["contracts"].values()) or any(
            p.get("offer_id") == rid for p in self.m["projects"].values()
        ):
            # a second accept would create a second project and contract (R1.2)
            assert r.status_code == 409 and r.json() == {
                "detail": "The contract or project for this offer already exists."
            }, r.text
            return
        offer0 = self.m["offers"][rid]
        plan0 = offer0.get("plan") or {}
        existing0 = self.m["projects"].get(offer0.get("project_id"))
        has_plan = bool(plan0.get("start") and plan0.get("end"))
        hours = {}
        if has_plan:
            if plan0.get("hours_per_week"):
                hours = {"hours_per_week": plan0["hours_per_week"]}
            elif plan0.get("total_hours"):
                hours = {"total_hours": plan0["total_hours"]}
            else:
                h_lines = [ln for ln in offer0.get("lines") or [] if ln.get("unit") == "h"]
                if h_lines:
                    hours = {"total_hours": round(sum(ln["qty"] for ln in h_lines), 2)}
        if existing0 and existing0["kind"] == "internal":
            assert r.status_code == 409, r.text  # the whole accept is rolled back
            assert r.json() == {"detail": "Internal projects cannot have offers, contracts or invoices"}
            return
        if has_plan and not hours:
            assert r.status_code == 422, r.text  # no hour field in the plan and no hour lines: rolled back
            assert r.json() == {"detail": "The offer has no hours to plan"}
            return
        if has_plan and self.mismatch(
            "contracts", {"customer_id": offer0.get("customer_id"), "project_id": offer0.get("project_id")}
        ):
            # the contract would take another customer's project: the whole accept is rolled back
            self.assert_refused_by_rule(r)
            return
        assert r.status_code == 200, r.text
        out, offer = r.json(), self.m["offers"][rid]
        assert out["offer"]["status"] == "accepted"
        proj = out["project"]
        existing = self.m["projects"].get(offer.get("project_id"))
        if existing:  # the offer belongs to a project: it is widened, not replaced
            assert proj["id"] == offer["project_id"] and proj["name"] == existing["name"]
            assert proj["kind"] == existing["kind"] == "customer"
        else:
            title = (offer.get("title") or "").strip()
            number = offer.get("number")
            assert proj["name"] == ((title or "Offer " + number) if number else (title or "Offer draft"))
            assert (
                proj["status"] == "active"
                and proj["kind"] == "customer"
                and proj["offer_id"] == rid
                and proj.get("customer_id") == offer.get("customer_id")
            )
        offer["status"] = "accepted"
        offer["project_id"] = proj["id"]  # R1.1: the offer is linked to the project it created or widened
        self.bodies[rid] = {**self.bodies[rid], "status": "accepted", "project_id": proj["id"]}
        self.m["projects"][proj["id"]] = DEFAULTS["projects"] | {
            k: v for k, v in proj.items() if v is not None and k not in ("created", "updated")
        }
        plan = offer.get("plan")
        if plan and plan.get("start") and plan.get("end"):
            c = out["contract"]
            assert c is not None and c["start"] == plan["start"] and c["end"] == plan["end"]
            assert c["offer_id"] == rid and c["project_id"] == proj["id"] and c["status"] == "confirmed"
            assert c.get("user_ids", []) == []  # contracts are not assigned to people
            assert {k for k in ("hours_per_week", "total_hours") if c.get(k) is not None} == set(hours)
            for k, val in hours.items():
                assert approx(c[k], val), (k, c, hours)
            assert (c.get("rate") is None and plan.get("rate") is None) or dec(c["rate"], "rate") == plan["rate"], (
                c,
                plan,
            )
            self.m["contracts"][c["id"]] = DEFAULTS["contracts"] | {
                k: (dec(v, k) if k == "rate" else v)
                for k, v in c.items()
                if v is not None and k not in ("created", "updated")
            }
            self.dirty.add("contracts")
        else:
            assert out["contract"] is None
        self.dirty |= {"offers", "projects"}

    @precondition(lambda self: self.m["offers"])
    @rule(
        data=st.data(),
        number=st.sampled_from(["PO-4711", "  B 2026/7  ", "4500012345", "x" * 200, "x" * 201, "", "   "]),
        po_date=st.sampled_from([TODAY.isoformat(), "2026-03-01", "2026-02-30", "31.03.2026", ""]),
        attachment=st.sampled_from([None, None, "real", "unknown"]),
    )
    def record_order(self, data, number, po_date, attachment):
        self.tick()
        s = data.draw(self.actor())
        self.op_record_order(
            s, data.draw(st.sampled_from(list(self.m["offers"]) + [DEAD_ID])), number, po_date, attachment
        )

    def op_record_order(self, s, rid, number, po_date, attachment):
        """POST /offers/{id}/order: the customer's PO on a sent or accepted offer; a sent offer becomes accepted."""
        body = {"po_number": number, "po_date": po_date}
        if attachment == "real" and not self.attachments:
            up = self.call(
                "POST", "/attachments", self._boss(), files={"file": ("po.pdf", PDF_BYTES, "application/pdf")}
            )
            assert up.status_code == 200, up.text
            self.attachments.append(up.json()["name"])
        if attachment == "real":
            body["po_attachment"] = self.attachments[0]
        elif attachment == "unknown":
            body["po_attachment"] = "abcdef12.pdf"
        r = self.call("POST", f"/offers/{rid}/order", s, json=body)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        if len(number) > 200 or po_date in ("2026-02-30", "31.03.2026", ""):
            assert r.status_code == 422, r.text  # the strict body is checked before the lookup
            return
        offer = self.m["offers"].get(rid)
        if offer is None:
            assert r.status_code == 404, r.text
            return
        if not offer.get("number") or offer["status"] not in ("sent", "accepted"):
            assert r.status_code == 409 and r.json() == {"detail": "Finalize and send the offer first."}, r.text
            return
        if not number.strip():
            assert r.status_code == 422 and r.json() == {"detail": "The PO number is required"}, r.text
            return
        live = self.live_oc(rid)
        if live:  # R1.4: any live confirmation, a draft included, quotes the PO
            want = (
                f"The order confirmation {live[0].get('number') or 'draft'} quotes this PO; cancel or delete it first."
            )
            assert r.status_code == 409 and r.json() == {"detail": want}, r.text
            return
        if attachment == "unknown":
            assert r.status_code == 422, r.text
            return
        assert r.status_code == 200, r.text
        offer["po_number"], offer["po_date"] = number, po_date  # stored as typed
        if attachment == "real":
            offer["po_attachment"] = body["po_attachment"]
        else:
            offer.pop("po_attachment", None)  # recording again overwrites the whole PO
        offer["status"] = "accepted"  # the deal is won: a sent offer becomes accepted
        self.check_record("offers", offer, r.json())
        self.bodies[rid] = {**self.bodies[rid], "status": "accepted"}
        self.dirty.add("offers")

    @precondition(lambda self: self.m["offers"])
    @rule(data=st.data())
    def offer_to_order_confirmation(self, data):
        self.tick()
        s = data.draw(self.actor())
        self.op_offer_to_oc(s, data.draw(st.sampled_from(list(self.m["offers"]) + [DEAD_ID])))

    def op_offer_to_oc(self, s, rid):
        """POST /offers/{id}/to-order-confirmation: a draft copy of an offer that has a PO and no live confirmation."""
        days = {date.today().isoformat()}  # the server stamps the date: accept the day before/after the call
        r = self.call("POST", f"/offers/{rid}/to-order-confirmation", s)
        days.add(date.today().isoformat())
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        o = self.m["offers"].get(rid)
        if o is None:
            assert r.status_code == 404, r.text
            return
        if not o.get("po_number"):
            assert r.status_code == 409 and r.json() == {"detail": "Record the customer's order (PO) first."}, r.text
            return
        if live := self.live_oc(rid):
            want = f"The order confirmation {live[0].get('number') or 'draft'} already exists."
            assert r.status_code == 409 and r.json() == {"detail": want}, r.text
            return
        keys = ("customer_id", "project_id", "lines", "template_id", "vat_rate", "language", "title", "reference",
                "po_number", "po_date", "po_attachment")  # fmt: skip
        body = {k: o[k] for k in keys if o.get(k) is not None}
        body.update(date=TODAY.isoformat(), offer_id=rid)
        plan = o.get("plan") or {}
        if plan.get("start"):
            body["service_from"] = plan["start"]
        if plan.get("end"):
            body["service_to"] = plan["end"]
        if self.mismatch("order_confirmations", body):  # a legacy offer whose project moved to another customer
            self.assert_refused_by_rule(r)
            return
        if (self.m["projects"].get(body.get("project_id")) or {}).get("kind") == "internal":
            self.assert_refused_unbillable(r)
            return
        assert r.status_code == 200, r.text
        exp = self.doc_expected("order_confirmations", {k: v for k, v in body.items() if k != "date"}, None) | {
            "id": r.json()["id"]
        }
        settle_default_date(exp, r.json(), days)
        assert r.json()["status"] == "draft" and "number" not in r.json()
        self.check_record("order_confirmations", exp, r.json())
        self.m["order_confirmations"][exp["id"]] = exp
        self.bodies[exp["id"]] = body
        self.dirty.add("order_confirmations")

    @precondition(lambda self: any(o.get("customer_id") and o["lines"] for o in self.m["offers"].values()))
    @rule(
        data=st.data(),
        number=st.sampled_from(["PO-4711", "4500012345"]),
        attachment=st.sampled_from([None, "real"]),
        finalize_oc=st.sampled_from([True, True, False]),
        walk=st.lists(st.sampled_from(["sent", "cancelled", "final", "draft", "paid", None]), max_size=4),
        paid=DATES,
    )
    def order_journey(self, data, number, attachment, finalize_oc, walk, paid):
        """The whole path as the boss: finalize the offer, record the PO, create and finalize the confirmation. The
        random rules rarely get this far on their own; every step is still checked against the model."""
        self.tick()
        boss = self._boss()
        usable = [k for k, o in self.m["offers"].items() if o.get("customer_id") and o["lines"]]
        rid = data.draw(st.sampled_from(usable))
        if not self.m["offers"][rid].get("number"):
            self.op_finalize(boss, "offers", rid)
        self.op_record_order(boss, rid, number, TODAY.isoformat(), attachment)
        before = set(self.m["order_confirmations"])
        self.op_offer_to_oc(boss, rid)
        new = set(self.m["order_confirmations"]) - before
        if new and finalize_oc:
            oc = next(iter(new))
            self.op_finalize(boss, "order_confirmations", oc)
            self.op_record_order(boss, rid, "PO-2", TODAY.isoformat(), None)  # quoted by the numbered one: 409
            self.op_offer_to_oc(boss, rid)  # one live confirmation per offer: 409
            for status in walk:  # the transitions of section 1.3, allowed and refused ones
                self.op_update_doc(boss, "order_confirmations", oc, status, paid)
            if data.draw(st.booleans()):  # a numbered confirmation is never deleted
                self.tick()
                r = self.call("DELETE", f"/order_confirmations/{oc}", boss)
                assert r.status_code == 409, r.text

    @precondition(lambda self: self.m["offers"])
    @rule(data=st.data())
    def offer_to_invoice(self, data):
        self.tick()
        s = data.draw(self.actor())
        rid = data.draw(st.sampled_from(list(self.m["offers"])))
        days = {date.today().isoformat()}  # the server stamps the invoice date: accept the day before/after the call
        r = self.call("POST", f"/offers/{rid}/to-invoice", s)
        days.add(date.today().isoformat())
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        o = self.m["offers"][rid]
        body = {
            k: o[k]
            for k in ("customer_id", "project_id", "lines", "template_id", "vat_rate", "language", "title", "reference",
                      "po_number", "po_date")
            if k in o
        }  # fmt: skip
        body.update(date=TODAY.isoformat(), offer_id=rid)  # sent, but the server ignores it and stamps its own date
        if self.unknown_project(body):  # the offer's project vanished
            self.assert_unknown_project(r)
            return
        if self.mismatch("invoices", body):  # a legacy offer whose project moved to another customer
            self.assert_refused_by_rule(r)
            return
        if (self.m["projects"].get(body.get("project_id")) or {}).get("kind") == "internal":
            self.assert_refused_unbillable(r)  # a legacy offer whose project is internal
            return
        assert r.status_code == 200, r.text
        exp = self.doc_expected("invoices", {k: v for k, v in body.items() if k != "date"}, None) | {
            "id": r.json()["id"]
        }
        settle_default_date(exp, r.json(), days)
        self.check_record("invoices", exp, r.json())
        self.m["invoices"][exp["id"]] = exp
        self.bodies[exp["id"]] = body
        self.dirty.add("invoices")

    @rule(data=st.data(), key=st.sampled_from(["kleinunternehmer", "accounting"]), flag=st.booleans())
    def change_settings(self, data, key, flag):
        self.tick()
        s = data.draw(self.actor())
        val = flag if key == "kleinunternehmer" else ("accrual" if flag else "eur")
        r = self.call("PUT", "/settings", s, json={key: val})
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        assert r.status_code == 200 and r.json()[key] == val
        assert r.json()["company_name"] == ""  # untouched fields are merged, not reset
        self.settings[key] = val
        self.dirty |= {"invoices", "expenses", "settings"}

    @rule(data=st.data(), profile=PROFILE, legacy=st.sampled_from(sorted(LEGACY_TAX_KEYS)))
    def personal_tax_profile(self, data, profile, legacy):
        """The profile is stored by its own route (boss session only) and REPLACED by every successful PUT (fields the
        body omits go back to their defaults). PUT /settings refuses the profile (400) and the legacy keys (422)
        without changing the settings, and GET /settings never shows any of them."""
        self.tick()
        s = data.draw(self.actor())
        r = self.call("PUT", "/settings/personal-tax", s, json=profile)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
        else:
            assert r.status_code == 200, r.text
            assert r.json()["stored"] is True and r.json()["warnings"] is not None
            assert_profile(r.json(), profile)
            self.personal_tax = profile
        boss = self._boss()
        for body, code in (({"personal_tax": {"assessment": "joint"}}, 400), ({legacy: 1}, 422)):
            s = data.draw(self.actor())
            before = self.call("GET", "/settings", boss).json()
            r = self.call("PUT", "/settings", s, json=body)
            assert r.status_code == (self.gate(s, boss_only=True) or code), r.text
            assert self.call("GET", "/settings", boss).json() == before, "a refused PUT /settings changed the settings"
        shown = self.call("GET", "/settings", boss).json()
        assert not {"personal_tax", *LEGACY_TAX_KEYS} & set(shown), "GET /settings shows tax profile data"
        got = self.call("GET", "/settings/personal-tax", boss).json()
        assert got["stored"] is (self.personal_tax is not None)
        if self.personal_tax is not None:
            assert_profile(got, self.personal_tax)

    # ------------------------------------------------------------------ rules: users
    @rule(
        data=st.data(),
        username=USERNAMES,
        password=PASSWORDS,
        role=st.sampled_from(["employee", "employee", "boss", "root"]),
        hours=st.sampled_from([20.0, 32.5, 40.0]),
        workdays=st.sampled_from([[0, 1, 2, 3, 4], [0, 1, 2], [1, 3, 5]]),
        rate=maybe_none(RATE),
    )
    def create_user(self, data, username, password, role, hours, workdays, rate):
        self.tick()
        s = data.draw(self.actor())
        self.op_create_user(s, username, password, role, hours, workdays, rate)

    def op_create_user(self, s, username, password, role, hours, workdays, rate):
        body = {"username": username, "name": "N " + username.strip()[:8], "role": role, "password": password,
                "weekly_hours": hours, "workdays": workdays, "default_rate": rate}  # fmt: skip
        r = self.call("POST", "/users", s, json=body)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        norm = oracle.normalize_username(username)
        taken = any(u["username"] == norm for u in self.m["users"].values())
        if role not in ("boss", "employee"):
            assert r.status_code == 422, (body, r.text)  # rejected by the request model before any service rule
            return
        if not norm or taken or len(password) < 8:
            assert r.status_code == 400, (body, r.text)
            return
        assert r.status_code == 200, r.text
        u = r.json()
        assert u["username"] == norm and u["role"] == role and u["has_password"] and u["active"] is True
        self.m["users"][u["id"]] = dict(
            id=u["id"], username=norm, name=body["name"], role=role, active=True, weekly_hours=hours,
            workdays=workdays, password=password, pw_changed=self.now,
            **({"default_rate": rate} if rate is not None else {}),
        )  # fmt: skip
        self.dirty.add("users")

    @precondition(lambda self: len(self.m["users"]) > 1)
    @rule(
        data=st.data(),
        username=USERNAMES,
        password=maybe_none(PASSWORDS),
        role=st.sampled_from(["employee", "boss"]),
        active=st.booleans(),
        hours=st.sampled_from([20.0, 40.0]),
    )
    def update_user(self, data, username, password, role, active, hours):
        self.tick()
        s = data.draw(self.actor())
        rid = data.draw(st.sampled_from(list(self.m["users"]) + [DEAD_ID]))
        old = self.m["users"].get(rid)
        keep = data.draw(st.booleans()) and old is not None
        if keep:
            username = old["username"]
        body = {
            "username": username,
            "name": "Renamed",
            "role": role,
            "active": active,
            "weekly_hours": hours,
            "password": password,
        }
        r = self.call("PUT", f"/users/{rid}", s, json=body)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        if old is None:
            assert r.status_code == 404
            return
        norm = oracle.normalize_username(username)
        others = [u for u in self.m["users"].values() if u["id"] != rid]
        bad = (not norm) or any(u["username"] == norm for u in others) or (password and len(password) < 8)
        if old["role"] == "boss" and (role != "boss" or not active):
            bad = bad or not any(u["role"] == "boss" and u["active"] for u in others)
        if bad:
            assert r.status_code == 400, (body, r.text)
            return
        assert r.status_code == 200, r.text
        if old["active"] and not active:
            self.revoke_tokens_of(rid)  # deactivating revokes; reactivating must not revive them
        old.update(
            username=norm, name="Renamed", role=role, active=active, weekly_hours=hours, workdays=[0, 1, 2, 3, 4]
        )
        if password:
            old["password"], old["pw_changed"] = password, max(self.now, old["pw_changed"] + 1)
        got = r.json()
        assert got["username"] == norm and got["role"] == role and got["active"] == active and got["has_password"]
        self.dirty |= {"users"}

    @precondition(lambda self: len(self.m["users"]) > 1)
    @rule(data=st.data())
    def delete_user(self, data):
        self.tick()
        s = data.draw(self.actor())
        rid = data.draw(st.sampled_from(list(self.m["users"]) + [DEAD_ID]))
        r = self.call("DELETE", f"/users/{rid}", s)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        old = self.m["users"].get(rid)
        if old is None:
            assert r.status_code == 204
        elif rid == s.user_id:
            assert r.status_code == 400
        elif any(a.get("user_id") == rid for a in self.allocs.values()):
            assert r.status_code == 409  # a person with allocations is deactivated, not deleted
        else:
            assert r.status_code == 204, r.text
            del self.m["users"][rid]
            self.timers.pop(rid, None)
            self.dirty.add("users")

    # ------------------------------------------------------------------ rules: allocations (assignments)
    @staticmethod
    def alloc_hours(kind: str, amount: float) -> dict:
        return {"hours_per_week": amount} if kind == "weekly" else {"total_hours": amount}

    def alloc_expect(self, r, body):
        """The outcome the model predicts for a valid-shaped create or update of an assignment: returns the stored
        row when the call must succeed, else asserts the error and returns None."""
        uid, sid, pid = body.get("user_id"), body.get("supplier_id"), body["project_id"]
        project = self.m["projects"].get(pid)
        span = (date.fromisoformat(body["end"]) - date.fromisoformat(body["start"])).days
        if sid:
            owner = self.sup.get(sid)
            if owner is None:
                assert r.status_code == 404 and r.json()["detail"] == "Supplier not found", r.text
                return None
        else:
            owner = self.m["users"].get(uid)
            if owner is None:
                assert r.status_code == 404 and r.json()["detail"] == "User not found", r.text
                return None
        if project is None:
            assert r.status_code == 404 and r.json()["detail"] == "Project not found", r.text
        elif span < 0:
            assert r.status_code == 409 and r.json()["detail"] == "The end date is before the start date", r.text
        elif project["status"] in ("done", "archived"):
            assert r.status_code == 409 and r.json()["detail"] == "The project is closed", r.text
        elif not owner["active"]:
            assert r.status_code == 409, r.text
            assert r.json()["detail"] == ("The supplier is not active" if sid else "The user is not active")
        elif sid and owner["kind"] != "person-capacity":
            assert r.status_code == 409 and r.json()["detail"] == "The supplier does not provide person capacity"
        else:
            assert r.status_code in (200, 201), r.text
            return {k: v for k, v in body.items() if v is not None}
        return None

    @precondition(lambda self: len(self.allocs) < 12)
    @rule(
        data=st.data(),
        owner_kind=st.sampled_from(["employee", "employee", "subcontractor"]),
        hours_kind=st.sampled_from(["weekly", "weekly", "total"]),
        amount=st.sampled_from([0.25, 10.0, 30.0, 80.0]),
        span=st.integers(-3, 40),
        project_ok=st.booleans(),
    )
    def allocation_create(self, data, owner_kind, hours_kind, amount, span, project_ok):
        """Create an assignment of a person or a subcontractor; only the boss writes (both kinds)."""
        self.tick()
        s = data.draw(self.actor())
        pid = data.draw(st.sampled_from(list(self.m["projects"]))) if project_ok and self.m["projects"] else DEAD_ID
        start = TODAY + timedelta(days=data.draw(st.integers(0, 20)))
        body = dict(project_id=pid, start=start.isoformat(), end=(start + timedelta(days=span)).isoformat(),
                    **self.alloc_hours(hours_kind, amount))  # fmt: skip
        if owner_kind == "employee":
            body["user_id"] = data.draw(st.sampled_from(list(self.m["users"]) + [DEAD_ID]))
        else:
            body["supplier_id"] = data.draw(st.sampled_from(list(self.sup) + [DEAD_ID]))
            body["rate"] = data.draw(st.sampled_from([M("60"), M("90.5", True), M("90.50"), M("60", True)]))
        r = self.call("POST", "/allocations", s, json=body)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        stored = self.alloc_expect(r, body)
        if stored is None:
            return
        assert r.status_code == 201, r.text
        got = r.json()
        assert got["status"] == "active" and got["planned_hours"] >= 0 and isinstance(got["planning_warnings"], list)
        assert got["kind"] == ("external" if owner_kind == "subcontractor" else "employee")
        subset_eq(stored, got)
        if owner_kind == "subcontractor" and hours_kind == "total":  # M1: q2(total_hours x rate)
            expected = (Decimal(str(amount)) * body["rate"]).quantize(Decimal("0.01"), ROUND_HALF_UP)
            assert dec(got["planned_net"], "planned_net") == expected
        self.allocs[got["id"]] = stored

    @rule(
        data=st.data(),
        why=st.sampled_from(
            ["both_owners", "no_owner", "both_hours", "no_hours", "rate_on_employee", "no_rate", "unassigned_project"]
        ),
    )
    def allocation_invalid_shape(self, data, why):
        """The strict body: every wrong combination is a 422 and creates nothing."""
        self.tick()
        s = data.draw(self.actor())
        user = data.draw(st.sampled_from(list(self.m["users"])))
        pid = data.draw(st.sampled_from(list(self.m["projects"]))) if self.m["projects"] else DEAD_ID
        sid = data.draw(st.sampled_from(list(self.sup) + [DEAD_ID]))
        body = dict(project_id=pid, start=TODAY.isoformat(), end=(TODAY + timedelta(days=10)).isoformat(),
                    user_id=user, hours_per_week=10.0)  # fmt: skip
        match why:
            case "both_owners":
                body.update(supplier_id=sid, rate=M("60"))
            case "no_owner":
                del body["user_id"]
            case "both_hours":
                body["total_hours"] = 10.0
            case "no_hours":
                del body["hours_per_week"]
            case "rate_on_employee":
                body["rate"] = M("60", True)
            case "no_rate":
                del body["user_id"]
                body["supplier_id"] = sid
            case "unassigned_project":
                body["project_id"] = "unassigned"
        r = self.call("POST", "/allocations", s, json=body)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        assert r.status_code == 422, (why, r.status_code, r.text)

    @precondition(lambda self: self.allocs)
    @rule(
        data=st.data(),
        hours_kind=st.sampled_from(["weekly", "total"]),
        amount=st.sampled_from([0.25, 10.0, 30.0]),
        span=st.integers(-2, 40),
        switch=st.booleans(),
    )
    def allocation_update(self, data, hours_kind, amount, span, switch):
        """PUT replaces the row; an employee row cannot turn into a subcontractor row and vice versa (409)."""
        self.tick()
        s = data.draw(self.actor())
        rid = data.draw(st.sampled_from(sorted(self.allocs)))
        external = bool(self.allocs[rid].get("supplier_id"))
        start = TODAY + timedelta(days=data.draw(st.integers(0, 20)))
        body = dict(project_id=self.allocs[rid]["project_id"], start=start.isoformat(),
                    end=(start + timedelta(days=span)).isoformat(), **self.alloc_hours(hours_kind, amount))  # fmt: skip
        to_external = external != switch
        if to_external:
            body.update(supplier_id=data.draw(st.sampled_from(list(self.sup) or [DEAD_ID])), rate=M("60"))
        else:
            body["user_id"] = data.draw(st.sampled_from(list(self.m["users"])))
        r = self.call("PUT", f"/allocations/{rid}", s, json=body)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        if to_external != external:
            assert r.status_code == 409
            assert r.json()["detail"] == "An allocation cannot change between employee and subcontractor"
            return
        stored = self.alloc_expect(r, body)
        if stored is not None:
            subset_eq(stored, r.json())
            self.allocs[rid] = stored

    @precondition(lambda self: self.allocs or self.ext_allocs)
    @rule(data=st.data())
    def allocation_delete(self, data):
        """Delete works for both kinds; a row that came from an accepted incoming offer is cancelled, never deleted."""
        self.tick()
        s = data.draw(self.actor())
        rid = data.draw(st.sampled_from(sorted(self.allocs) + sorted(self.ext_allocs) + [DEAD_ID]))
        r = self.call("DELETE", f"/allocations/{rid}", s)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g
            return
        if rid in self.allocs:
            assert r.status_code == 204, r.text
            del self.allocs[rid]
        elif rid in self.ext_allocs:
            assert r.status_code == 409, r.text
            assert r.json()["detail"] == "An allocation from an incoming offer cannot be deleted; cancel it instead"
        else:
            assert r.status_code == 404

    @rule(data=st.data())
    def allocation_bootstrap_is_gone(self, data):
        """The old bootstrap endpoint was removed: the suggestions of GET /plan replace it."""
        self.tick()
        s = data.draw(self.actor())
        r = self.call("POST", "/allocations/bootstrap", s, json={})
        assert r.status_code in (401, 403, 404, 405, 422), r.status_code

    # ------------------------------------------------------------------ rules: suppliers and incoming offers
    @rule(data=st.data(), kind=st.sampled_from(["company", "person-capacity"]), active=st.booleans())
    def supplier_create(self, data, kind, active):
        self.tick()
        s = data.draw(self.actor())
        name = data.draw(
            st.sampled_from(["Demo Print Shop GmbH", "Example Freelance Studio (Demo)", "Example Hosting"])
        )
        body = {"name": name, "kind": kind, "active": active, "country": "DE"}
        if kind == "person-capacity":
            body.update(weekly_hours=40.0, workdays=[0, 1, 2, 3], rate=M("80", True))
        r = self.call("POST", "/suppliers", s, json=body)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g, r.text
            return
        assert r.status_code == 201, r.text
        got = r.json()
        assert (got["kind"], got["active"], got["vat_mode"]) == (kind, active, "domestic")
        self.sup[got["id"]] = dict(name=name, kind=kind, active=active)

    @precondition(lambda self: self.sup)
    @rule(data=st.data(), active=st.booleans())
    def supplier_update(self, data, active):
        self.tick()
        s = data.draw(self.actor())
        sid = data.draw(st.sampled_from(list(self.sup) + [DEAD_ID]))
        old = self.sup.get(sid)
        body = {"name": old["name"] if old else "Renamed", "kind": old["kind"] if old else "company", "active": active}
        if old and old["kind"] == "person-capacity":
            body.update(weekly_hours=40.0, workdays=[0, 1, 2, 3], rate=M("80", True))
        r = self.call("PUT", f"/suppliers/{sid}", s, json=body)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g, r.text
            return
        if old is None:
            assert r.status_code == 404 and r.json() == {"detail": "Not found"}
            return
        assert r.status_code == 200, r.text
        self.sup[sid] = dict(old, active=active)

    @precondition(lambda self: self.sup)
    @rule(data=st.data())
    def supplier_delete(self, data):
        """409 while an incoming offer or an external allocation refers to the supplier (archive it instead)."""
        self.tick()
        s = data.draw(self.actor())
        sid = data.draw(st.sampled_from(list(self.sup) + [DEAD_ID]))
        r = self.call("DELETE", f"/suppliers/{sid}", s)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g, r.text
            return
        if sid not in self.sup:
            assert r.status_code == 404
        elif (
            any(o["supplier_id"] == sid for o in self.inc.values())
            or sid in self._ext_suppliers()
            or any(a.get("supplier_id") == sid for a in self.allocs.values())
        ):
            assert r.status_code == 409
            assert r.json() == {
                "detail": "Supplier is used by incoming offers, allocations or expenses; archive it instead"
            }
        else:
            assert r.status_code == 204, r.text
            del self.sup[sid]

    def _ext_suppliers(self) -> set[str]:
        return {self.inc[oid]["supplier_id"] for oid in self.ext_allocs.values()}

    @precondition(lambda self: len(self.inc) < 10)
    @rule(
        data=st.data(),
        hours=st.sampled_from([0.0, 4.0, 16.0]),
        with_plan=st.booleans(),
        expired=st.booleans(),
        start_off=st.integers(-2, 10),
    )
    def offer_create(self, data, hours, with_plan, expired, start_off):
        self.tick()
        s = data.draw(self.actor())
        sid = data.draw(st.sampled_from(list(self.sup) + [DEAD_ID]))
        pid = data.draw(st.sampled_from(list(self.m["projects"]))) if self.m["projects"] else None
        valid = TODAY - timedelta(days=3) if expired else TODAY + timedelta(days=30)
        line = {"quantity": hours, "unit": "h", "unit_price": M("80", True)} if hours else {"quantity": 1, "unit": "flat",
                                                                                 "unit_price": M("500")}  # fmt: skip
        body = {"supplier_id": sid, "received_on": "2026-02-20", "valid_until": valid.isoformat(), "lines": [line]}
        if pid:
            body["project_id"] = pid
        plan = None
        if with_plan:
            start = TODAY + timedelta(days=start_off)
            plan = dict(start=start.isoformat(), end=(start + timedelta(days=13)).isoformat(), hours_per_week=5.0)
            body["plan"] = plan
        r = self.call("POST", "/incoming-offers", s, json=body)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g, r.text
            return
        sup = self.sup.get(sid)
        if sup is None:
            assert r.status_code == 422 and r.json() == {"detail": "Unknown supplier"}
        elif not sup["active"]:
            assert r.status_code == 409 and r.json() == {"detail": "The supplier is not active"}
        else:
            assert r.status_code == 201, r.text
            got = r.json()
            assert got["status"] == "received" and "allocation_id" not in got
            assert got["effective_status"] == ("expired" if expired else "received")
            assert got["hours"] == hours
            assert dec(got["net_total"], "net_total") == (Decimal(str(hours)) * 80 if hours else Decimal(500))
            self.inc[got["id"]] = dict(supplier_id=sid, project_id=pid, status="received", allocation_id=None,
                                       valid=valid, plan=plan, kind=sup["kind"], hours=hours)  # fmt: skip

    @precondition(lambda self: self.inc)
    @rule(
        data=st.data(),
        action=st.sampled_from(["review", "reject", "reopen", "accept", "unaccept", "delete"]),
        confirm_expired=st.booleans(),
    )
    def offer_action(self, data, action, confirm_expired):
        """Every status action against the table of the contract; accept checks in the contract's order."""
        self.tick()
        s = data.draw(self.actor())
        oid = data.draw(st.sampled_from(list(self.inc) + [DEAD_ID]))
        old = self.inc.get(oid)
        if action == "delete":
            r = self.call("DELETE", f"/incoming-offers/{oid}", s)
        else:
            body = None
            if action == "accept":
                body = {"confirm_expired": confirm_expired, "confirm_warnings": ["allocation.exceeds_weekly_hours"]}
            elif action == "reject":
                body = {"reason": "not this time"}
            r = self.call("POST", f"/incoming-offers/{oid}/{action}", s, json=body)
        if (g := self.gate(s, boss_only=True)) is not None:
            assert r.status_code == g, r.text
            return
        if old is None:
            assert r.status_code == 404 and r.json() == {"detail": "Not found"}
            return
        status = old["status"]
        if action == "delete":
            if status == "accepted":
                assert r.status_code == 409
                assert r.json() == {"detail": "An accepted offer cannot be deleted; unaccept it first"}
            else:
                assert r.status_code == 204, r.text
                del self.inc[oid]
            return
        allowed = {"review": ("received",), "reject": ("received", "under_review"), "reopen": ("rejected",),
                   "accept": ("received", "under_review"), "unaccept": ("accepted",)}  # fmt: skip
        if status not in allowed[action]:
            assert r.status_code == 409, r.text
            assert r.json() == {"detail": f"This action is not possible in status {status}"}
            return
        if action == "accept":
            expired = old["valid"] < TODAY
            sup = self.sup[old["supplier_id"]]
            if expired and not confirm_expired:
                assert r.status_code == 409
                assert r.json() == {
                    "detail": f"The offer expired on {old['valid'].isoformat()}; confirm to accept it anyway"
                }
                return
            if not sup["active"]:
                assert r.status_code == 409 and r.json() == {"detail": "The supplier is not active"}
                return
            if sup["kind"] == "person-capacity":
                pid = old["project_id"]
                project = self.m["projects"].get(pid) if pid else None
                if old["plan"] is None:
                    assert r.status_code == 422 and r.json() == {"detail": "A capacity offer needs a plan"}
                    return
                if pid is None:
                    assert r.status_code == 422 and r.json() == {"detail": "A capacity offer needs a project"}
                    return
                if project is None:  # the project was deleted after the offer named it
                    assert r.status_code == 422 and r.json() == {
                        "detail": "The offer's project no longer exists; set another project on the offer first."
                    }
                    return
                if old["hours"] == 0:
                    assert r.status_code == 422 and r.json() == {"detail": "A capacity offer needs an hour line"}
                    return
                if project["status"] in ("done", "archived"):
                    assert r.status_code == 409 and r.json() == {"detail": "The project is closed"}
                    return
                assert r.status_code == 200, r.text
                aid = r.json()["allocation"]["id"]
                assert r.json()["allocation"]["kind"] == "external" and r.json()["commitment"] is None
                self.ext_allocs[aid] = oid
                self.inc[oid] = dict(old, status="accepted", allocation_id=aid)
            else:
                pid = old["project_id"]
                project = self.m["projects"].get(pid) if pid else None
                if pid and project is None:  # a named project must still exist (a flat offer may name none)
                    assert r.status_code == 422 and r.json() == {
                        "detail": "The offer's project no longer exists; set another project on the offer first."
                    }
                    return
                if project is not None and project["status"] in ("done", "archived"):
                    assert r.status_code == 409 and r.json() == {"detail": "The project is closed"}
                    return
                assert r.status_code == 200, r.text
                assert r.json()["commitment"]["kind"] == "flat" and r.json()["allocation"] is None
                self.inc[oid] = dict(old, status="accepted")
        elif action == "unaccept":
            if old["kind"] == "person-capacity":
                started = old["plan"]["start"] <= TODAY.isoformat()
                if started:
                    assert r.status_code == 409
                    assert r.json() == {
                        "detail": "The allocation has started or has linked expenses; cancel it instead"
                    }
                    return
                self.ext_allocs.pop(old["allocation_id"], None)
            assert r.status_code == 200, r.text
            self.inc[oid] = dict(old, status="under_review", allocation_id=None)
        else:
            new = {"review": "under_review", "reject": "rejected", "reopen": "under_review"}[action]
            assert r.status_code == 200, r.text
            self.inc[oid] = dict(old, status=new)

    def suppliers_match_model(self):
        boss = self._boss()
        rows = self.call("GET", "/suppliers", boss).json()
        assert {r["id"]: (r["name"], r["kind"], r["active"]) for r in rows} == {
            k: (v["name"], v["kind"], v["active"]) for k, v in self.sup.items()
        }
        offers = self.call("GET", "/incoming-offers", boss).json()
        assert {o["id"]: (o["status"], o.get("allocation_id")) for o in offers} == {
            k: (v["status"], v["allocation_id"]) for k, v in self.inc.items()
        }

    def allocations_match_model(self):
        boss = self._boss()
        rows = {r["id"]: r for r in self.call("GET", "/allocations", boss).json()}
        assert set(rows) == set(self.allocs) | set(self.ext_allocs)
        for rid, exp in self.allocs.items():
            subset_eq(exp, rows[rid])
            assert rows[rid]["kind"] == ("external" if exp.get("supplier_id") else "employee")
        # an offer-linked row exists exactly while its offer is accepted (and not unaccepted)
        for rid, oid in self.ext_allocs.items():
            assert rows[rid]["kind"] == "external" and rows[rid]["incoming_offer_id"] == oid
        # the plan: the week rows add up (S3) and name exactly the active people
        out = self.call("GET", "/plan", boss, params={"weeks": 6}).json()
        assert len(out["weeks"]) == 6
        for w in out["weeks"]:
            assert min(w["capacity"], w["unassigned"], w["over_assigned"], w["subcontractor_hours"]) >= 0
            total = w["assigned_customer"] + w["assigned_internal"] + w["unassigned"] - w["over_assigned"]
            assert abs(w["capacity"] - total) <= 0.04, w
        active = {k for k, u in self.m["users"].items() if u["active"]}
        assert {p["user_id"] for p in out["people"]} == active
        for p in out["projects"]:
            if p["kind"] == "customer":
                assert p["shortfall_contracts"] >= 0 and p["shortfall_worst_case"] + 0.011 >= p["shortfall_contracts"]
        if active:
            uid = sorted(active)[0]
            one = self.call("GET", "/plan", boss, params={"weeks": 2, "user_id": uid}).json()
            assert [p["user_id"] for p in one["people"]] == [uid] and len(one["weeks"]) == 2
        assert self.call("GET", "/plan", boss, params={"project_id": DEAD_ID}).status_code == 404
        assert self.call("GET", "/plan", boss, params={"weeks": 0}).status_code == 422
        assert self.call("GET", "/plan", boss, params={"weeks": 53}).status_code == 422

    # ------------------------------------------------------------------ rules: API tokens
    def revoke_tokens_of(self, user_id):
        for t in self.tokens:
            if t["user_id"] == user_id:
                t["revoked"] = True

    def tok_dead(self, t) -> bool:
        owner = self.m["users"].get(t["user_id"])
        return bool(t["revoked"] or t["expires_at"] <= self.now or owner is None or not owner["active"])

    def throttled(self) -> bool:
        self.tok_fails = [x for x in self.tok_fails if self.clock.now - x < 300]
        return len(self.tok_fails) >= 5

    def snapshot(self) -> dict:
        """What a token must not change when it is refused: the data as the boss sees it."""
        boss = self._boss()
        snap = {c: self.call("GET", f"/{c}", boss).json() for c in ("customers", "entries", "settings", "users")}
        rows = self.call("GET", "/tokens", boss, params={"all": "true"}).json()
        snap["tokens"] = {t["id"]: t["status"] for t in rows}
        return snap

    @rule(data=st.data(), days=st.sampled_from([1, 1, 2, 30]), read_only=st.booleans())
    def create_token(self, data, days, read_only):
        self.tick()
        s = data.draw(self.actor())
        body = {"label": f"tok{len(self.tokens)}", "expires_in_days": days, "read_only": read_only}
        r = self.call("POST", "/tokens", s, json=body)
        if (g := self.gate(s)) is not None:
            assert r.status_code == g, r.text
            return
        mine = [t for t in self.tokens if t["user_id"] == s.user_id and not t["revoked"] and t["expires_at"] > self.now]
        if len(mine) >= 20:
            assert r.status_code == 409, r.text
            return
        assert r.status_code == 201, r.text
        got = r.json()
        item = got["item"]
        assert len(got["token"]) == 47 and got["token"].startswith("pat_") and "token" not in item
        assert item["read_only"] is read_only and item["user_id"] == s.user_id and item["status"] == "active"
        assert item["expires_at"] == self.now + days * 86400, (item, self.now)
        assert item["hint"] == got["token"][:8]
        self.tokens.append(dict(secret=got["token"], id=item["id"], user_id=s.user_id, read_only=read_only,
                                expires_at=item["expires_at"], revoked=False))  # fmt: skip

    @precondition(lambda self: self.tokens)
    @rule(data=st.data(), as_owner=st.booleans())
    def revoke_token(self, data, as_owner):
        self.tick()
        tok = data.draw(st.sampled_from(self.tokens))
        owner = self.m["users"].get(tok["user_id"])
        s = self.mint(owner["id"]) if as_owner and owner and owner["active"] else data.draw(self.actor())
        r = self.call("POST", f"/tokens/{tok['id']}/revoke", s)
        if (g := self.gate(s)) is not None:
            assert r.status_code == g, r.text
            return
        if owner is None or (s.user_id != tok["user_id"] and self.role_of(s) != "boss"):
            assert r.status_code == 404, r.text  # deleted owner, or a token the caller may not see
            return
        assert r.status_code == 200 and r.json()["status"] == "revoked", r.text
        tok["revoked"] = True

    @rule(secs=st.sampled_from([86399, 86400, 86401]))
    def day_passes(self, secs):
        """Tokens live in whole days; the boundary `expires_at == now` is already expired."""
        self.tick(secs)

    @precondition(lambda self: self.tokens)
    @rule(data=st.data(), call=st.sampled_from(sorted(TOKEN_CALLS)))
    def use_token(self, data, call):
        self.tick()
        tok = data.draw(st.sampled_from(self.tokens))
        method, path, safe, session_only = TOKEN_CALLS[call]
        kw = {}
        if call == "post_customer":
            kw["json"] = data.draw(self.body_st("customers"))
        elif call == "delete_customer":
            path = path.format(cid=data.draw(st.sampled_from([*self.m["customers"], DEAD_ID])))
        elif call == "put_settings":
            kw["json"] = {"kleinunternehmer": not self.settings["kleinunternehmer"]}
        elif call == "create_token":
            kw["json"] = {"label": "by a token", "read_only": False}
        path = path.format(tok=tok["id"])
        guest = Session(tok["secret"], None, 0)
        before = None if safe else self.snapshot()
        throttled = self.throttled()
        r = self.call(method, path, guest, **kw)
        owner = self.m["users"].get(tok["user_id"])
        changed = False
        if self.tok_dead(tok):  # an invalid token is refused (429 while the address is locked out); always counted
            if throttled:
                assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1, (r.status_code, r.text)
            else:
                assert r.status_code == 401 and r.json() == {"detail": "Not authenticated"}, (call, r.status_code)
            self.tok_fails.append(self.clock.now)
        elif session_only:
            assert r.status_code == 403 and r.json() == {"detail": SESSION_ONLY}, (call, r.status_code, r.text)
        elif not safe and tok["read_only"]:
            assert r.status_code == 403 and r.json() == {"detail": "Forbidden"}, (call, r.status_code, r.text)
        elif call == "me":
            me = r.json()
            assert r.status_code == 200 and me["id"] == owner["id"] and "_auth" not in me, r.text
            assert me["auth"]["kind"] == "token" and me["auth"]["token_id"] == tok["id"]
            assert me["auth"]["read_only"] is tok["read_only"] and "set-cookie" not in r.headers
        elif safe:
            same = self.call(method, path, self.mint(owner["id"]))  # exactly what the owner's session gets
            assert (r.status_code, r.json()) == (same.status_code, same.json()), (call, r.status_code)
        elif owner["role"] != "boss":
            assert r.status_code == 403, (call, r.status_code, r.text)
        elif call == "post_customer":
            assert r.status_code == 200, r.text
            exp = self.expected("customers", kw["json"], None, owner) | {"id": r.json()["id"]}
            self.check_record("customers", exp, r.json())
            self.m["customers"][exp["id"]] = exp
            self.dirty.add("customers")
            changed = True
        else:  # delete_customer by a read-write boss token
            assert r.status_code == 204, r.text
            cid = path.rsplit("/", 1)[1]
            if cid in self.m["customers"]:
                del self.m["customers"][cid]
                self.graveyard.append(cid)
                self.dirty.add("customers")
                changed = True
        if before is not None and not changed:
            assert self.snapshot() == before, f"{call} with a refused token changed data"

    @rule(data=st.data(), attempts=st.integers(5, 7), unlock=st.booleans())
    def token_brute_force(self, data, attempts, unlock):
        """Guessed tokens from one address lock out further guesses (429) until the window passes; a valid token is
        not affected by the lockout (an attacker must not be able to lock the owner out)."""
        self.tick()
        for _ in range(attempts):
            guess = "pat_" + data.draw(st.text(TOKEN_CHARS, min_size=43, max_size=43))
            throttled = self.throttled()
            r = self.call("GET", "/customers", Session(guess, None, 0))
            if throttled:
                assert r.status_code == 429 and "Retry-After" in r.headers
            else:
                assert r.status_code == 401, r.text
            self.tok_fails.append(self.clock.now)  # counted even while locked out
        live = [t for t in self.tokens if not self.tok_dead(t)]
        if live:
            r = self.call("GET", "/auth/me", Session(live[0]["secret"], None, 0))
            assert r.status_code == 200, (self.throttled(), r.status_code)
        if unlock:
            self.tick(301)

    # ------------------------------------------------------------------ invariants
    def probe(self, tok, path):
        """A token request from a fresh client address (never throttled, never feeds the modelled throttle)."""
        self.probe_n += 1
        ip = f"10.9.{self.probe_n // 250}.{self.probe_n % 250 + 1}"
        return self.call("GET", path, Session(tok["secret"], None, 0), headers={"X-Forwarded-For": ip})

    def tokens_match_model(self):
        """(1) a token never gets more than its owner's session, (2) revoked, expired and deactivated-owner tokens
        always answer 401, (3) the settings are never changed through a token (read-only and session-only rules are
        checked against before/after snapshots in `use_token`)."""
        live = [t for t in self.tokens if not self.tok_dead(t)]
        dead = [t for t in self.tokens if self.tok_dead(t)]
        if live:
            tok = live[self.steps % len(live)]
            ownersess = self.mint(tok["user_id"])
            for path in ("/customers", "/entries", "/settings", "/users"):
                got, want = self.probe(tok, path), self.call("GET", path, ownersess)
                if path == "/users":  # session-only: the owner may list users, the token never
                    assert got.status_code == 403 and got.json() == {"detail": SESSION_ONLY}, path
                else:
                    assert (got.status_code, got.json()) == (want.status_code, want.json()), path
            for write in ("/settings", "/tokens"):
                r = self.call("PUT" if write == "/settings" else "POST", write, Session(tok["secret"], None, 0),
                              headers={"X-Forwarded-For": "10.8.0.1"}, json={"kleinunternehmer": True} if write == "/settings" else {"label": "x"})  # fmt: skip
                assert r.status_code == 403, (write, r.status_code, tok["read_only"])
            settings = self.call("GET", "/settings", self._boss()).json()
            assert all(settings[k] == v for k, v in self.settings.items()), "a token changed the settings"
        for tok in dead[-2:] if len(dead) < 3 else [dead[self.steps % len(dead)], dead[-1]]:
            r = self.probe(tok, "/auth/me")
            assert r.status_code == 401 and r.json() == {"detail": "Not authenticated"}, (tok["id"], r.status_code)

    def _boss(self) -> Session:
        bosses = [u["id"] for u in self.m["users"].values() if u["role"] == "boss" and u["active"]]
        assert bosses, "model lost its last active boss - the API must never allow that"
        return self.mint(bosses[0])

    def sessions_match_model(self):
        """Every token we ever got is accepted or rejected exactly as the model says (expiry, password change,
        deactivation, deletion)."""
        for sess in self.sessions[-4:] + [x for x in self.sessions if not self.valid(x)][-2:]:
            r = self.call("GET", "/auth/me", sess)
            assert r.status_code == (200 if self.valid(sess) else 401), (r.status_code, sess.iat, self.now)

    def lists_match_model(self):
        boss = self._boss()
        todo = self.dirty & (set(CRUD) | set(DOCS)) or set()
        for coll in sorted(todo):
            rows = self.call("GET", f"/{coll}", boss).json()
            assert {r["id"] for r in rows} == set(self.m[coll]), coll
            for row in rows:
                if coll in DOCS:
                    self.check_record(coll, self.m[coll][row["id"]], row)
                elif coll in (
                    "customers",
                    "projects",
                    "tasks",
                    "contracts",
                    "absences",
                    "expenses",
                    "templates",
                    "entries",
                ):
                    exp = self.m[coll][row["id"]]
                    self.check_record(coll, exp, row)
        if "users" in self.dirty:
            rows = {u["id"]: u for u in self.call("GET", "/users", boss).json()}
            assert set(rows) == set(self.m["users"])
            for uid, u in self.m["users"].items():
                subset_eq({k: u[k] for k in ("username", "name", "role", "active", "weekly_hours")}, rows[uid])
        # a member only ever sees their own entries/absences and stripped projects
        members = [u["id"] for u in self.m["users"].values() if u["role"] == "employee" and u["active"]]
        if members and self.dirty & {"entries", "absences", "projects", "users", "tasks"}:
            uid = members[self.steps % len(members)]
            ms = self.mint(uid)
            assert {e["id"] for e in self.call("GET", "/entries", ms).json()} == {
                i for i, e in self.m["entries"].items() if e.get("user_id") == uid
            }
            assert {e["id"] for e in self.call("GET", "/absences", ms).json()} == {
                i for i, e in self.m["absences"].items() if e.get("user_id") == uid
            }
            visible = set(self.m["projects"])  # every user sees every project
            plist = self.call("GET", "/projects", ms).json()
            assert {p["id"] for p in plist} == visible
            assert all(not ({"rate", "notes", "budget_hours"} & set(p)) for p in plist)
            tlist = self.call("GET", "/tasks", ms).json()
            assert {t["id"] for t in tlist} == set(self.m["tasks"])
            assert all("rate" not in t for t in tlist)
            assert all(set(u) <= {"id", "name", "role"} for u in self.call("GET", "/users", ms).json())

    def dashboard_matches_model(self):
        if not self.dirty & {"entries", "absences", "users"}:
            return
        boss = self._boss()
        entries, absences = list(self.m["entries"].values()), list(self.m["absences"].values())
        for uid, u in list(self.m["users"].items())[:4]:
            days = {date.today()}  # the server computes "this week" on its own clock: accept either side of the call
            r = self.call("GET", f"/dashboard?user_id={uid}", boss)
            days.add(date.today())
            assert r.status_code == 200, r.text
            d = r.json()
            candidates = [oracle.week_target_and_worked(u, entries, absences, day) for day in sorted(days)]
            matches = [(t, w) for t, w in candidates if approx(d["target"], t) and approx(d["worked"], w)]
            assert matches, (u["username"], d, candidates)
            target, worked = matches[0]
            assert approx(d["remaining"], max(target - worked, 0)), (d, target, worked)
        assert self.call("GET", f"/dashboard?user_id={DEAD_ID}", boss).status_code == 404

    def finance_matches_model(self):
        if not self.dirty & {"invoices", "order_confirmations", "expenses", "settings"}:  # confirmations are no money
            return
        boss = self._boss()
        klein, accrual = self.settings["kleinunternehmer"], self.settings["accounting"] == "accrual"
        for year in (YEAR, YEAR - 1):
            rev = vat_out = recv = exp_cost = vat_in = Decimal(0)
            for inv in self.m["invoices"].values():
                if inv["status"] in ("draft", "final", "cancelled"):
                    continue  # "final" is not issued yet: no revenue, no VAT, no receivable
                t = self.frozen.get(inv["id"]) or oracle.doc_totals(inv, klein)
                if inv["status"] != "paid":
                    recv += t["gross"]
                    if not accrual:
                        continue
                when = inv["date"] if accrual else inv.get("paid_date")
                if when and when.startswith(f"{year}-"):
                    rev += t["net"]
                    vat_out += t["vat"]
            for x in self.m["expenses"].values():
                if x["date"].startswith(f"{year}-"):
                    cost, vat = oracle.expense_shares(x, klein)
                    exp_cost += cost
                    vat_in += vat
            f = self.call("GET", f"/finance?year={year}", boss).json()
            tot = f["totals"]
            # exact: the server rounds VAT per document and rate group and each expense's deductible share per record
            # half-up; oracle.doc_totals / oracle.expense_shares do the same, so the sums must agree to the cent
            for key, want in dict(revenue=rev, vat_out=vat_out, expenses=exp_cost, vat_in=vat_in, profit=rev - exp_cost,
                                  vat_due=0 if klein else vat_out - vat_in).items():  # fmt: skip
                assert dec(tot[key], key) == Decimal(want), (year, key, tot[key], want, klein, accrual)
            assert dec(f["open_receivables"], "open_receivables") == recv, (year, f["open_receivables"], recv)
            assert f["year"] == year and f["kleinunternehmer"] == klein

    @invariant()
    def everything_matches_the_model(self):
        """One invariant (hypothesis runs separate ones in alphabetical order, which would clear `dirty` too early)."""
        self.sessions_match_model()
        self.tokens_match_model()
        self.lists_match_model()
        self.allocations_match_model()
        self.suppliers_match_model()
        self.dashboard_matches_model()
        self.finance_matches_model()
        self.dirty = set()


def test_offer_to_invoice_accepts_the_server_stamp_after_midnight(monkeypatch):
    """TODAY is fixed when the module is imported (26th); the server stamps the invoice date on its own clock after
    midnight (27th). The pre-fix expectation kept the sent body date and failed; the stamp must be accepted."""

    class Clock(date):
        readings = iter([date(2026, 10, 26), date(2026, 10, 27)])  # model reads before the call, then after

        @classmethod
        def today(cls):
            return next(cls.readings)

    monkeypatch.setitem(globals(), "date", Clock)
    monkeypatch.setitem(globals(), "TODAY", date(2026, 10, 26))

    class Model:  # the two pure helpers of ApiMachine; neither touches instance state
        doc_expected = ApiMachine.doc_expected
        check_record = ApiMachine.check_record

    body = {
        "project_id": "p1",
        "lines": [],
        "date": TODAY.isoformat(),
    }  # sent by offer_to_invoice, ignored by the server
    act = {
        "id": "d1",
        "date": "2026-10-27",
        "status": "draft",
        "template_id": "classic",
        "lines": [],
        "project_id": "p1",
    }

    stale = Model.doc_expected(Model(), "invoices", body, None) | {"id": "d1"}
    with pytest.raises(AssertionError, match="date"):
        Model.check_record(Model(), "invoices", stale, act)

    days = {date.today().isoformat()}  # 2026-10-26, before the call
    days.add(date.today().isoformat())  # 2026-10-27, after the call
    exp = Model.doc_expected(Model(), "invoices", {k: v for k, v in body.items() if k != "date"}, None) | {"id": "d1"}
    settle_default_date(exp, act, days)
    Model.check_record(Model(), "invoices", exp, act)
    assert exp["date"] == "2026-10-27"

    exp = Model.doc_expected(Model(), "invoices", {k: v for k, v in body.items() if k != "date"}, None) | {"id": "d1"}
    with pytest.raises(AssertionError, match="expected one of"):
        settle_default_date(exp, dict(act, date="2026-10-28"), days)


# The run is split into SHARDS independent state machines with 1/SHARDS of the examples each, so that pytest-xdist can
# run them on different workers. Each shard is its own class and therefore draws its own (deterministic) examples.
SHARDS = 3


def _shard(n: int):
    machine = type(f"ApiMachineShard{n}", (ApiMachine,), {})
    base = settings.default
    machine.TestCase.settings = settings(base, max_examples=-(-base.max_examples // SHARDS))
    return type(f"TestApiStatefulShard{n}", (machine.TestCase,), {})


TestApiStatefulShard1, TestApiStatefulShard2, TestApiStatefulShard3 = (_shard(i) for i in range(1, SHARDS + 1))


pytestmark = pytest.mark.randomized
