# Fix release 0.4.0-alpha.9: logo alignment, "not sent yet" invoices, cancelled stamp

Status: decided (architect, 2026-11-30), maintainer answers of 2026-11-30 included. Review tier: **Full** (PNG parsing of
outside input, invoice status = money figures). Code and test passes on Sonnet, the logic pass on Opus.
This part needs no database migration. alpha.9 also ships the customer order (PO), order confirmation and contract
fulfilment work (`docs/specs/order-confirmation.md`, stacked branch `feat/order-confirmation`), and that work **adds a
migration**: once upgraded, an alpha.9 data folder cannot be opened by alpha.8.

## Maintainer reports (alpha.8)

1. **Logo.** The stored logo has a transparent strip on its right side, so it prints bigger than the visible logo and is
   not flush with the right margin.
2. **Finalize sets "sent".** Finalizing an invoice marks it *sent*. The maintainer wants to decide when it is sent; as
   long as it is not sent it must stay editable. An unsent invoice is not outstanding or overdue.
3. **Cancelled invoices are silent.** A cancelled invoice keeps its number (correct), but neither the PDF nor the list
   says that it was cancelled. The maintainer also wants a way back from an invoice that was cancelled (or marked
   sent) although it never left their hands.

## A. Logo (`permita38/core/pdf.py`, `permita38/core/documents.py`)

### A1. Crop the fully transparent border of a PNG

- In `_png_decode`, after `colour` and `alpha` are computed and **before** they are compressed, crop rows and columns
  in which **every** alpha byte is `0` from all four sides.
  - Only alpha `0` counts as empty. Partly transparent pixels (1..254) are content. White or coloured opaque pixels
    are never cropped, and JPEG is never cropped.
  - Bytes per pixel in `colour`: `1` for `/DeviceGray` and indexed, `3` for `/DeviceRGB`. Crop `colour` and `alpha`
    with the same box. The returned `w`/`h` are the cropped size.
  - **Fully transparent image** (every alpha 0): do not crop (keep the original size), so `w`/`h` are never 0.
  - After the crop, recompute whether an SMask is needed: `smask` stays `None` when every remaining alpha byte is 255.
  - No alpha (`alpha is None`): nothing changes.
- The PNG cache already stores the decoded record, so the crop runs once per logo. It applies to logos that are
  already stored: **no re-upload** is needed.
- Cost: linear in the pixel count. The existing `_PNG_MAX_PIXELS` cap still applies before decoding.

### A2. Right-align the logo in its box

- `Pdf._place(rec, x, y, max_w, max_h, align="l")`: with `align="r"` the image's right edge is at `x + max_w`
  (`left = x + max_w - rec["w"] * k`). `"l"` stays the default, so every other caller is unchanged.
- `Pdf.jpeg`, `Pdf.png` and `Pdf.image` take the same keyword `align="l"` and pass it through.
- `documents.py` `header()`: `pdf.image(..., right - 45 * MM, 18 * MM, 45 * MM, 18 * MM, align="r")`. The box stays
  45×18 mm, and the top edge stays at 18 mm.

### A3. Not in scope

- No browser-side trim. The settings preview may still show the transparent strip on the checkerboard. Only the PDF
  matters.
- No size setting.

### A4. Tests (`tests/backend/test_pdf_logo.py`)

Hand-built PNGs with a known content box are the oracle. For each case, assert the `/Width` and `/Height` of the image
XObject, and whether an `/SMask` is present:

- RGBA 10×6 with an opaque 4×2 block at (x=2, y=1) and alpha 0 elsewhere → 4×2, no SMask.
- The same block with one pixel at alpha 128 → 4×2, with an SMask.
- Gray+alpha (ctype 4) with a transparent right half → left half only.
- Indexed + `tRNS` (palette entry 0 transparent) with a transparent strip on the right.
- RGB with a colour key (`tRNS`) with a transparent strip on the right.
- Fully transparent RGBA → original size, with an SMask.
- Opaque RGB (no alpha) → unchanged.
- `align="r"`: the `cm` operator of a 100×50 image in a 200×50 box at x=10 starts its translation at x=110 (k=1).
  The default `align` keeps x=10.

## B. Invoice status "final" (finalized, not sent yet)

### B1. States and transitions (invoices only; offers are unchanged)

| Status | Meaning | Number | Editable |
|---|---|---|---|
| `draft` | not finalized | none | yes |
| `final` | **new:** finalized, not sent yet | yes | yes (the number is fixed) |
| `sent` | sent to the customer | yes | correction only (the existing banner) |
| `paid` | paid | yes | correction only |
| `cancelled` | cancelled | yes | correction only |

The server enforces these rules in `RecordService.prepare_document` (PUT) and in `SalesService`.

- **Finalize** (`POST /api/invoices/{id}/finalize`): the number is assigned as today, and the status goes `draft` →
  `final` (no longer `sent`). Offers still go to `sent`: `finalize()` branches on `coll`. Due date and
  `valid_until` are set as today.
- **PUT** an invoice with a number (`old` has a number):
  - `final` → `final`, `sent`, `paid` or `cancelled`: allowed. "Mark as sent" is a PUT with `status: "sent"`.
  - `sent` / `paid` / `cancelled` → any of `sent`, `paid`, `cancelled`: allowed, as today.
  - → `final` from any status other than `final`: **409** `Use "Back to not sent" (POST /api/invoices/{id}/reopen).`
  - → `draft`: **409** `A numbered invoice cannot go back to draft.`
  - A PUT without `status` keeps the old status, as today.
- **PUT** an invoice without a number: the status is forced to `draft` (this exists already).
- **Reopen** (new route): `POST /api/invoices/{id}/reopen`, body `ReopenIn {reason: str}`, stripped, 1..500 characters.
  - **Boss only.** Use the same rights check the `PUT /api/numbering` route uses. Other roles and API tokens without
    that right get 403.
  - Allowed from `sent` and `cancelled`.
    - From `paid`: 409 `Reverse the payment first: set the status to sent.`
    - From `final`: 409 `The invoice is not sent yet.`
    - From `draft`: 409.
  - An imported invoice (has `original_pdf` or another `_IMPORT_FIELDS` marker that identifies an imported
    original): 409 `An imported invoice is the original record and cannot be reopened.`
  - Effect, in one transaction:
    - status becomes `final`; the number, the date and every other field are unchanged;
    - one `numbering_log` row: `doc_type="invoices"`, `action="reopen"`,
      `before={"number": n, "status": old_status}`, `after={"status": "final"}`, `warnings=[]`, `reason=reason`.
  - Response: the invoice (`DocumentResult`, as finalize).
- **Delete**: a numbered invoice still cannot be deleted, including `final`. Its number is taken, so it is cancelled
  instead.

### B2. Where `final` counts

`final` is **not issued yet**. For money it is treated like `draft`; for numbers and billed time it is treated like an
issued invoice.

| Site | Rule for `final` |
|---|---|
| `calc.py` yearly figures (`status in ("draft", "cancelled")` skip, line ~362), and through it revenue, VAT and open receivables | skipped, like `draft` |
| `procurement.py` revenue by project (line ~937) | skipped, like `draft` |
| Any other revenue, VAT, receivable, outstanding or overdue sum over invoices (the implementer greps every `status` comparison on invoices: `tax.py`, `sanity_rules.py`, `sanity.py`, `mcp`, `finance`, dashboards) | skipped, like `draft` |
| `planner/load.py` `NOT_INVOICED` (hours already invoiced) | counted as invoiced (unchanged tuple) |
| Time entries billed into the invoice (`invoice_id`) | stay billed (unchanged) |
| `integrity.py` `_FINAL_INVOICE` and numbering checks | a numbered status: add `"final"` |
| `numbering.py` | unchanged (numbers are what count) |
| Importer `ALLOWED_STATUS` | unchanged: an import never creates `final` |

`models.py`: `DOC_STATUS` gets `"final"`. There are no new fields. Regenerate `api/openapi.json`.

### B3. Web (`web/app2.js`, `web/app.js`, `web/style.css`)

- **Status pill**: `final` → text `not sent`, class `warn`. The overdue colouring stays tied to `sent`.
- **Editor of a `final` invoice**:
  - no "locked" banner;
  - an info banner: `Finalized as <number>, not sent yet. You can still change it. Press Mark as sent once you have sent it.`;
  - a primary button **Mark as sent** (`data-a="docMarkSent"`): saves pending edits, then PUTs `status: "sent"`;
  - *Save* stays enabled;
  - the status select offers `Paid` and `Cancelled`.
- **Editor of a `sent` or `cancelled` invoice**, boss only: a button **Back to not sent…** (`data-a="docReopen"`).
  - It opens a `prompt()` with the text `Only if this invoice never left your hands. Reason (kept in the numbering history):`.
  - An empty or cancelled prompt does nothing. Otherwise it POSTs `reopen` and re-renders.
- **Status select**: `sent` gets the label `Sent`. `final` is never offered in the select; it is reached only by
  finalize or reopen.
- **Finalize toast**: `Finalized as <number> – not sent yet`.
- **Lists and KPIs**: *Outstanding*, *Overdue* and the customer's open amount already filter on `sent`. Check that
  `final` stays out of them and of the dashboard (`app.js` ~385).
  - The invoice list shows `final` rows with their pill.
  - A `cancelled` row has its amount struck through (class `cancelled-row`, `text-decoration: line-through` on the
    amount cell).
- The numbering page's history table shows `reopen` rows as they come (action, before/after, reason).

### B4. Cancelled stamp on the PDF (`documents.py`)

- When `doc["status"] == "cancelled"` (key on the status only, so it keeps working once 0.5 derives `cancelled`), the
  first page shows, under the document title:
  - in bold, red `#b91c1c`, 14 pt, `L["cancelled_stamp"]` (`STORNIERT` / `CANCELLED`);
  - on the next line, 9 pt, the same red, `L["cancelled_note"]` (`Diese Rechnung wurde storniert.` /
    `This invoice was cancelled.`).
  - The lines after them move down by the space this takes. Nothing is printed on later pages.
- Add the keys to both `LABELS` entries.
- Imported invoices with `original_pdf` are served as the stored original and get **no** stamp. That is intended: the
  original is the legal record.

### B5. Tests

- **Backend** (`tests/backend/test_invoice_final.py`, new):
  - finalize → `final` (offer → `sent`);
  - every allowed and refused transition of B1 with its exact status code;
  - reopen: rights (boss 200; accountant, employee and token 403), reason bounds, refused from `paid`, `final`,
    `draft` and imported, the `numbering_log` row;
  - `final` is excluded from the yearly figures and open receivables, with a hand-computed oracle: one `sent`
    1,190.00 + one `final` 595.00 → receivables 1,190.00;
  - a `final` invoice keeps its billed time entries;
  - integrity does not report a `final` numbered invoice;
  - PDF: a cancelled invoice contains `STORNIERT` (de) or `CANCELLED` (en), and a `sent` one does not.
- **Randomized models**: `tests/backend/randomized/test_api_stateful.py`, `tests/web/e2e_random/test_api_random.py`
  and `tests/web/e2e_random/test_user_journeys_random.py`.
  - The model learns finalize → `final`, mark-sent, reopen (boss), and that `final` is not outstanding.
  - Every API model is updated; this follows the maintainer's rule.
- **Browser** (`tests/web/test_invoice_final_ui.py`, new):
  - finalize shows `not sent` and the banner;
  - an edit is saved;
  - Mark as sent → `sent`;
  - Back to not sent with a reason → `final`;
  - a cancelled invoice row is struck through.

## C. Docs

- `docs/numbering.md`, legal note: finalize gives the number and the status *not sent*. The reopen route and its log
  are described: use it only when the invoice never reached the customer, and ask your tax adviser.
- `docs/tax-adviser-review.md`: add one open question: "Reopening a numbered invoice that was marked sent or cancelled
  but never reached the customer (logged with a reason): acceptable?"
- `CHANGELOG.md` `[Unreleased]` → `### Fixed` entries for the three reports.

## D. Impact on 0.5.0-alpha.1 (#196), to settle when main is merged into it

- `credit-notes-payments.md` freezes every invoice whose status is not `draft`. With alpha.9, **issued** means status
  not in (`draft`, `final`).
  - A `final` invoice stays editable and is not posted.
  - Journal posting moves from finalize to **mark sent** (`final` → `sent`, or `final` → `paid` / `cancelled`
    directly).
  - **Reopen** of a posted invoice is refused in 0.5. The storno credit note is the only way back there.
- **Open problem**: a `final` invoice whose date falls into a period that is locked before it is marked sent. Proposal:
  marking it sent requires the date to be in an open period, otherwise 409 "change the invoice date". This is decided
  in the 0.5 spec, not here.
- This section is tracked as an issue in the 0.5.0-alpha.1 milestone.

## F. "Invoice" button on the projects overview (maintainer request 2026-11-30)

- `#/projects` (`PAGES.projects` in `web/app2.js`): the *Unbilled* cell of a **customer** project with
  `unbilled_revenue > 0` gets a small button **Invoice** (`data-a="invoiceProject"`, `data-id=<project id>`). It is
  shown only with the right `can('invoices', 'write')`. The click must not open the row, so stop propagation: the row
  is `class="click" data-href`.
- The project page (`PAGES.project`) gets the same button in its head next to *Edit*, under the same conditions
  (`r.unbilled_revenue > 0`).
- Action: `POST /api/invoices/from-time` with `{project_id}` (customer and dates empty; the server takes the
  project's customer and every unbilled billable entry). On success go to `#/doc/invoices/<id>` (a draft). On error
  show the server message as an error toast.
- No backend change: the route already takes `project_id`.
- Browser test `tests/web/test_project_invoice_ui.py`:
  - a customer project with unbilled time shows the button; the click opens a draft invoice with one line per task and
    rate;
  - afterwards the button is gone (the time is billed);
  - an internal project never shows it.

## G. "Not sent" invoices must be resolved before the VAT return and the year end (maintainer, 2026-11-30)

The maintainer's rule: by the time the VAT return (Umsatzsteuer-Voranmeldung) of a period or the year-end closing is
made, every invoice of that period is either `sent` (or `paid`, which implies sent) or `cancelled`. A `final`
invoice must not outlive its period, because it is left out of revenue and VAT (B2).

Main has no VAT returns and no period closing yet, so alpha.9 **warns**. The hard gate comes with 0.5 (D, #216).
The VAT period is taken as the **calendar month**, because no filing-frequency setting exists on main. Monthly is the
strictest case and therefore the safe default.

- **Overdue rule.** A `final` invoice is *past its period* when its `date` is before the first day of the current
  month (local date). It is *past the year end* when its date is in an earlier calendar year.
- **Web banners** (`web/app2.js`):
  - **Where:** the invoice list (`#/sales/invoices`) and the Money page.
  - **Count:** it is computed in the browser from `S.d.invoices`.
  - **Warn banner** (`banner warn`): `N finalized invoice(s) not sent although their VAT month has ended. Mark them as
    sent or cancel them before your VAT return.` The text links to the list filtered on `final`, or simply to
    `#/sales/invoices`.
  - **Bad banner** (`banner bad`): when any of them is past the year end, it adds `M of them are from an earlier year:
    resolve them before the year-end closing.`
  - **Editor banner:** the same rule. The editor of such an invoice shows the warn (or bad) text in its *not sent*
    banner.
- **check-db** (`permita38/core/service/integrity.py`): a **warning** (not an error) `invoice.final_past_period`
  for each `final` invoice past its period. The message names number and date and says "past the year end" when that
  applies. A warning never blocks anything.
- **0.5 (#216):** saving a VAT return or a year closing for a period is refused (409) while a `final` invoice is dated
  in it. Mark sent / cancel / paid stay allowed. Recorded in #216.
- **Tests:**
  - backend: integrity reports the warning for a final invoice dated last month and not for one dated today. The clock
    is injected or the date is computed relative to today.
  - browser: the banner shows the count for a final invoice dated in an earlier month.

## R1. Decisions after review round 1 (architect, 2026-11-30)

- **R1.1 Invoice target statuses.** A PUT on an invoice may only set `draft` (unnumbered), `final`, `sent`, `paid` or
  `cancelled`. `accepted` / `rejected` on an invoice give **422** `Invoices cannot be accepted or rejected.`
- **R1.2 Offers never take `final`.** A POST or PUT of an offer with `status: "final"` gives **422**
  `Offers have no status final.`
- **R1.3 Legacy numbered draft** (imported, or written by an older version) is treated like `final`:
  - it may stay `draft` on PUT;
  - it may go to `final`, `sent`, `paid` or `cancelled`.
- **R1.4 Legacy unnumbered non-draft** (sent, paid or cancelled without a number): a PUT keeps its status, as on main.
  Only an unnumbered `draft` stays forced to `draft`. The spec's "exists already" in B1 was wrong; this replaces it.
- **R1.5 Date of a numbered invoice.**
  - A PUT that changes `date` is refused when the stored number matches the current pattern and is date-consistent
    for the old date but not for the new one (`pattern.date_consistent`). The response is **409**
    `The number <n> belongs to <period>; keep the date in that period or cancel the invoice.`
  - A number that does not match the pattern is not checked.
  - `due_date` is not recomputed.
- **R1.6 Tests added:**
  - header right-alignment through `documents.render` (the `cm` x of the logo equals `right - w*k`);
  - procurement revenue skips `final`;
  - reopen refused for an `imported` invoice without `original_pdf`;
  - a write-capable boss token gets 403 on reopen.
- **R1.7 Release note:** alpha.8 opening an alpha.9 data folder counts `final` invoices as revenue and refuses to save
  them (422). Do not go back to alpha.8 once invoices are finalized.
- **D additions** (from the logic review, recorded in #216):
  - the accounting initialisation `_issued` and the payment and credit-note guards test `!= "draft"`, and must exclude
    `final`;
  - the alpha.9 transition rules live in `RecordService.prepare_document` and must be ported to 0.5's
    `SalesService.update_invoice`.

## R2. Decisions after the re-review of R1 and G (architect, 2026-11-30)

- **R2.1** `date_change_allowed` (and N's `date_order_violation`) return None when the stored pattern cannot be
  parsed, not even leniently. They catch the `ServiceError`, so a broken pattern never blocks a date edit; it stays
  fixable on the Numbering page.
- **R2.2** R1.5 also refuses a date move that changes the reset period, `period_key(reset, old) != period_key(reset,
  new)`, for a number of the current pattern, even when the number holds no date part. Example: `RE-{n:04d}` with
  yearly reset, 2026 → 2027 gives 409. The message names the period.
- **R2.3** Add tests:
  - a legacy numbered draft → `paid` and → `cancelled`;
  - R2.1 (invalid stored pattern: date edit allowed);
  - R2.2 (pattern without year, yearly reset; `{month}-{n}` yearly; `RE-{year}-{n}` monthly).
  - The browser period test computes "last month" relative to the date the browser reports, not the test machine's
    `date.today()`.

## N. Invoice numbers and dates rise together (maintainer rule, 2026-11-30)

> Invoice numbers are strictly monotonic and in sequence not only numerically but also temporally: number 2 must
> come after 1 in time. Invoice 1 may never be issued after 2. It may be *sent* after 2, but its official issue date
> (the invoice `date`) must be earlier or the same.

**Rule.** Within one number sequence of invoices, a higher sequence number never carries an earlier `date`. For every
numbered invoice X:

`date(predecessor) <= date(X) <= date(successor)`

- The **predecessor** is the invoice with the largest sequence number below X's; the **successor** has the smallest
  one above.
- Cancelled invoices are part of the sequence; they keep number and date. Equal dates are allowed.
- **The sequence** is the invoices (only `invoices`, also with `numbering_shared`) whose number the current invoice
  pattern produces and is date-consistent for (`Pattern.match` + `date_consistent`), in the same reset period
  (`period_key(reset, date)`). Numbers of another format (legacy, imported originals) are ignored.
- Sending date is irrelevant: `final` → `sent` may happen in any order.

**Where it is enforced** (409, code `numbering.date_order`, message
`<number> must not be dated before <predecessor number> (<date>) or after <successor number> (<date>).`, naming only
the side that is violated):

1. **Finalize of an invoice.** It runs in the finalize transaction after the number is allocated. On violation the
   whole finalize rolls back, so the number is given back and the sequence stays gapless.
   - The usual case is a draft dated earlier than the last issued invoice. The message then says
     `The invoice date <d> is before <predecessor> (<date>); date it <date> or later.`
2. **PUT of a numbered invoice that changes `date`.** It runs in addition to R1.5.
3. **`PUT /api/numbering` going backwards** (next number below the highest in the period). There is no refusal, but
   an extra warning `date_order`: `Numbers below <highest> can only be used for invoices dated on or before
   <date of the lowest used number above the new next number>.` It joins the existing confirm flow.
4. **`permita38 check-db`** (integrity) reports existing violations as a **warning** `numbering.date_order`, one
   finding per inverted neighbour pair. Old or imported data is never refused, only reported.

The rule is implemented once, as `NumberingService.date_order_violation(coll, number, day, exclude_id=None) -> str |
None` (the message, or None). It is used by sales (finalize), records (PUT) and integrity. Only `coll == "invoices"`
is checked. Offers and order confirmations are not bound by it.

**Web** (`web/app2.js`): when *Finalize & number* gets this 409, a confirm offers
`The invoice date is before the last issued invoice (<number>, <date>). Set the date to <that date or today, whichever
is later> and finalize?`. Yes → PUT the new date, then finalize again. No → nothing changes. Other 409s keep the
error toast.

**Tests:**
- Backend `tests/backend/test_invoice_date_order.py`, all with fake data and a fixed pattern `RE-{year}-{n:04d}`
  (yearly):
  - finalize a draft dated before the last invoice → 409, the counter is unchanged (the next finalize with a good
    date gets the same number);
  - equal date → OK;
  - PUT moving 0002 before 0001 or after 0003 → 409; moving within the bounds → OK;
  - a cancelled invoice counts as a neighbour;
  - a number of another format is ignored;
  - `reset: never` spans years;
  - a backwards numbering change produces the `date_order` warning;
  - integrity reports an inverted pair as a warning.
- Browser: finalize of a back-dated draft shows the confirm, and Yes finalizes with the corrected date.

## R3. Decisions after the reviews of N and R2 (architect, 2026-11-30)

The logic review drove ~25k random operations against an independent oracle. On clean configurations the rule holds:
no inverted pair, the counter is unchanged on every refusal, and integrity finds exactly the inverted pairs. The
review found two code bugs and two weaknesses in how N defines the sequence. These decisions replace the N
definitions where they differ.

- **R3.1 The sequence is the visible number series**, not the reset period.
  - Two invoice numbers belong to the same sequence when they match the current invoice pattern, are
    date-consistent for their own date, and have the same **series key**. The series key is the number with its
    sequence digits masked; with `RE-{year}-{n:04d}`, both `RE-2026-0007` and `RE-2026-0012` give `RE-2026-#`.
  - Reset scope plays no role any more.
  - A pattern without date tokens is one series for all years, which closes the escapes of `RE-{n:04d}` with a yearly
    reset and of `RE-{year}-{n}` with a monthly reset.
  - After a reset change from yearly to never, `RE-2025-#` and `RE-2026-#` stay separate series, so there are no
    false positives.
  - The same definition is used by the write checks and by integrity.
- **R3.2 Global bounds, not neighbours.** For an invoice X with sequence number n in series S:
  - lower bound = the latest date among invoices of S with a number < n;
  - upper bound = the earliest date among invoices of S with a number > n;
  - X needs `lower <= date(X) <= upper`, where a missing side has no bound.
  - On clean data this equals the neighbour rule, and it also stops new inversions next to an existing one.
  - This fixes the successor-pick bug: with equal n, the earliest date wins.
- **R3.3 Edits that improve are allowed.** A PUT date change that violates the bounds is still accepted when the old
  date violated them too and the new date is strictly closer to the allowed interval. Any other violation is refused.
  This keeps legacy inversions fixable.
- **R3.4 Structured 409.** `ServiceError(409, message, body={...})` with these body keys next to `detail`:
  - `code: "numbering.date_order"`;
  - `side: "before" | "after"`;
  - `bound_number`: the invoice that sets the violated bound;
  - `bound_date`: ISO;
  - `suggested_date`: only for side `before` on finalize, = max(bound_date, today).
  - The message stays human-readable. The web reads only these fields, never the message text.
  - Side `before` on finalize gives the confirm of N. Side `after` shows the message as an error toast, with no
    redate offer.
- **R3.5 The backwards warning names the real bound.**
  - It takes the first number that allocation would really hand out (the first free candidate, as in `preview[0]`).
  - It warns only if a **used** number above that candidate exists in the series.
  - It names that number's date: `Number <candidate> and the following ones can only be used for invoices dated on or
    before <date> (<that number>).`
- **R3.6 Integrity** needs only the invoice pattern; it no longer skips when the offer pattern fails to parse. Rule
  `numbering.date_order` is a warning. It reports one finding per invoice that lies outside its R3.2 bounds, naming
  the bound invoice.
- **R3.7 One transaction for an invoice PUT.** `RecordService.update` for invoices reads `old`, runs the checks
  (transitions, R1.5, N) and saves inside one `store.transaction()`, so a finalize cannot slip in between.
- **R3.8 Tests:**
  - the successor-pick case: `X{year}-{n:04d}`, reset never, from the review;
  - the escape cases of R3.1;
  - no false positive after a reset change;
  - an existing inversion plus a new finalize (R3.2);
  - R3.3 improving and worsening edits;
  - R3.4 body fields for both sides;
  - R3.5 with taken numbers (1, 2, 4, 5 and next=1 → candidate 3 bound 0004's date; next=5 → no warning);
  - R3.6 with a broken offer pattern;
  - duplicate numbers in one series. Remove the `exclude_id` parameter if it is still unused.
  - Browser (`tests/web/test_invoice_date_order_ui.py`): the confirm uses the body fields, a number with spaces
    (pattern `RE {year} {n:04d}`) works, and a side `after` 409 shows the toast.

## W. Step buttons instead of the status select (maintainer, 2026-11-30)

The *Set status…* select disappears from the invoice editor and the order-confirmation editor. Each process gets two
step buttons, **Back** (left) and **Next** (right, primary), and a separate **Cancel**. Offers keep their select
(accepted/rejected is a decision, not a step). Labels name the target step. A button that has no step in the current
state is not shown.

**Invoice**

| Status | Back | Next | Cancel |
|---|---|---|---|
| draft (no number) | – | *Finalize & number* (existing) | – (*Delete draft* stays) |
| final (not sent) | – | **Mark as sent** | yes |
| sent | **← Back to not sent…** (boss only; the existing reopen with reason) | **Mark as paid** | yes |
| paid | **← Mark unpaid** (PUT `sent`, clears `paid_date`) | – | – |
| cancelled | **← Back to not sent…** (boss only; reopen) | – | – |

- **Mark as paid:** a small form with *Paid on* (date, default today, required), then PUT `status: "paid"` and
  `paid_date`.
- **Mark unpaid:** asks a confirm(), then PUTs `status: "sent"` and `paid_date: null`.
- **Cancel:** a `danger` button. Its confirm reads: `Cancel invoice <number>? It keeps its number; the PDF is stamped
  STORNIERT.` Yes → PUT `status: "cancelled"`. A paid invoice cannot be cancelled from the UI; it must be marked unpaid
  first.

**Order confirmation**

| Status | Back | Next | Cancel |
|---|---|---|---|
| draft | – | *Finalize & number* | – (*Delete draft*) |
| final | – | **Mark as sent** | yes |
| sent | – | – | yes |
| cancelled | **← Undo cancel** (PUT `sent`; the server's R1.3 rules decide) | – | – |

- The server is unchanged; all transitions already exist. Errors show as toasts.
- Write actions go into `WRITE_ACTIONS`, e.g. `docMarkPaid`, `docMarkUnpaid`, `docCancel` and `docUndoCancel`.
- The banner texts stay.
- **Tests:**
  - `tests/web/test_invoice_steps_ui.py`: every row of both tables, the buttons shown, the result and the hidden
    select;
  - update browser tests and the random user journeys that used `[data-change="docStatus"]` on invoices or order
    confirmations.

## E. Work packages

| WP | Agent | Files | Content |
|---|---|---|---|
| P1 PDF | implementer | `permita38/core/pdf.py`, `permita38/core/documents.py`, `tests/backend/test_pdf_logo.py`, `tests/backend/test_invoice_stamp.py` | A1, A2, A4, B4 and its PDF tests |
| P2 backend | implementer | `permita38/core/models.py`, `permita38/core/service/sales.py`, `permita38/core/service/records.py`, `permita38/api/routers/sales.py`, `tests/backend/test_invoice_final.py`, `api/openapi.json` | B1, B5 backend (transitions, reopen) |
| P3 money sites | implementer (after P2) | `permita38/core/calc.py`, `permita38/core/service/procurement.py`, `permita38/core/service/integrity.py`, plus at most 2 more sites found by the grep, `tests/backend/test_invoice_final_money.py` | B2 |
| P4 web | implementer (after P2) | `web/app2.js`, `web/app.js`, `web/style.css`, `tests/web/test_invoice_final_ui.py`, `tests/web/test_project_invoice_ui.py` | B3, F |
| P4d docs | implementer-small | `docs/numbering.md`, `docs/tax-adviser-review.md` | C |
| P5 models | implementer (after P2 and P3) | the three randomized and e2e model files of B5 | B5 models |

CHANGELOG and the integration are done by the architect.
