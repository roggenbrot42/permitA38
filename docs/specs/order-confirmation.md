# Customer order (PO), order confirmation and contract fulfilment

Status: decided (architect, 2026-11-30) after the maintainer's answers. Release **0.4.0-alpha.9**, maintainer's choice,
on top of `docs/specs/alpha9-fixes.md`. Review tier: **Full** (numbering, a new document type, migration, uploads).
Code and test passes run on Sonnet, the logic pass on Opus.

## Goal

The sales sequence becomes:

**Offer → customer order (PO) → order confirmation → contract → invoice(s) → payment → contract fulfilled**

| Step | Today | New |
|---|---|---|
| Offer | numbered document | unchanged |
| PO | not stored | the customer's purchase order: number, date and file, stored **on the offer**, one per offer |
| Order confirmation | missing | its own numbered document (`order_confirmations`), created from the offer, quotes the PO |
| Contract | made by *Accepted → create project* | unchanged; shows the PO number of its offer |
| Invoice | from the offer or from time | carries the PO number (the customer's reference, printed on the PDF) |
| Payment | `paid` | unchanged |
| Fulfilled | contract status `done`, set by hand | `done` is labelled **Fulfilled**. The app *suggests* it when the contract is fully invoiced and every invoice of it is paid. It never closes a contract by itself. |

## 1. Data (migration `NNNN-order_confirmations`, made with `permita38 create-migration order_confirmations`)

### 1.1 PO fields on every document table

- Add three columns to `_DOCUMENT` in `core/repository/schema.py`:
  - `po_number:str`
  - `po_date:str`
  - `po_attachment:str`
- They apply to `offers`, `invoices` and the new `order_confirmations`. The migration `ALTER TABLE ... ADD COLUMN` adds
  them to `offers` and `invoices` in all three dialects.
- Meaning:
  - **On an offer:** the PO received for it.
  - **On an order confirmation:** a copy of the offer's PO.
  - **On an invoice:** a copy of the PO number and date. `po_attachment` stays empty on invoices.
- Bounds:
  - `po_number`: use the same validation primitive as `reference` (stored as typed, no silent trimming; at most its length; a blank value is refused).
  - `po_date`: `v.ISODate`.
  - `po_attachment`: the attachment-id primitive that `attachment` fields use elsewhere.
- Add the fields to the strict `DocumentIn` and to the lenient response model.
- **Guards are triggers, not CHECKs.** `Dialect.guard_sql` generates them from `schema.py` `GUARDS`, and a test
  keeps them equal. That is how `0016-guards`, `0017-reference_guards` and `0018-project_planning` do it, so no table
  rebuild is needed:
  - `po_date` joins `_DATE_COLUMNS` of `offers` and `invoices`, and of the new table (`schema.py` ~595);
  - add an `implies` guard `po_attachment` set ⇒ `po_number` set for the three tables, through the helper used by the
    planning guards (~708);
  - add the new table to the `unique` number guard and the `service_order` guard tuples (~634, ~649);
  - add its references to `_REFERENCES`: `offer_id → offers`, `customer_id → customers`, `project_id → projects`.
- The migration file holds:
  - the `ALTER TABLE ... ADD COLUMN` statements;
  - the `CREATE TABLE` and indexes for `order_confirmations`;
  - the generated trigger SQL for every new guard. Copy it from `guard_sql` output, as 0016–0018 did.
- The migrated SQLite database must equal `schema.py`. The drift test checks this.
- **Invoices:** `po_attachment` on an invoice POST or PUT → 422 `Invoices carry the PO number only.`

### 1.2 New table `order_confirmations`

- `_document_table("order_confirmations")`, with the same columns and indexes as offers.
- Every guard that `schema.py` applies `for t in ("invoices", "offers")` also applies to `order_confirmations`
  (~634, ~649): unique number per table, date formats, amounts, references.
- Reference checks: `offer_id → offers`, `customer_id → customers`, `project_id → projects`.
- **Collection sites.** Each site is assigned to a work package (WP).

| Site | Change | WP |
|---|---|---|
| `core/models.py` ~1826 collection → (model, In-model) map | add `order_confirmations` | OC1 |
| `core/repository/schema.py` table list, `_DATE_COLUMNS`, `_REFERENCES`, guard tuples, all-tables list ~742 | add | OC1 |
| `core/repository/importer.py:63` `NUMBERED` and `:162` project refs | add | OC5a |
| `core/rights.py` ~114 collection → area | `order_confirmations → offers` | OC2 |
| `core/service/numbering.py` `TYPES`, `_NUMBER_COLLECTIONS` | add | OC2 |
| `api/routers/records.py:15` `WARNED` | add | OC3 |
| `core/service/records.py` :156 document handling, :365 project usage count, :424 `_PROJECT_REF_COLLECTIONS` | add | OC3 |
| `core/service/project_customer.py` `PROJECT_CUSTOMER_COLLECTIONS` | add | OC3 |
| `core/service/sanity.py` `CHECKED` and :54 | add (document rules, kind `order_confirmation`) | OC3 |
| `api/deps.py:126` numbering context | add | OC3 |
| `core/service/integrity.py`: `_DOC_COLLS` :238, number checks :305, ref map :136, **`_ATTACHMENT_FIELDS` :670 becomes coll → tuple of fields**, with `po_attachment` for offers and order confirmations | add | OC5a |
| `core/service/transfer/importer.py`: ref map :48, **`ATTACHMENT_COLUMNS` :65** (+ `("offers","po_attachment")`, `("order_confirmations","po_attachment")`), numbering re-seed :520–528 | add | OC5b |
| `core/service/transfer/upgrades.py:19` `_PROJECT_REFS` | add | OC5b |

The export already copies every stored attachment (`transfer/export.py` ~161), so it needs no change. The
round-trip test proves the PO file survives.
- **Not included:** the CSV document importer (`importer/service.py`, `routers/imports.py`, CLI `--type`) and the
  document scan. No import of order confirmations.

### 1.3 Statuses of an order confirmation

`draft` → (finalize) `final` → `sent`, plus `cancelled`. These are the invoice rules of alpha.9 B1/R1 **without**
`paid`, `accepted`, `rejected` and reopen:

- A PUT may set `final` → `sent` / `cancelled`, and `sent` ↔ `cancelled`.
- A PUT may not set `final` from another status, nor `draft` on a numbered document (409).
- `paid`, `accepted` and `rejected` give 422.
- A numbered order confirmation cannot be deleted (409, "cancel it instead"). A draft can be deleted.
- Order confirmations are **not money**. They never count in revenue, VAT, receivables or the planner.

## 2. Numbering

- New document type `order_confirmation` → collection `order_confirmations` in `numbering.TYPES`.
- Settings `order_confirmation_pattern` (default `AB-{year}-{n:04d}`) and `order_confirmation_reset` (default `yearly`)
  in `core/settings.py` defaults and in `effective_settings`. The settings PUT refuses them like the other numbering
  keys, so changes go through `/api/numbering`.
- `numbering_shared` keeps meaning offers + invoices only. Order confirmations always have their own counter.
- `GET /api/numbering/{preview,status,log}?type=order_confirmation` and `PUT /api/numbering` accept the new type.
  The numbering page gets a third tab or select entry, *Order confirmations*.
- Allocation is gapless and happens in the finalize transaction, as for invoices.
- The transfer importer's numbering re-seed (`transfer/importer.py` ~520) includes the new type.

## 3. API

### 3.1 Recording the PO

`POST /api/offers/{id}/order`, body `OrderIn {po_number, po_date, po_attachment?}`. All fields are strict; `po_number`
and `po_date` are required.

- The offer must have a number and a status of `sent` or `accepted`. Otherwise: 409 `Finalize and send the offer
  first.`
- It sets the three fields on the offer and returns the offer (`DocumentResult`).
- Calling it again overwrites the PO. This is refused with 409 while a **numbered, not cancelled** order confirmation
  of this offer exists: `The order confirmation <n> quotes this PO; cancel it first.`
- `po_attachment` must name an existing attachment (uploaded before through `POST /api/attachments`). Unknown → 422.
- Rights: `Needs("offers", "write")`.
- The PDF/photo upload uses the existing upload route. Its type and size rules apply unchanged.
- **Offer status:** recording the PO sets the offer to **`accepted`** when it was `sent`.
  - Why: a customer order means the deal is won, so the offer must leave the planner's tentative pipeline, which only
    counts `sent` offers.
  - It does **not** create the project or contract. That stays the next step (§3.5).

### 3.2 Creating the order confirmation

`POST /api/offers/{id}/to-order-confirmation`, no body. Rights: `Needs("offers", "write")`.

- Requires a PO on the offer. Otherwise: 409 `Record the customer's order (PO) first.`
- Refused with 409 when the offer already has an order confirmation that is not cancelled:
  `The order confirmation <n or "draft"> already exists.`
- Creates a **draft** in `order_confirmations` with:
  - copied from the offer: `customer_id`, `project_id`, `lines`, `template_id`, `vat_rate`, `language`, `title`,
    `reference`, `po_number`, `po_date`, `po_attachment`;
  - `offer_id = id` and `date = today`;
  - `service_from` / `service_to` from the offer's `plan.start` / `plan.end` when set.
- It runs through `prepare_document` like the other documents, and the same project/customer checks as
  `offer_to_invoice` apply.

### 3.3 Order confirmation records

- Generic record routes `/api/order_confirmations` (list, get, PUT, DELETE), with rights area **offers**. Rights map
  `order_confirmations → offers`; no new area.
- `POST /api/order-confirmations/{id}/finalize`: the number plus `draft → final`, as for invoices.
- `GET /api/order-confirmations/{id}/pdf`.
- **Exact paths.** The record router is registered with the prefix `/{coll}`, so the collection name keeps its
  underscore everywhere:
  - `/api/order_confirmations`;
  - `/api/order_confirmations/{rid}`;
  - `POST /api/order_confirmations/{rid}/finalize`;
  - `GET /api/order_confirmations/{rid}/pdf`.

### 3.7 Reading the PO (OCR prefill; maintainer, 2026-11-30)

When a PO file is chosen in *Record order (PO)…*, the app reads it locally and **prefills** the PO number and date.
The user checks the fields and saves. Nothing is stored by the read itself.

- `POST /api/offers/{id}/order/read`, body `{po_attachment}`. Rights: `Needs("offers", "write")`. The attachment is
  uploaded before, as in 3.1.
- Response `PoReadOut`:
  - `{po_number: str|null, po_date: str|null, total_net: str|null, total_gross: str|null,`
    `customer_matches: bool|null, total_matches: bool|null, ocr: bool, notes: [str]}`;
  - money as decimal strings;
  - `notes` hold short reasons, e.g. `No order number found`, `Total 1,190.00 differs from the offer (1,309.00)`,
    `Text recognition is not installed; only PDFs with text can be read`.
- **Reading:** the same local pipeline as the old-document scan:
  - `core/receipts/runner.read_file`: PDF text first, OCR (Tesseract) for photos and scanned PDFs when it is
    installed, in the worker subprocess with its time and size limits;
  - the same upload checks (`check_upload`);
  - no network.
- **Rules:** a new module `core/receipts/porules.py` takes the extracted words and lines, like `docrules`.
  - **PO number:** the value after a label (case-insensitive, `:`/`.`/`#`/`No.` optional): `Bestellnummer`,
    `Bestell-Nr`, `Bestellung`, `Bestell Nr`, `PO`, `PO number`, `P.O.`, `Purchase order`, `Order no`,
    `Order number`, `Auftragsnummer`, `Auftrags-Nr`. The value is 1–60 characters of letters, digits and `-/._`.
    - Our own offer number is never taken as the PO number, even when it appears in the text. The customer usually
      quotes it.
    - When there are several candidates, the first after a label wins, and a note lists the others.
  - **Date:** after `Bestelldatum`, `Datum`, `Order date`, `Date`. German (`31.03.2026`, `31. März 2026`) and ISO
    forms. Reuse the date parsing of `docrules` / `textrules`.
  - **Totals:** reuse the total detection of `docrules`. `total_matches` compares with the offer's net or gross
    (exact to the cent); null when no total is found.
  - **Customer:** `customer_matches` is true when the offer customer's name or VAT id appears in the text, false when
    another company of the customer list appears, null otherwise.
- **Failure** (unreadable file, timeout): 200 with all fields null and a note. It never returns 500, and the user
  types the values.
- **Web:** on choosing the file, upload it, call `read`, and fill the empty fields.
  - A small `detected – please check` hint sits next to filled fields.
  - The notes show under the form; a `total_matches: false` or `customer_matches: false` note in `warn` style.
  - Fields the user already typed are never overwritten.
- **Tests** (`tests/backend/test_po_read.py`):
  - fake POs rendered with the project's own PDF writer (`core/pdf.Pdf`), in German and English layouts: number,
    date and total found; own offer number ignored; total mismatch noted; a customer mismatch;
  - a text-less PDF without OCR gives a note and null fields;
  - a non-image upload is refused by `check_upload`.
  - The OCR path is mocked at `runner.read_file`, as the receipt-scan tests do.

### 3.4 PO number on invoices

- `offer_to_invoice` copies `po_number` and `po_date` from the offer.
- `invoice_from_time` copies them when the project has an `offer_id` whose offer has a PO.
- They stay editable on the invoice (PUT).

### 3.5 Contract from the offer

- The existing `POST /api/offers/{id}/accept` (project + contract) now works on a `sent` **or** `accepted` offer.
  - It refuses with 409 when a contract with this `offer_id` already exists:
    `The contract for this offer already exists.` Today a second accept would create a second project.
  - Without a PO it works as before, so the PO stays optional for that path.
- The web label becomes **Create contract & project**. The button is shown while no contract with this `offer_id`
  exists.

### 3.6 Contract fulfilment suggestion

`GET /api/contracts/closing` → `{<contract id>: {value, invoiced, open, all_paid, ready}}` for every contract with
status `confirmed`. Rights: `Needs("contracts")`.

- **value** and **invoiced** use the planner Overview's attribution (`planner/load.py _invoiced`): the invoices of
  the contract's project whose date lies in the contract period, minus draft and cancelled. Money is decimal strings
  with two places.
  - The closing service builds the `Item`s itself, for **every** confirmed contract, and calls `_invoiced` directly.
  - It does **not** use `load()`. `load()` drops contracts of `CLOSED_PROJECT` projects and applies the weeks horizon.
  - value = hours × rate:
    - `total_hours` contracts: total_hours × rate;
    - `hours_per_week` contracts: hours_per_week × the number of workdays in the period ÷ 5, through the same helper
      the Overview uses for `value`.
- **open** = value − invoiced.
- **all_paid**: every invoice attributed to the contract has status `paid`. False when there is none.
- **ready**: `open <= 0.00`, at least one attributed invoice exists, and `all_paid` is true.
- A contract without a value (no rate, or no hours) is never `ready`.
- *Fulfilled* is the existing contract PUT with `status: "done"`. There is no new route.

## 4. PDF (`core/documents.py`)

- `render(store, "order_confirmation", doc)`:
  - title `Auftragsbestätigung` / `Order confirmation` (LABELS);
  - the number and date block like an offer;
  - two reference lines under the title:
    - `Ihre Bestellung <po_number> vom <po_date>` / `Your order <po_number> of <po_date>`;
    - `Unser Angebot <offer number> vom <offer date>` / `Our offer <offer number> of <offer date>`, when the offer
      exists;
  - `service_from`–`service_to` as *Leistungszeitraum* / *Service period* when set;
  - the lines and totals like the offer.
  - The template intro is `intro_order_confirmation`. Its default is `Vielen Dank für Ihren Auftrag. Wir bestätigen
    ihn zu folgenden Bedingungen:` / `Thank you for your order. We confirm it on the following terms:`. Add
    `intro_order_confirmation` and `outro_order_confirmation` to the template models (In + response, same bounds as
    `intro_offer`).
- Invoice and offer PDFs print `Ihre Bestellung <po_number> vom <po_date>` under the title when `po_number` is set.
  On an offer this only happens once a PO is recorded, which is harmless.
- A draft order confirmation is marked `ENTWURF` / `DRAFT` like the other drafts. A cancelled one gets the alpha.9
  cancelled stamp with `L["cancelled_note_oc"]` = `Diese Auftragsbestätigung wurde storniert.` / `This order
  confirmation was cancelled.`

## 5. Web

- **Sales:**
  - a third list, **Order confirmations** (`#/sales/order_confirmations`), next to Offers and Invoices, with number,
    customer, date, PO number and status pill (draft / not sent / sent / cancelled);
  - the editor is the existing document editor with `coll = order_confirmations`, and behaves like the invoice editor
    of alpha.9 (finalize → *not sent* banner, *Mark as sent*, status select *Cancelled*);
  - no *Paid*, no reopen, no *Invoice from time*.
- **Offer editor:**
  - **Record order (PO)…** (`data-a="docRecordPo"`), shown when the offer is numbered and sent or accepted. A form
    with PO number, PO date and an optional file. The file is uploaded first through the attachments upload, then
    `POST offers/{id}/order` is called.
  - With a PO recorded, a line shows `Customer order <po_number> of <date>` and a link to the file.
  - **→ Order confirmation** (`data-a="docToOc"`), shown when a PO exists and no non-cancelled order confirmation
    exists. It creates the draft and opens it.
  - A **progress strip** at the top of a numbered offer: `Offer ✓ → PO → Order confirmation → Contract → Invoices →
    Paid → Fulfilled`.
    - A step is ✓ when it is done (PO recorded; an order confirmation sent; a contract with this `offer_id`; at least
      one non-draft invoice with this `offer_id`, or of the contract's project; all those paid; contract `done`).
    - The current step is highlighted. Every done step links to its record.
- **Contract lists** (Planning → Contracts and the project page):
  - the pill shows **Fulfilled** for `done`;
  - a confirmed contract with `ready` from `GET /api/contracts/closing` shows the pill **Ready to close** and a button
    **Mark fulfilled** (`data-a="contractFulfil"`, PUT `status: "done"`, after a confirm()). It is shown only with
    contracts write rights.
  - The contract dialog shows the PO number of its offer, read-only.
- New actions are added to `WRITE_ACTIONS`.

## 6. Tests

- **Backend** `tests/backend/test_order_confirmation.py`:
  - **PO route:** rights, 409s, overwrite, attachment existence.
  - **to-order-confirmation:** fields copied, the 409s.
  - **finalize:** numbering `AB-2026-0001`; its own counter even with `numbering_shared`.
  - **Transitions:** 1.3.
  - **Delete:** the rules.
  - **No money:** revenue, VAT and receivables are unchanged by order confirmations.
  - **PO copied to invoices:** both paths.
  - **Closing:** oracle. A contract of 40 h × 100.00 = 4,000.00 value with invoices 2,500.00 (paid) + 1,500.00 (sent)
    gives open 0.00, all_paid false, ready false. After the second is paid, ready is true. A contract with an invoice
    outside its period is not counted.
- **PDF:** title, PO and offer reference lines (de/en), the PO line on invoices, the draft mark, the cancelled stamp.
- **Migration:**
  - the chain/drift tests pass;
  - an alpha.8 database upgrades;
  - `check-db` stays clean on demo data.
- **Transfer:** export/restore round-trip with an order confirmation and a PO attachment.
- **Browser** `tests/web/test_order_confirmation_ui.py`: record PO with a file → → Order confirmation → finalize →
  Mark as sent → the progress strip shows the steps → accept → invoice → paid → *Ready to close* → *Mark fulfilled* →
  *Fulfilled*.
- **Randomized models:** the stateful machine and `tests/web/e2e_random/test_api_random.py` know the new collection,
  the PO route, to-order-confirmation, finalize and the transitions. The user journeys get one optional
  order-confirmation step.

## R1. Decisions after review round 1 (architect, 2026-11-30)

- **R1.1 Accept links the offer to the project.**
  - `_accept_offer` sets `offer.project_id` to the project it creates or extends, and saves the offer.
  - `offer_to_invoice` and `to-order-confirmation` use that project.
  - The main path offer → contract → invoice → paid → ready must work end to end (test).
- **R1.2 Accept guard.**
  - `POST /offers/{id}/accept` needs a numbered offer with status `sent` or `accepted`; otherwise 409
    `Finalize and send the offer first.`
  - It is refused with 409 when a contract **or a project** with this `offer_id` exists: `The contract or project for
    this offer already exists.`
  - The web shows *Create contract & project* only when neither exists.
- **R1.3 One live order confirmation per offer, everywhere.** A live order confirmation is one that is not cancelled.
  - `offer_id` of an order confirmation cannot change on PUT (422).
  - A generic POST of an order confirmation whose `offer_id` already has a live one gives 409, the same as
    `to-order-confirmation`.
  - PUT `cancelled` → `sent` is refused with 409 while another live order confirmation exists for the offer, or while
    the offer's PO differs from the one the order confirmation quotes.
- **R1.4 The PO is owned by `/order`.**
  - An offer PUT keeps the stored `po_number`, `po_date` and `po_attachment`, as the import fields are kept. Changes
    go through `POST /offers/{id}/order` only.
  - `/order` is refused (409) while **any** live order confirmation of the offer exists, a draft included:
    `The order confirmation <n or "draft"> quotes this PO; cancel or delete it first.`
  - `po_attachment` on an order-confirmation PUT/POST must exist (`attachment_path`), else 422.
- **R1.5 Closing attribution and rights.**
  - An invoice counts for contract C when one of these holds:
    - (a) it names C's offer: `invoice.offer_id == C.offer_id`, with both set;
    - (b) failing that, it is on C's project, and its `service_to` (else its `date`) lies in `[C.start, C.end + 60
      days]`. The earliest-ending such contract wins, as before.
  - The 60-day grace covers the final invoice made after the work ended.
  - `all_paid` and `ready` use exactly these invoices.
  - The offer page's progress strip takes *Invoices* and *Paid* from `GET /contracts/closing` for the offer's
    contract, so strip and closing never disagree. Without a contract, both stay open.
  - The route needs `contracts` read **and** `invoices` read (403 otherwise). The web calls it only with both rights.
- **R1.6 PO read and file rights.**
  - `/order/read` needs `offers` write **and** `attachments` read.
  - The web hides the PO file link and the file field without `attachments` rights. The read needs read rights, the
    upload write rights.
  - The file picker accepts what the server accepts: PDF, PNG, JPEG.
  - `customer_matches`: names match on word boundaries, case-insensitively. A candidate name must have at least 5
    characters and must not be contained in our own company name.
- **R1.7 Time invoices' PO.** The PO is copied only when it is unambiguous: exactly one offer that is accepted and has
  a PO is linked to the project (through `project.offer_id` or a contract's `offer_id`). Otherwise there is no PO.
- **R1.8 Numbering patterns must differ.** `PUT /api/numbering` refuses (400) a pattern equal to the pattern of
  another document type: `Invoices, offers and order confirmations need different patterns.` `check()` reports it as
  well.
- **R1.9 One length for the PO number.** `OrderIn.po_number` uses the same primitive as `DocumentIn.po_number`
  (`v.Short`).
- **R1.10 Tests** for every point above, through the API, with the hand numbers of the logic review:
  - the main path reaches ready;
  - cancelled → sent with two OCs is refused;
  - a PO change with a draft OC is refused;
  - a second accept of a planless offer is refused;
  - an invoice dated 30 days after the end counts, one 61 days after does not;
  - the closing route without `invoices` read gives 403.

## R2. Decisions after the re-review of R1 (architect, 2026-11-30)

- **R2.1** `_accept_offer` also sets `project_id` on the offer's live order confirmation when that confirmation has
  none. Sequence: an order confirmation made before accept.
- **R2.2** Closing rule (b), project and date, applies only to invoices **without** `offer_id`. An invoice that names
  an offer counts only for a contract of that offer (rule (a)). If that offer has no contract, it counts for no
  contract. This replaces "failing that" in R1.5.
- **R2.3 Accept button in the web.** It shows only for a numbered offer that meets one of these:
  - status `sent`;
  - status `accepted` with no contract or project carrying its `offer_id`, and either no `project_id` of its own or a
    plan with a start date. An offer made for an existing project still needs its contract created; a planless offer
    whose project is already linked has nothing left to create.
  A rejected or draft offer never shows it.
- **R2.4** An order confirmation's `po_number`, `po_date` and `po_attachment` are copied from the offer and cannot be
  changed by a PUT. They are kept like the offer's (R1.4). A generic POST of an order confirmation takes them from its
  offer, not from the client.
- **R2.5** The generic order-confirmation POST runs check and save in one `store.transaction()`, like
  `to-order-confirmation`.
- **R2.6** `check()` reports a stored duplicate pattern as a warning `pattern_clash` on every call; it does not
  refuse. The shared-numbering exemption for invoices and offers is confirmed: with `numbering_shared` they count one
  sequence, so the same pattern is legitimate.
- **R2.7** The time-invoice PO (R1.7) also counts offers linked through `offer.project_id`.
- **R2.8 Tests:**
  - the main path test continues to `GET /contracts/closing` → ready;
  - an order confirmation made before accept gets the project;
  - an invoice of a planless second offer on the same project does not count for the first offer's contract;
  - an OC PUT cannot change the PO;
  - a stored duplicate pattern warning.

## 7. Work packages (in order; one implementer each, Sonnet)

| WP | Needs | Files |
|---|---|---|
| OC1 schema | – | `core/repository/schema.py`, the three new `core/schema/migrations/<dialect>/NNNN-order_confirmations.sql`, `core/models.py`, `tests/backend/test_order_confirmation_schema.py` |
| OC2 numbering + rights | OC1 | `core/service/numbering.py`, `core/settings.py`, `core/rights.py`, `api/routers/numbering.py`, `tests/backend/test_rbac.py`, `tests/backend/test_order_confirmation_numbering.py` |
| OC3 services + routes | OC2, after alpha.9 R1 merged | `core/service/sales.py`, `core/service/records.py`, `api/routers/sales.py`, `api/routers/records.py`, `tests/backend/test_order_confirmation.py`, `api/openapi.json` |
| OC3b small sites | OC3 | `core/service/project_customer.py`, `core/service/sanity.py`, `api/deps.py`, `tests/backend/test_order_confirmation_sites.py` |
| OC4 PDF | OC1 | `core/documents.py`, `tests/backend/test_order_confirmation_pdf.py` (template model fields belong to OC1) |
| OC5a integrity + repo importer | OC1, after alpha.9 G/R1 merged | `core/service/integrity.py`, `core/repository/importer.py`, `tests/backend/test_order_confirmation_integrity.py` |
| OC5b transfer | OC1 | `core/service/transfer/importer.py`, `core/service/transfer/upgrades.py`, `tests/backend/test_order_confirmation_transfer.py` |
| OC6 closing | – | `core/service/planner/load.py` (or a new `core/service/contract_closing.py`), the contracts router, `tests/backend/test_contract_closing.py` |
| OC9 PO read | OC1 | `core/receipts/porules.py`, `core/service/po_read.py`, `api/routers/po_read.py` (+ registration in `api/server.py`), `tests/backend/test_po_read.py`, `tests/backend/test_rbac.py`, `api/openapi.json` |
| OC7 web | OC3, OC6, OC9 | `web/app2.js`, `web/app.js`, `web/numbering.js`, `web/style.css`, `tests/web/test_order_confirmation_ui.py` |
| OC8 models | OC3 | `tests/backend/randomized/test_api_stateful.py`, `tests/web/e2e_random/test_api_random.py`, `tests/web/e2e_random/test_user_journeys_random.py` |

## 8. Impact on 0.5.0-alpha.1 (#196)

- The new migration becomes part of main's chain. #196 rebases the `requires` of its first migration onto it, as
  AGENTS.md says.
- Order confirmations are not posted to the journal.
- The invoice `po_number` maps to the DATEV/e-invoice buyer reference later (BT-13). Recorded in #216.
- "All paid" in §3.6 becomes derived from payments in 0.5 (`open_amount` ≤ 0), not from status `paid`. Recorded in
  #216.
