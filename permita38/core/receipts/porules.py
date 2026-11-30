"""Rules for the customer's order (PO) document (docs/specs/order-confirmation.md, 3.7).

Takes the words of a read file, like ``docrules``: the PO number after a label, the date after a label, and the
customer named in the text. Totals come from ``docrules`` (the service calls it). Nothing here touches the network or
logs file content.
"""

import re
from dataclasses import dataclass, field

from . import textrules
from .extraction import Word

LABELS = (
    r"bestell[\s\-]?nummer", r"bestell[\s\-]?nr", r"bestellung", r"auftrags[\s\-]?nummer", r"auftrags[\s\-]?nr",
    r"purchase\s+order", r"order\s+number", r"order\s+no", r"p\.\s?o\.", r"po(?:\s+number)?",
)  # fmt: skip
VALUE_MAX = 60
MAX_NOTE_VALUES = 5
_VALUE = re.compile(
    r"(?<![\w\-])(?:" + "|".join(LABELS) + r")(?![a-zäöüß])"
    r"[\s:.#]*(?:(?:no|nr|number|nummer)\b[\s:.#]*)?([A-Za-z0-9][A-Za-z0-9\-/._]{0,%d})" % (VALUE_MAX - 1),
    re.IGNORECASE,
)
_NOT_VALUE = {"vom", "von", "from", "dated", "date", "datum", "no", "nr", "of", "number", "nummer", "und", "and"}
_DATE_STRONG = re.compile(r"bestelldatum|order\s+date|date\s+of\s+order|datum\s+der\s+bestellung")
_DATE_WEAK = re.compile(r"(?<![a-zäöüß])datum|(?<![a-z])date\b")
_DATE_NOT = re.compile(
    r"liefer|delivery|leistung|f[äa]llig|\bdue\b|g[üu]ltig|valid|angebot|offer|rechnung|invoice|zahl"
)


@dataclass
class PoExtraction:
    number: str | None = None
    other_numbers: list[str] = field(default_factory=list)
    date: str | None = None


def _flat(text: str) -> str:
    return " ".join(text.casefold().split())


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text).upper()


def _clean_value(raw: str) -> str | None:
    value = raw.rstrip(".,;:-/_")
    if not value or len(value) > VALUE_MAX or value.casefold() in _NOT_VALUE:
        return None
    if not any(ch.isdigit() for ch in value):  # "Bestellung bestaetigt" is no number
        return None
    if re.fullmatch(r"\d{1,2}\.\d{1,2}\.(?:\d{2}|\d{4})|\d{4}-\d{2}-\d{2}", value):
        return None  # a date, not a number
    return value


def numbers(lines: list[textrules._Line], own_number: str | None) -> list[str]:
    """Candidates in reading order without duplicates; our own offer number is never one."""
    own = _flat(own_number or "")
    out: list[str] = []
    for ln in lines:
        for m in _VALUE.finditer(ln.text):
            value = _clean_value(m.group(1))
            if value is None or (own and value.casefold() == own) or value in out:
                continue
            out.append(value)
    return out


def find_date(lines: list[textrules._Line]) -> str | None:
    """The first date after a strong label (``Bestelldatum``), else after ``Datum``/``Date``, else on a PO line."""
    for pattern in (_DATE_STRONG, _DATE_WEAK):
        for ln in lines:
            if pattern is _DATE_WEAK and _DATE_NOT.search(ln.low):
                continue
            m = pattern.search(ln.low)
            if not m:
                continue
            for iso, start, _end, _between in textrules._dates(ln):
                if start >= m.end():
                    return iso
    for ln in lines:
        m = _VALUE.search(ln.text)
        if m and not _DATE_NOT.search(ln.low):
            for iso, start, _end, _between in textrules._dates(ln):
                if start >= m.end(1):
                    return iso
    return None


MIN_NAME = 5


def _has_word(flat_text: str, flat_name: str) -> bool:
    """The name stands in the text on word boundaries (``flat`` = casefolded, whitespace collapsed)."""
    return bool(flat_name) and re.search(r"(?<!\w)" + re.escape(flat_name) + r"(?!\w)", flat_text) is not None


def customer_match(
    text: str,
    name: str | None,
    vat_id: str | None,
    others: list[tuple[str, str]],
    own_company: str | None = None,
) -> bool | None:
    """True when the customer's name or VAT id is in the text; false when another customer of the list is; else None.
    ``others`` are (name, vat id) pairs of the other customers. Names match on word boundaries, case-insensitively; a
    candidate name has at least ``MIN_NAME`` characters and is not part of our own company name."""
    flat, compact = _flat(text), _compact(text)
    if _has_word(flat, _flat(name or "")) or (vat_id and _compact(vat_id) in compact):
        return True
    own = _flat(own_company or "")
    for other_name, other_vat in others:
        n = _flat(other_name)
        o = _compact(other_vat)
        if len(n) >= MIN_NAME and not (own and n in own) and _has_word(flat, n):
            return False
        if len(o) >= 6 and o in compact:
            return False
    return None


def parse(words: list[Word], own_number: str | None) -> PoExtraction:
    lines = textrules.group_lines(words)
    found = numbers(lines, own_number)
    return PoExtraction(number=found[0] if found else None, other_numbers=found[1:], date=find_date(lines))


def full_text(words: list[Word]) -> str:
    return "\n".join(ln.text for ln in textrules.group_lines(words))
