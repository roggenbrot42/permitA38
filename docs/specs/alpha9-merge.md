# Specification: merging 0.4.0-alpha.9 into the VAT + accounting release (#196)

Status: architect decision (Opus), 2026-12-05. This settles `alpha9-fixes.md` section D, its open problem, G's
gate (#216) and `order-confirmation.md` section 8 for v0.5.0-alpha.1. Review tier: **Full** (money, VAT, numbering,
migrations).

## 1. Issued and posted

* **Issued** means the invoice has its `issued` snapshot. The snapshot is taken at **Mark as sent**, whether or not
  accounting is initialised.
* **Posted** means it also has its `issue` journal entry. The entry is written at Mark as sent when the invoice's
  year is initialised; otherwise the initialisation replay writes it.
* `draft` and `final` invoices are never issued. A legacy numbered `draft` (R1.3) counts as `final`.
* **Legacy data** (written before 0.5, no snapshot): a `sent`/`paid` invoice without a snapshot counts as issued
  (`credit-notes-payments.md` 2.3, legacy read rule); its snapshot is taken at the initialisation. A `cancelled`
  invoice without a snapshot is ambiguous: written before 0.5 it was issued; cancelled from `final` it never was.
  * **`final` → `cancelled`** stores the server-owned marker `cancelled_unsent: true` on the invoice (clients cannot
    set or clear it; reopen removes it).
  * The **initialisation** takes the snapshots of legacy `sent`/`paid` invoices **and** of `cancelled` invoices
    without a snapshot and without the marker **before** the review resolutions run, so the storno of an unpaid
    legacy cancelled invoice (E24) acts on an issued invoice. A `cancelled` invoice with the marker gets no
    snapshot, no entry and no storno.
  * An invoice cancelled from `final` under 0.4.0-alpha.9 has no marker and is treated as legacy: it gets its
    snapshot and the automatic storno, which nets to zero. The review list names it, so the user sees it.
* One helper, `invoice_state.is_issued(inv)`, decides "issued" everywhere. It replaces every `status != "draft"`
  style check in `core/service/`, `core/accounting/`, the initialisation, `finance_journal`, the DATEV export, the
  UStVA/ZM drill-down and the stateful model. The implementer greps for them; the reviewer greps again.
  * **Uses "issued":** the freeze, the derived fields (`open_amount`, `creditable`, …), payments, refunds, credit
    notes, write-off and its reversal, and settle-discount. On a non-issued invoice these return **409** `The
    invoice is not sent yet. Mark it as sent first.`
  * **Uses "posted":** the reopen refusal (section 2).
* **Finalize** (`draft` → `final`) assigns the number and posts nothing. It also takes no snapshot. A `final` invoice
  stays editable (alpha.9 B1). The credit-notes-payments freeze ("every invoice whose status is not `draft`") now
  reads "every issued invoice".
* **Mark as sent** (`final` → `sent`) is the issue event: the snapshot, the `issue` posting when the year is
  initialised, and the derived fields. The
  snapshot and posting rules are unchanged from `credit-notes-payments.md` and `accounting.md` section 9.1; only the
  trigger moves.
* **`final` → `paid` directly** issues first, then records a payment of the open amount dated today, in one
  transaction. Where the 0.5 PUT path already translates `status: paid` into a payment (E9), that translation is
  reused; where it does not, the merge adds it. A stored `paid` without payment rows remains only for legacy data.
* **`final` → `cancelled`** posts nothing and takes no snapshot. The invoice was never issued. Its number stays taken
  and is documented by the cancelled record, which still carries the CANCELLED stamp. No storno credit note is made.
* **`sent`/`paid`/`cancelled` of an issued invoice** keep the 0.5 rules: correction only through credit notes and
  payments, and a storno credit note is the only way back.

## 2. Reopen

`POST /api/invoices/{id}/reopen` (alpha.9 B1):

* **Posted invoice:** refused with **409** `This invoice is posted. Issue a credit note (storno) instead of reopening
  it.`
* **Issued, not posted** (accounting not initialised): allowed. The reopen also removes the `issued` snapshot, in
  the same transaction, and the `numbering_log` row records that (`before.issued: true`). This is the only write
  that may clear the snapshot; the guard or the service rule that keeps the snapshot unchanged gets this one
  exception.
* **Never issued** (`cancelled` from `final`): allowed.
* **Issued, not posted, with payment rows or credit notes:** refused with **409** `The invoice has payments or
  credit notes; reverse them first.` Removing the snapshot would leave them without their invoice.

All of alpha.9's other reopen rules stay: boss only, session only, a reason, the `numbering_log` row, and the
refusal of imported originals. The initialisation replay treats `final` like `draft`.

## 3. Gates for `final` invoices (G, #216)

While an invoice in `final` (or a legacy numbered `draft`) has its `date` in the period, these return **409**
`N finalized invoice(s) not sent are dated in <period>: mark them as sent or cancel them first.`, with the body key
`final_invoices: [{id, number, date}]`:

* finalising a VAT return for that period;
* locking a month, by hand or through a return;
* closing the year (accrual) or ending the year (EÜR), for any month of the year.

ZM reports are gated the same way, because an EU-service invoice in `final` is not in them.

**Initialisation.** The init wizard refuses with **409** while a `final` invoice is dated before the accounting
start, using the same message and body: such an invoice would become a pre-start event after the start. The review
list shows them so the user can mark them sent or cancel them first.

**Mark as sent into a locked period** is refused with **409** (the existing issue-posting lock check): a `final`
invoice stays editable, so its date can be moved into a locked month after the lock. The user moves the date to an
open month or cancels the invoice. There is no late-document path for an unsent invoice (architect decision
2026-12-05; replaces the late-document wording of the first version).

**A `cancelled` invoice that was never issued** (`cancelled_unsent`) cannot be set to `sent`, `paid` or any other
status by a PUT: **409** `The invoice is cancelled. Reopen it first.` Only reopen brings it back (to `final`).

alpha.9's warning banners and the check-db warning `invoice.final_past_period` stay. With accounting initialised, the
banners use the year's VAT frequency instead of the calendar month. This is optional in this merge; when it is not
done, the calendar month stays, which is the stricter rule.

## 4. Order confirmations

* Order confirmations are never posted, and they never count as money (order-confirmation section 8).
* The contract's "all paid" (order-confirmation section 3.6) is derived from the invoices' `open_amount` ≤ 0 when the
  invoice is issued, not from status `paid`. A `final` or `draft` invoice is not paid.
* Money in their API responses is decimal strings, like every endpoint in 0.5. The money guards and the API models
  of the randomized suites must cover the new routes.
* main never had decimal-string money (M0b). Everything alpha.9 added therefore returns floats and must be converted
  at the API boundary: order confirmations, `GET /api/contracts/closing`, the PO fields, and the structured 409
  bodies of the date order. The web code added by alpha.9 must not compute with money in JavaScript and must format
  the strings: the order-confirmation, PO and contract-closing parts of `web/app2.js` / `web/app.js`, and any new web
  file. The web work package names these explicitly.
* The order-confirmation number sequence (AB-) and the credit-note sequence are separate document types on the
  numbering page. Both stay.

## 5. Migrations

main's chain ends with `cfee8235` (`0019-order_confirmations`). The first accounting migration (`0019-accounting_journal`)
gets `-- requires: cfee8235` in all three dialect folders. Nothing else in the migration files changes.

The accounting files are renamed `0020-accounting_journal`, `0021-accounting_documents`, `0022-accounting_row_state`
and `0023-year_closing_hash`, so the ordinals stay unique. Their ids stay. Tests that name the files are adapted.

## 6. Web

* The step buttons replace the status select (alpha.9 W).
  * **Mark as sent** on a `final` invoice issues it (section 1).
  * **Mark as paid** on an issued invoice keeps alpha.9's button. It PUTs `paid`, which the server translates into
    a payment of the open amount dated today. The payments panel stays for partial payments and other dates.
* **Back to not sent…** is shown only when the invoice is not issued (`issued` derived field false). Otherwise the
  editor shows the credit-note actions as in 0.5.
* The read-only editor of an issued invoice (0.5 W1) applies from `sent` on. A `final` invoice uses alpha.9's
  editable editor with the "not sent" banner.

## 7. Tests (merge work package)

* **Oracle:**
  * finalize → `final`: no journal entry, no snapshot.
  * Mark as sent → one `issue` entry, identical to the former finalize posting (A1 numbers).
  * `final` → `paid` → `issue` plus payment entries.
  * `final` → `cancelled` → no entry.
* Reopen: 409 when issued; allowed for a `final` → `cancelled` invoice and before initialisation.
* Gates: VAT return finalise, month lock, year closing / year end and ZM give 409 with a `final` invoice in the
  period, and succeed after mark as sent or cancel.
* The stateful model learns: posting at mark sent; reopen refused when posted; the gates.
* Migrations: the chain is valid (one head), and a migrated database equals `schema.py`.
* Order confirmations: money guards are green, and the randomized API models are updated.

## 8. Review decisions (architect, 2026-12-05, after the Full review of c0475d46)

1. **One definition of "issued".** `invoice_state.is_issued(inv)`: the invoice has an `issued` snapshot, **or** it
   has none and its status is `sent`, `paid` or `cancelled` without the `cancelled_unsent` marker (legacy data). A
   credit note counts by its own snapshot. The initialisation, `integrity.py`, `calc.py`, `procurement.py` and the
   other status lists use the helper. (The planner's "not invoiced" list stays as alpha.9 has it.) A PUT to `sent` on
   a legacy cancelled invoice is therefore refused like any status change of an issued invoice.
2. **Reopen.**
   * A credit note (any `credit_kind`, `kind: credit_note`) can never be reopened: **409** `A credit note cannot be
     reopened.`
   * Once accounting is initialised (an accounting start is set), an issued invoice is refused with the posted
     message, whether or not it has an `issue` entry (EÜR/Ist, small business, zero invoices, pre-start invoices
     with an opening item).
   * Before initialisation the section 2 rules stay (no payments, no credit notes; the snapshot is removed).
3. **Mark as sent checks the invoice again**: the same preconditions as finalize (a customer, at least one line, the
   other finalize checks). The `paid_date` checks are one shared helper for the final → paid path and the issued
   path.
4. **An invoice dated before the accounting start, sent after the initialisation,** gets its pre-start baseline at
   once (`OpeningItemService.sync_invoice`, the "late pre-start event" rule of `accounting.md` section 16) in the
   same transaction, and a check-db sanity warning `invoice.issued_before_start_late` that its VAT belongs to a
   period outside the app.
5. **The gates use the invoice date or the performance date** (the performance date as the postings define it, `postings_issue.performance_date`: `service_to`, else `service_from`, else the invoice date; corrected in section 9; old wording: the later of `service_to` / `service_date` if
   present, else the invoice date): an invoice blocks a period when either date lies in it. This covers Soll
   taxation, where the VAT follows the performance, and the ZM quarter.
6. **The automatic storno of a legacy cancelled invoice at the initialisation** carries, per rate, the VAT date of
   the issue it reverses (the performance date), not its own date, so the issue and the storno fall into the same
   VAT period and net to zero there. The review list shows each such invoice (an information item, no question).
   Real credit notes keep their own date (§ 17 UStG). Adviser question TA-52.
7. **The init 409 names the invoices**: the web shows number and date of every entry of `final_invoices`; `check()`
   lists them as review items.
8. Smaller: the importer finalizes and issues in **one** transaction; the credit-note create response returns money
   as decimal strings; the lock preview may return the gate 409 (accepted); the ZM gate blocks on every unsent
   invoice in the quarter (conservative, accepted); a date edit into an already locked month is refused only at
   Mark as sent (accepted, section 3).

### Adviser questions from the logic review (to add to `docs/tax-adviser-review.md` as TA-52..55 when this spec
merges into the release; TA-51 is main's reopen question)

* **TA-52** Before the books start in the app, may an invoice that was already sent be reopened, changed and sent
  again under the same number, or must it be corrected with a credit note (§ 14c UStG, § 31 UStDV)? (The app allows
  it only before the initialisation, without payments or credit notes.)
* **TA-53** A legacy cancellation recorded without a cancel date: is the reversal declared in the period of the
  original performance (the app's choice, section 8 item 6) or in the period of the invoice or cancellation date?
  What applies to an invoice that was numbered but never sent?
* **TA-54** Soll taxation, an invoice written after its performance month was filed: amended return for the
  performance month, or declared in the current period? (The app refuses Mark as sent into a locked month and gates
  on the performance date, section 8 item 5.)
* **TA-55** An invoice dated before the books start in the app but sent afterwards: is its VAT always declared in the
  earlier period outside the app? (The app posts only the pre-start baseline and warns, section 8 item 4; under Ist the VAT of a later payment is declared in the app, section 9.)

## 9. Review decisions (architect, 2026-12-15, after the Full review of c0475d46..6f92f211)

1. **`vat_date_override` is server-owned.** It joins `INTERNAL_DOCUMENT_FIELDS` (so `DocumentIn`/`InvoiceIn` drop it
   and it is in `_SERVER_OWNED`), `RecordService.prepare_document` pops it from every request and carries it over from
   the stored record. Only `ReviewApplier.storno_unpaid` sets it. `post_credit` parses it tolerantly: a non-ISO value
   is a `ServiceError(422)`, never a 500. The transfer restore copies rows verbatim (trusted backup data, as for every
   other server-owned field).
2. **One performance date.** The final-invoice gates (`final_gate.py`) call `postings_issue.performance_date()`
   (`service_to`, else `service_from`, else the invoice date). An invoice blocks a period when its invoice date or this
   performance date lies in it. The init messages say "dated or performed before the accounting start".
3. **The late pre-start warning** (`invoice.issued_before_start_late`) compares the invoice's `issued_at` with the
   stored time of the initialisation, never with journal rows; issued at or after that time counts as late. It is
   raised **only under Soll** (`vat_basis` soll): under Ist the VAT of a later payment arises in the app, which is
   correct. Wording: "dated before the accounting start, sent after it: its VAT belongs to a period before the books
   start in the app".
4. **`migrated_cancellation` message by VAT basis.** Soll: as now (the VAT date). Ist: "Cancelled, never paid: a storno
   credit note is created automatically; issue and storno net to zero" (no VAT date).
5. **An answer to an information item** is refused with 422 `This item needs no answer.`; the wizard counts only rows
   with resolutions ("N of M rows still need an answer").
6. `calc._legacy_figures` uses `invoice_state.is_issued`.
