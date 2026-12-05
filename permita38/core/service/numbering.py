"""Document numbering: sequences per document type and period, previews, guarded changes and the audit log.

Storage: one row per (counter group, period) in ``number_sequences``. The row id is derived from the key, so two
concurrent first allocations for the same key hit the same row. Allocation (:meth:`NumberingService.allocate`) must
run inside ``store.transaction()``: the SQLite backend holds its lock for the whole transaction, so two finalizes
can never read the same counter, and a failed finalize rolls the counter back with the document (gapless).

A counter that does not exist yet is *seeded* from the existing documents on first use (the highest number that the
current pattern produces in that period; 0 if none matches). Patterns live
in the settings, which a SQL migration cannot read, so the seeding happens lazily instead of in the migration.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date
from typing import Callable

from permita38.core.errors import ServiceError
from permita38.core.numbering import (
    MAX_NUMBER,
    Pattern,
    PatternError,
    SeriesEntry,
    parse_pattern,
    period_key,
    series_bounds,
    sorting_warnings,
)
from permita38.core.repository import Repository
from permita38.core.settings import effective_settings

TYPES = {
    "invoice": "invoices",
    "offer": "offers",
    "credit_note": "credit_note",
    "order_confirmation": "order_confirmations",
}
#: the settings prefix of each numbered collection (``<prefix>_pattern`` / ``<prefix>_reset``)
_SETTINGS_KEY = {
    "invoices": "invoice",
    "offers": "offer",
    "credit_note": "credit_note",
    "order_confirmations": "order_confirmation",
}
PREVIEW_COUNT = 5
CREDIT_NOTE = "credit_note"
_NUMBER_COLLECTIONS = ("invoices", "offers", "order_confirmations")
#: the collections that can share one counter (``numbering_shared``); credit notes and order confirmations count on their own
_SHARED_COLLECTIONS = ("invoices", "offers")


@dataclass(frozen=True)
class NumberConfig:
    coll: str
    pattern: str
    reset: str
    shared: bool


def coll_for(doc_type: str) -> str:
    """'invoice' / 'offer' / 'credit_note' (also 'invoices' / 'offers') -> counter collection name. Credit notes are rows of
    ``invoices`` with ``kind = credit_note`` but have their own counter group ``credit_note``."""
    if doc_type in TYPES.values():
        return doc_type
    if doc_type in TYPES:
        return TYPES[doc_type]
    raise ServiceError(400, "Unknown document type; use invoice, offer, credit_note or order_confirmation")


def _parse_date(value) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


class NumberingService:
    def __init__(self, store: Repository, clock: Callable[[], date] | None = None):
        self.store = store
        self.clock = clock or date.today

    # ------------------------------------------------------------------ configuration
    def config(self, doc_type: str) -> NumberConfig:
        coll = coll_for(doc_type)
        st = effective_settings(self.store.settings())
        key = _SETTINGS_KEY[coll]
        shared = bool(st.get("numbering_shared")) and coll in _SHARED_COLLECTIONS
        return NumberConfig(coll, st[f"{key}_pattern"], st[f"{key}_reset"], shared)

    def _group(self, cfg: NumberConfig) -> str:
        return "shared" if cfg.shared else cfg.coll

    def _row_id(self, group: str, period: str) -> str:
        return "n" + hashlib.sha256(f"{group}|{period}".encode()).hexdigest()[:20]

    # ------------------------------------------------------------------ documents
    def _docs_in_scope(self, cfg: NumberConfig, period: str, reset: str) -> list[dict]:
        colls = _SHARED_COLLECTIONS if cfg.shared else ("invoices" if cfg.coll == CREDIT_NOTE else cfg.coll,)
        out = []
        for c in colls:
            for doc in self.store.list(c):
                if (doc.get("kind") == "credit_note") != (cfg.coll == CREDIT_NOTE):
                    continue  # credit notes live in ``invoices`` but count only for their own sequence
                day = _parse_date(doc.get("date"))
                if day is not None and period_key(reset, day) == period:
                    out.append(doc)
        return out

    def _numbers_in_use(self) -> set[str]:
        return {d["number"] for c in _NUMBER_COLLECTIONS for d in self.store.list(c) if d.get("number")}

    def _pattern(self, cfg: NumberConfig) -> Pattern:
        """The stored pattern. Lenient: a pattern from an older version must not break finalize and previews."""
        try:
            return parse_pattern(cfg.pattern, strict=False)
        except PatternError as e:
            raise ServiceError(409, f"The stored numbering pattern is invalid ({e}); fix it under Numbering") from None

    def _seed(self, cfg: NumberConfig, pattern: Pattern, reset: str, period: str) -> int:
        """The highest number the pattern produced in this period (0 if none). Numbers of other formats are ignored;
        numbers that are already taken are skipped when allocating, so they cannot be handed out twice."""
        return max(self._sequence_numbers(pattern, self._docs_in_scope(cfg, period, reset)), default=0)

    @staticmethod
    def _sequence_numbers(pattern: Pattern, docs: list[dict]) -> list[int]:
        """Sequence numbers of the documents whose number the pattern produced for the document's own date."""
        out = []
        for d in docs:
            number, day = d.get("number"), _parse_date(d.get("date"))
            if not number or day is None:
                continue
            n = pattern.match(number)
            if n and pattern.date_consistent(number, day):
                out.append(n)
        return out

    def _last(self, cfg: NumberConfig, pattern: Pattern, day: date) -> int:
        period = period_key(cfg.reset, day)
        row = self.store.get("number_sequences", self._row_id(self._group(cfg), period))
        if row is not None:
            return int(row.get("last_value") or 0)
        return self._seed(cfg, pattern, cfg.reset, period)

    def _candidates(self, cfg: NumberConfig, pattern: Pattern, day: date, count: int) -> list[tuple[int, str]]:
        """The next ``count`` (sequence, number) pairs that are not in use yet."""
        taken = self._numbers_in_use()
        out: list[tuple[int, str]] = []
        n = self._last(cfg, pattern, day)
        while len(out) < count:
            n += 1
            if n > MAX_NUMBER:
                raise ServiceError(409, "The number sequence is exhausted; change the start number first")
            number = pattern.format(day, n)
            if number not in taken:
                out.append((n, number))
        return out

    # ------------------------------------------------------------------ public reads
    def preview(self, doc_type: str, count: int = PREVIEW_COUNT) -> list[str]:
        cfg = self.config(doc_type)
        pattern = self._pattern(cfg)
        return [number for _, number in self._candidates(cfg, pattern, self.clock(), count)]

    def status(self, doc_type: str) -> dict:
        cfg = self.config(doc_type)
        pattern = self._pattern(cfg)
        day = self.clock()
        period = period_key(cfg.reset, day)
        found = self._sequence_numbers(pattern, self._docs_in_scope(cfg, period, cfg.reset))
        return {
            "type": doc_type,
            "pattern": cfg.pattern,
            "reset": cfg.reset,
            "shared": cfg.shared,
            "period": period,
            "next": self.preview(doc_type),
            "highest_in_period": max(found, default=0),
            "warnings": sorting_warnings(pattern, cfg.reset),
        }

    def log(self, doc_type: str | None = None) -> list[dict]:
        rows = self.store.list("numbering_log")
        if doc_type:
            rows = [r for r in rows if r.get("doc_type") == coll_for(doc_type)]
        return rows

    # ------------------------------------------------------------------ allocation (inside a transaction)
    def allocate(self, coll: str, day: date) -> str:
        """Take the next number for a document of ``coll`` dated ``day``. Call inside ``store.transaction()``."""
        cfg = self.config(coll)
        pattern = self._pattern(cfg)
        ((n, number),) = self._candidates(cfg, pattern, day, 1)
        self.store.save(
            "number_sequences",
            dict(
                id=self._row_id(self._group(cfg), period_key(cfg.reset, day)),
                doc_type=self._group(cfg),
                period=period_key(cfg.reset, day),
                last_value=n,
            ),
        )
        return number

    def imported_number_note(self, coll: str, number: str, day: date) -> str | None:
        """A hint for the import report when an imported number does not move the counter of its document date."""
        cfg = self.config(coll)
        pattern = self._pattern(cfg)
        if pattern.match(number) is not None and not pattern.date_consistent(number, day):
            return "the date part of the number differs from the document date; the number counter is not moved"
        return None

    def date_change_allowed(self, coll: str, number: str, old_date: date, new_date: date) -> str | None:
        """The period text (e.g. "2026-03") when moving a numbered document from ``old_date`` to ``new_date`` would leave
        the number's period; None when the move is fine (number not in the current pattern, or still consistent)."""
        cfg = self.config(coll)
        try:
            pattern = self._pattern(cfg)
        except ServiceError:  # a broken stored pattern never blocks a date edit
            return None
        if pattern.match(number) is None or not pattern.date_consistent(number, old_date):
            return None
        if pattern.date_consistent(number, new_date):
            if period_key(cfg.reset, old_date) == period_key(cfg.reset, new_date):
                return None
            return period_key(cfg.reset, old_date)  # YYYY (yearly) or YYYY-MM (monthly)
        if pattern.has("month"):
            has_year = pattern.has("year") or pattern.has("yy")
            return f"{old_date.year:04d}-{old_date.month:02d}" if has_year else f"month {old_date.month:02d}"
        return f"{old_date.year:04d}" if pattern.has("year") else f"{old_date.year % 100:02d}"

    def _series_entries(self, pattern: Pattern) -> dict[str, list[SeriesEntry]]:
        """Series key -> (sequence number, date, number, id) of the invoices whose number the pattern produced and is
        date-consistent for the invoice's own date. Numbers of other formats are ignored (docs/specs R3.1)."""
        out: dict[str, list[SeriesEntry]] = {}
        for d in self.store.list("invoices"):
            number, day = d.get("number"), _parse_date(d.get("date"))
            if not isinstance(number, str) or day is None:
                continue
            if d.get("kind") == "credit_note":
                continue  # credit notes have their own sequence and rules
            n = pattern.match(number)
            key = pattern.series_key(number)
            if n and key is not None and pattern.date_consistent(number, day):
                out.setdefault(key, []).append((n, day, number, d.get("id")))
        return out

    def date_order_error(
        self,
        coll: str,
        number: str,
        day: date,
        exclude_id: str | None = None,
        *,
        finalizing: bool = False,
        old_day: date | None = None,
    ) -> ServiceError | None:
        """Invoice numbers and dates rise together (docs/specs/alpha9-fixes.md N, R3): a 409 ``ServiceError`` with
        body ``code``/``side``/``bound_number``/``bound_date`` (and ``suggested_date`` when finalizing too early) when
        an invoice ``number`` dated ``day`` lies outside the bounds of its series; None when fine or not applicable.
        ``exclude_id`` is the invoice itself. ``old_day`` is the stored date of an edit: a move that is still outside
        the bounds but strictly closer than ``old_day`` is accepted (R3.3). Only invoices are checked."""
        if coll != "invoices":
            return None
        cfg = self.config(coll)
        try:
            pattern = self._pattern(cfg)
        except ServiceError:  # a broken stored pattern never blocks a date edit
            return None
        n = pattern.match(number)
        key = pattern.series_key(number)
        if n is None or key is None or not pattern.date_consistent(number, day):
            return None
        lower, upper = series_bounds(self._series_entries(pattern).get(key, []), n, exclude_id)
        before = lower is not None and day < lower[1]
        after = upper is not None and day > upper[1]
        if not before and not after:
            return None
        if old_day is not None:

            def distance(d: date) -> int:
                return max(0, (lower[1] - d).days if lower else 0, (d - upper[1]).days if upper else 0)

            if distance(day) < distance(old_day):  # a strictly closer date; the old one was outside, too
                return None
        side, bound = ("before", lower) if before else ("after", upper)
        assert bound is not None
        body: dict = {
            "code": "numbering.date_order",
            "side": side,
            "bound_number": bound[2],
            "bound_date": bound[1].isoformat(),
        }
        if before and finalizing:
            body["suggested_date"] = max(bound[1], self.clock()).isoformat()
        if lower is not None and before and not after and finalizing:
            msg = (
                f"The invoice date {day.isoformat()} is before {lower[2]} ({lower[1].isoformat()}); "
                f"date it {lower[1].isoformat()} or later."
            )
        else:
            parts = []
            if lower is not None and before:
                parts.append(f"before {lower[2]} ({lower[1].isoformat()})")
            if upper is not None and after:
                parts.append(f"after {upper[2]} ({upper[1].isoformat()})")
            msg = f"{number} must not be dated {' or '.join(parts)}."
        return ServiceError(409, msg, body=body)

    def date_order_violation(
        self, coll: str, number: str, day: date, exclude_id: str | None = None, *, finalizing: bool = False
    ) -> str | None:
        """The message of :meth:`date_order_error`, or None."""
        err = self.date_order_error(coll, number, day, exclude_id, finalizing=finalizing)
        return err.message if err else None

    def observe_imported(self, coll: str, number: str, day: date) -> bool:
        """An imported document carries its own number: move the counter so the next number follows it.

        Returns True if the counter moved. (No previews here: this runs once per imported row.)
        """
        cfg = self.config(coll)
        pattern = self._pattern(cfg)
        n = pattern.match(number)
        if n is None or not pattern.date_consistent(number, day):
            return False  # not our format, or a number of another year/month: the counter of this period stays
        period = period_key(cfg.reset, day)
        row_id = self._row_id(self._group(cfg), period)
        row = self.store.get("number_sequences", row_id)
        current = int(row.get("last_value") or 0) if row is not None else self._seed(cfg, pattern, cfg.reset, period)
        if row is not None and n <= current:
            return False
        # persist the counter even when the seed already covers n: the seed is computed from the documents, and
        # would shrink again if an import is undone; a stored counter never moves back
        self.store.save(
            "number_sequences",
            dict(id=row_id, doc_type=self._group(cfg), period=period, last_value=max(n, current)),
        )
        return n > current

    # ------------------------------------------------------------------ guarded changes
    def check(
        self,
        doc_type: str,
        *,
        pattern: str | None = None,
        reset: str | None = None,
        next_number: int | None = None,
    ) -> dict:
        """Dry run of :meth:`update`: the warnings and the resulting preview. Writes nothing."""
        cfg = self.config(doc_type)
        new_pattern_text = pattern if pattern is not None else cfg.pattern
        new_reset = reset if reset is not None else cfg.reset
        try:  # an unchanged stored pattern is parsed leniently, so the start number of a legacy pattern can be changed
            new_pattern = parse_pattern(new_pattern_text, strict=new_pattern_text != cfg.pattern)
        except PatternError as e:
            raise ServiceError(400, str(e)) from None
        if next_number is not None and not 1 <= next_number <= MAX_NUMBER:
            raise ServiceError(400, "The next number must be between 1 and 1000000000")
        if pattern is not None:
            self._refuse_credit_note_collision(cfg.coll, new_pattern_text)
        if new_pattern_text != cfg.pattern and self._same_pattern_elsewhere(cfg, new_pattern_text):
            raise ServiceError(400, "Invoices, offers and order confirmations need different patterns.")
        day = self.clock()
        new_cfg = NumberConfig(cfg.coll, new_pattern_text, new_reset, cfg.shared)
        period = period_key(new_reset, day)
        docs = self._docs_in_scope(new_cfg, period, new_reset)
        found = self._sequence_numbers(new_pattern, docs)
        highest = max(found, default=0)
        target = next_number if next_number is not None else self._last(new_cfg, new_pattern, day) + 1

        warnings: list[dict] = []
        for msg in sorting_warnings(new_pattern, new_reset):
            warnings.append({"code": "sorting", "message": msg})
        if new_pattern_text != cfg.pattern and self._docs_in_scope(cfg, period_key(cfg.reset, day), cfg.reset):
            warnings.append({"code": "pattern_change", "message": "Existing numbers keep their old format."})
        if new_pattern_text == cfg.pattern and self._same_pattern_elsewhere(cfg, cfg.pattern):
            warnings.append(  # a stored clash (older data) is reported, never refused (R2.6)
                {"code": "pattern_clash", "message": "Another document type uses the same pattern."}
            )
        if new_reset != cfg.reset:
            warnings.append({"code": "reset_change", "message": "The sequence restarts on a different schedule."})
        if highest and target <= highest:
            warnings.append(
                {
                    "code": "backwards",
                    "message": f"The next number would be {target}, but {highest} is already used in this period.",
                }
            )
        elif highest and target > highest + 1:
            warnings.append(
                {"code": "gap", "message": f"Numbers {highest + 1} to {target - 1} would be skipped (a gap)."}
            )
        candidate = new_pattern.format(day, target)
        if candidate in self._numbers_in_use():
            warnings.append({"code": "duplicate", "message": f"{candidate} is already used by another document."})
        preview: list[str] = []
        taken = self._numbers_in_use()
        first: tuple[int, str] | None = None
        n = target
        while len(preview) < PREVIEW_COUNT and n <= MAX_NUMBER:  # skip numbers in use, like the real allocation
            number = new_pattern.format(day, n)
            if number not in taken:
                preview.append(number)
                first = first or (n, number)
            n += 1
        if cfg.coll == "invoices" and first is not None:  # R3.5: the first number allocation would really hand out
            cand_n, cand = first
            key = new_pattern.series_key(cand)
            above = [e for e in self._series_entries(new_pattern).get(key or "", []) if e[0] > cand_n]
            if above:
                low = min(above, key=lambda e: (e[1], e[0]))
                warnings.append(
                    {
                        "code": "date_order",
                        "message": f"Number {cand} and the following ones can only be used for invoices dated on or "
                        f"before {low[1].isoformat()} ({low[2]}).",
                    }
                )
        return {
            "type": doc_type,
            "pattern": new_pattern_text,
            "reset": new_reset,
            "next": target,
            "preview": preview,
            "highest_in_period": highest,
            "warnings": warnings,
        }

    def _refuse_credit_note_collision(self, coll: str, pattern: str) -> None:
        """A credit-note pattern must not produce the numbers of an invoice or offer (and vice versa): equal pattern
        strings or an equal literal prefix before the first placeholder are refused (422)."""
        st = effective_settings(self.store.settings())
        prefix = pattern.split("{", 1)[0]
        others = ("invoices", "offers") if coll == CREDIT_NOTE else (CREDIT_NOTE,)
        for other in others:
            theirs = st[f"{_SETTINGS_KEY[other]}_pattern"]
            if pattern == theirs or prefix == theirs.split("{", 1)[0]:
                raise ServiceError(
                    422, f"The pattern {pattern} could produce the same numbers as the {_SETTINGS_KEY[other]} pattern"
                )

    def _same_pattern_elsewhere(self, cfg: NumberConfig, text: str) -> bool:
        """True when another document type already uses ``text``. Invoices and offers may share a pattern while
        their numbering is shared (they count on one sequence then)."""
        st = effective_settings(self.store.settings())
        for coll, key in _SETTINGS_KEY.items():
            if coll == cfg.coll or st[f"{key}_pattern"] != text:
                continue
            if cfg.shared and coll in _SHARED_COLLECTIONS:
                continue
            return True
        return False

    def update(
        self,
        doc_type: str,
        *,
        pattern: str | None = None,
        reset: str | None = None,
        next_number: int | None = None,
        reason: str = "",
        confirm: bool = False,
    ) -> dict:
        """Apply a change to the pattern, reset scope or next number. Risky changes need ``confirm``.

        The result has ``applied``; when it is False the caller must show the warnings and ask again with
        ``confirm=True``.
        """
        changed = pattern is not None or reset is not None or next_number is not None
        with self.store.transaction():  # check and write in one transaction: no finalize can slip in between
            result = self.check(doc_type, pattern=pattern, reset=reset, next_number=next_number)
            if result["warnings"] and not confirm:
                return {**result, "applied": False}
            cfg = self.config(doc_type)
            day = self.clock()
            try:
                before_next = self.preview(doc_type, 1)[0]
            except ServiceError:  # an invalid stored pattern is exactly what this change may be fixing
                before_next = None
            before = {"pattern": cfg.pattern, "reset": cfg.reset, "next": before_next}
            if pattern is not None or reset is not None:
                st = self.store.settings()
                key = _SETTINGS_KEY[cfg.coll]
                st[f"{key}_pattern"] = result["pattern"]
                st[f"{key}_reset"] = result["reset"]
                self.store.save_settings(effective_settings(st))
            if next_number is not None:
                new_cfg = NumberConfig(cfg.coll, result["pattern"], result["reset"], cfg.shared)
                period = period_key(new_cfg.reset, day)
                self.store.save(
                    "number_sequences",
                    dict(
                        id=self._row_id(self._group(new_cfg), period),
                        doc_type=self._group(new_cfg),
                        period=period,
                        last_value=next_number - 1,
                    ),
                )
            if changed:
                after = {"pattern": result["pattern"], "reset": result["reset"], "next": result["next"]}
                self.store.save(
                    "numbering_log",
                    dict(
                        doc_type=cfg.coll,
                        action="change" if confirm or result["warnings"] else "update",
                        before=before,
                        after=after,
                        warnings=[w["code"] for w in result["warnings"]],
                        reason=(reason or "")[:500],
                    ),
                )
        return {**result, "applied": True, "previous": before}
