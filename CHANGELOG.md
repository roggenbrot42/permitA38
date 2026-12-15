# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

VAT and accounting. permitA38 now keeps your books: every invoice, payment, credit note, expense and trip produces
balanced, unchangeable journal entries on SKR03 or SKR04 accounts, and the VAT advance return (UStVA), the ZM, the EÜR
or the balance sheet and a DATEV export are derived from that journal. Corrections are counter-entries, months can be
locked (GoBD), and an invoice is now issued (frozen and booked) at *Mark as sent*, not at finalize. The tax rules are
**not yet confirmed by a tax adviser**; the app says so in a banner. Adds the migrations `0020-accounting_journal`,
`0021-accounting_documents`, `0022-accounting_row_state` and `0023-year_closing_hash`. Guide: `docs/accounting.md`.

**Upgrade note:** the four migrations above change the database. Once the data folder is upgraded, an alpha.9 binary
(or older) cannot open it any more. Back up the data folder first (`permita38 backup`) and do not go back. Accounting
stays off until the boss sets it up (Accounting page, or `permita38 accounting init`); until then nothing is booked,
but issued invoices are already frozen and payments and credit notes are recorded, and they are booked when you set
accounting up. Invoices and expenses already in the data folder are backfilled at that point and anything doubtful
goes to a review list instead of being guessed. Accounting supports SQLite only for now.

### Breaking
- **Money amounts in API responses are decimal strings** with two to six decimals (`"1190.00"`), no longer JSON
  numbers. Requests accept a decimal string or a number. Quantities, hours, percentages and VAT rates stay numbers.
  Web money inputs accept a comma or a dot as the decimal separator. See `docs/validation.md`. The OpenAPI contract
  changes accordingly.

- **Issued invoices are frozen.** An invoice is issued when you press *Mark as sent*: its totals are fixed in a
  snapshot and it can no longer be edited or deleted (only a few fields such as notes and the payment reference
  change). `status: "cancelled"` on an issued invoice is refused (issue a credit note); `paid` and `paid_date` are
  derived from payments. Invoices that are only finalized stay editable. See `docs/specs/credit-notes-payments.md`.
- **Reopen** (*Back to not sent…*) is refused for a posted invoice, for a credit note, and for an invoice with payments
  or credit notes; use a credit note (storno) instead.

### Added
- **Journal and period locks**: immutable, balanced postings with a hash chain per year (`permita38 check-db` checks
  it); locking a month is final, months lock in order; late documents are booked into the first open month.
- **Charts SKR03 and SKR04 (2026)**, income basis EÜR or accrual (balance sheet), VAT on invoiced (Soll) or received
  (Ist) basis, VAT frequency monthly, quarterly or none, Dauerfristverlängerung, small business (§ 19).
- **VAT return (UStVA)** from the journal per month or quarter: draft, finalize (locks the months), filed, amended
  return, drift list, deadlines with holiday shift, special prepayment, VAT payments and refunds.
- **ZM** (Zusammenfassende Meldung) per quarter for EU B2B services, with CSV for the BZSt portal and corrections.
- **Tax treatments** for sales (standard, small business, EU B2B service) and expenses (standard, no input VAT,
  reverse charge EU service, reverse charge third country), with a service date.
- **Partial payments, refunds and reversals** on invoices; **credit notes** (storno, partial, cash discount) and
  **write-offs** with their own number series (`RK-{year}-{n:04d}`), PDF and automatic reversal of a write-off.
- **Manual journal entries**, reports (journal, ledger, trial balance, EÜR, P&L, balance sheet, open items),
  **year closing** (accrual) and **year end** (EÜR) with the chain anchor.
- **Accounting set-up wizard** (and `permita38 accounting init`) with the review list, the pre-start baseline and
  opening items for invoices and expenses dated before the start, and returns already filed outside the app.
- **DATEV export** (EXTF Buchungsstapel, zip with a report) for the tax adviser; needs consultant and client number
  in Settings.
- **Accounting checks in `permita38 check-db`** (balance, hash chain, issued state) and a warning when the data
  folder looks synced while accounting is on.
- **Data export and restore** include the accounting tables and check the journal chain on restore.
- **Money page from the journal** once accounting is set up; the banner "These figures are not yet confirmed by a tax
  adviser" shows while rules are unconfirmed.
- **Rights**: new areas `accounting` and `vat`; the accountant has full bookkeeping rights, employees none; setting
  up accounting and closing a year are boss only. API tokens read them but never write (`docs/roles.md`).

### Changed
- Tighter input validation for money: booleans and non-decimal strings are refused.
- **Invoices are issued at *Mark as sent*, not at finalize** (#196): finalize assigns the number and posts nothing;
  *Mark as sent* takes the snapshot and the booking. *Mark as paid* on a not-sent invoice sends it first. Paid without
  a date records the payment dated today.
- **Finalized invoices that were not sent block** finalizing a VAT return or ZM, locking a month, the year closing
  or year end, and setting up accounting, for the periods they are dated in (#216); the message lists them.
- Payments, refunds, credit notes and write-offs need a sent invoice.

### Fixed
- Cancelling an invoice that was never sent posts nothing and creates no credit note; it cannot be set to sent or
  paid again without reopening it.

## [0.4.0-alpha.9] - 2026-11-30

The sales process from offer to fulfilled contract: the customer's order (PO) is stored and read from its PDF, a
numbered order confirmation is sent, and a contract shows when it is ready to close. Invoices are finalized as *not
sent* and move along with step buttons; their numbers and dates must rise together. Adds the migration
`0019-order_confirmations`.

**Upgrade note:** once an alpha.9 data folder holds finalized ("not sent") invoices, alpha.8 counts them as revenue
and cannot save them; the order confirmation work adds a database migration, after which alpha.8 cannot open the
data folder at all. Back up before upgrading and do not go back to alpha.8.

### Added
- **Customer order (PO)** (#220): *Record order (PO)…* on a sent offer stores the customer's PO number, date and file
  and marks the offer accepted. The PO PDF or photo is read locally and the number and date are filled in for you to
  check (with a warning when the total or the customer does not match the offer). Invoices from the offer carry the PO
  number and print it.
- **Order confirmation** (#220): a separate numbered document (`AB-2026-0001`, own counter) created from the offer,
  quoting the customer's PO and our offer; draft → finalize → *Mark as sent*, cancel keeps the number. New list under
  Sales and a numbering card for it.
- **Contract fulfilled** (#220): a contract that is fully invoiced and whose invoices are all paid shows *Ready to
  close*; *Mark fulfilled* closes it (the app never closes it on its own). Accepting an offer links it to the project;
  a second contract for the same offer is refused. A progress strip on the offer shows Offer → PO → Order confirmation
  → Contract → Invoices → Paid → Fulfilled.
- **Step buttons**: invoices and order confirmations move with *Back* / *Next* buttons (*Mark as sent*, *Mark as paid*
  with the payment date, *Mark unpaid*, *Back to not sent…*) and a separate *Cancel*, instead of the status menu.
- **Warnings for unsent invoices**: an invoice that is still *not sent* after its VAT month ended (or after the year
  end) is flagged on the invoice list, the Money page and in the editor, and by `permita38 check-db`. Send or cancel
  it before the VAT return or the year-end closing.
- **Invoice a project** (#218): the Projects overview and the project page have an *Invoice* button for a customer
  project with unbilled time; it creates a draft invoice from that project's unbilled, billable time.

### Fixed
- **Finalize no longer means "sent"** (#214): a finalized invoice gets its number and the status *not sent*. It stays
  editable and is not counted as outstanding, overdue, revenue or VAT until you press *Mark as sent*. The boss can take
  an invoice that was marked sent or cancelled but never reached the customer back with *Back to not sent…* (reason
  required, recorded in the numbering history; signed-in session only). Offers are unchanged.
- **Cancelled invoices say so** (#215): the PDF of a cancelled invoice shows *STORNIERT* / *CANCELLED* and "This invoice
  was cancelled." under the title, and the amount is struck through in the invoice list.
- **Logo alignment** (#213): a fully transparent border around a PNG logo is cropped when the PDF is made, and the logo
  is right-aligned with the page margin. Logos that are already stored are fixed without uploading them again.
- **Invoice numbers and dates rise together**: within a number series a later number can never carry an earlier
  invoice date. Finalizing a back-dated draft offers to move its date; date edits that would break the order, or move a
  number out of its year or month, are refused. `permita38 check-db` reports existing out-of-order pairs as warnings.
- Saving an invoice or offer without a status keeps its status (it used to fall back to draft).

## [0.4.0-alpha.8] - 2026-11-27

Bugfix release for alpha.7: company logos on documents, editing custom document templates, and finding the numbering
settings. No database migration: alpha.7 and alpha.8 open the same data folder.

### Fixed
- **Custom document templates** (#206): custom templates looked built-in on the settings page, so *Copy & customise*
  created yet another copy and the dialog had no *Delete*. They can be edited in place and deleted again.
- **Numbering settings** (#207): Settings has a *Document numbering* card (boss only) with the next invoice and offer
  number, the pattern and *Change numbering…*; the draft editor's banner names the next number with a link to change it.
- **Company logo on documents** (#202): a PNG logo was silently left off offers and invoices, and greyscale or CMYK
  JPEGs printed as garbage. PNG, SVG, JPEG, WebP and GIF logos are accepted; transparency is kept in the PDF. The
  browser turns the chosen file into a print-sized PNG (SVG is rasterised at about 500 dpi), and Settings → Bank and
  logo shows the stored logo, a preview of a newly chosen one, and a *Remove logo* button.

### Changed
- Dependency updates in the container image: FastAPI 0.162.2, pydantic 2.14.3, click 8.5.1, pypdfium2 5.15.0,
  typing-inspection 0.4.5.

## [0.4.0-alpha.7] - 2026-11-24

Bugfix release for alpha.6: manual time entry and the Today card layout, business trip bills, the billable flag of
entries moved off an internal project, the side menu on short windows, the desktop build's tax tables, and the nightly
randomized tests. No database migration: alpha.6 and alpha.7 open the same data folder.

### Fixed
- **Manual time entry** (#121): start, stop and duration always agree on the Today card and in the *Add time* dialog.
  Editing start or stop sets the duration, editing the duration sets the stop (or the start when only the stop is
  set), and a value saved with Enter counts as edited. Night work has its own stop date (next day at most, 24 h at
  most); it is stored as before (`end` before `start`).
- **Today card layout** (#122): the time card stays one row on wide screens in both modes; the mode buttons no longer
  jump to a second row when switching to manual entry.
- **Business trip bills** (#109, #110): opening a second trip right after the first could leave the page working on
  the first trip, so *Add bill* preselected the wrong trip. A bill started from a trip now keeps that trip (the select
  is locked), trip names in the select show the period and destination, and bills booked against a planned cost have
  an *Edit bill* button.
- **Side menu** (#102): on short windows the bottom of the menu (My settings, API tokens, Sign out) could not be
  reached; the menu now scrolls on its own.
- **Desktop build** (#111): the tax rule tables were missing from the packaged desktop build; they are bundled now
  and the package smoke test checks every parameterless GET endpoint.
- **Billable flag** (#102): moving an entry from an internal project to no project kept it unbillable.
- **Nightly randomized tests** (#102): the API model knows the 24-hours-per-day limit; the browser journeys select the
  allocation mode and do not wait for a re-render when the open page's link is clicked.

## [0.4.0-alpha.6] - 2026-11-06

Sixth alpha. Highlights: project-centric planning (assignments instead of per-contract assignees, an *Overview*
instead of the forecast), receipt scan and scan of old offers and invoices, a real tax burden estimate with a personal
tax profile and split settings, and database guards plus `permita38 check-db`. Adds the migrations
`0014-receipt_scans`, `0015-document_scans`, `0016-guards`, `0017-reference_guards` and `0018-project_planning`; an
upgraded database can no longer be opened by alpha.5. Back up your data folder before upgrading (the app also does it
automatically). Not for production bookkeeping yet; the tax rules marked *(verify)* in `docs/compliance.md` and
`docs/tax-adviser-review.md` still need your tax adviser.

### Added
- **Scan of old offers and invoices**: upload or drop PDFs or JPEG photos of old offers and invoices on *Offers &
  Invoices*. A clean file is added as an imported document with its original number (old invoices as sent, unpaid);
  anything ambiguous waits under *To check*. Duplicates are refused. See `docs/specs/document-scan.md`.
- **Tax burden estimate**: *Money & Taxes* shows what you currently owe (year to date) and a monthly reserve for
  freelancers, trades and GmbH owners (health and care insurance, pension, pension deductions, child allowance, solidarity
  surcharge, church tax, trade tax, optional employment income). Rates are year-dated tables; values marked *(verify)*
  need your tax adviser. See `docs/tax-profile.md`.
- **Personal tax profile**: new page *My settings -> Tax profile* (boss only). The accountant and API tokens only see
  business figures.
- **Tax adviser checklist**: `docs/tax-adviser-review.md` lists the 26 open questions for your tax adviser.
- **Trip budget**: the trips overview shows one *Budget (actual / estimate)* column including mileage; 15 more planned
  item types, including *gift to a business partner* with the new expense category *Gifts*.
- **Database guards**: the database refuses duplicate invoice and offer numbers, malformed dates, negative amounts and
  reversed periods (HTTP 409 with a code); old data is kept and reported by `permita38 check-db`.
- **Stored data check**: `permita38 check-db` reports stored records that break the rules (types, references,
  numbering, money, state, files); read-only, see `docs/sanity-checks.md`.
- **Receipt scan**: *Upload receipts* (or drag files onto Expenses) reads PDFs, photos and e-invoices (XRechnung, ZUGFeRD)
  locally. A bill whose amounts, VAT and payment add up is booked automatically; anything else waits under *Needs your
  check* with the reasons, a table of the checks and the detected fields marked on the bill. Duplicates are refused.
  Restaurants are booked as Business meals at 70 %, tips as an extra line, foreign VAT rates stay flagged. New fields
  *Bill date*, *Paid on* and *Invoice number* on expenses. See `docs/receipt-scan.md`.
- **OCR on request for Windows**: a boss can download Tesseract from GitHub (size and host shown first, fixed checksum,
  per device, about 59 MB). The package is built by the manual workflow `ocr-tools.yaml` and published as a pre-release
  that never shows as the project's latest release. New route `POST /api/receipts/ocr/install`.
- **Project-centric planning**: people and subcontractors are *assigned* to a project with hours per week or total
  hours (**Assignments (n)** on every project and person of the Overview). The Overview shows per contract and offer
  promised, booked, remaining, covered and shortfall hours, a sentence that explains the arithmetic, value / invoiced /
  open, and *Assign* buttons that propose who has free hours. See `docs/planning.md`.
- **Internal projects**: a project has a kind, *customer* or *internal* (administration, secretary, own tools). Internal
  projects have assignments and an optional hour budget, never a customer, offers, contracts or invoices, and time on
  them is never billable.
- **Work limits for the boss**: *My settings -> Work limits* (info above 10 h a day, warning above 12, maximum 16,
  60 h a week, 48 h average over 24 weeks). Employees are checked against the working time law; nothing is ever refused.
  Saving an employee with more than 48 weekly hours warns.
- **Project time sheet**: a card on the project page shows who booked how many hours per week or month, with billable
  and unbilled hours, a CSV download and a link to each person's week.
- **Today page**: the card *Your projects this week* (planned and booked hours today and this week, hours left) with
  ▶ buttons to start the timer on a project or task, ▶ on today's entries, switching project and task while the timer
  runs, a duration alone for manual time, ✎ Manual while the timer runs, and a question to discard a timer stopped
  under a minute.

### Changed
- **Settings**: the Settings page is split into *Business settings* and *My settings* (profile, calendars, API tokens).
  The five old flat tax fields are removed; `PUT /settings` refuses them (422).
- **Mileage** is a regular row of the trip expenses table; the separate mileage table is gone.
- **Planner**: *Planning -> Forecast* is now *Overview*; contracts and offers no longer name a person, a new contract
  needs a project, and a contract has either hours per week or total hours. Holidays and vacation reduce the assigned
  time, not what a contract promises. Over-assignment is warned, never scaled down.
- **Subcontractors**: accepting an incoming offer books a total assignment of the offer's hours, which you can edit;
  weekly hours skip public holidays and their not-available periods like an employee's, so the planned cost of an
  existing assignment can change when a holiday falls into its period.
- **Plan & vacation**: recomputes with the new verdicts and shows the change of the shortfall per project in the draft.
- **Database**: migration `0018-project_planning` adds the project kind, drops `personal` and `member_ids` and adds
  database guards; an upgraded database cannot be opened by alpha.5. Back up your data folder first.
- **Everyone sees every project**: the project field *Team* is gone; roles still decide which details (rates) are visible.

### Removed
- **Forecast**: the weekly revenue forecast, the *assumed* revenue from free capacity, utilisation, gaps and pools, and
  the day table.
- **Allocate my capacity**: the bootstrap button and `POST /api/allocations/bootstrap`; assign from a shortfall instead.
- **Personal projects**: `personal` became *internal* (or *customer* when a customer was set).
- **Per-contract assignees**: `user_ids` on contracts and offers is ignored and no longer written.
- **Project team**: `member_ids` ("Team") on projects.

### Fixed
- **Manual time entry**: the saved entry shows up (the view jumps to its week), the date field is wide enough and
  future dates are refused.
- **Manual time on Today** now belongs to you: it appears in the timesheet, the Today list, weekly hours and flex-time
  balance. An update without a user keeps the old owner. Entries saved earlier without an owner are not migrated.
- **Invoice from tracked time** bills one customer only (a customer or project is required, else 422), and personal
  projects can no longer be put on offers or invoices.
- **Docker build**: `pydantic` is pinned to a version that matches `pydantic-core`.

### Dependencies
- Updated fastapi, starlette, pydantic-core, anyio, python-multipart, opentelemetry-api, tzdata, playwright and the
  GitHub actions `setup-python` and `docker/login-action`.

## [0.4.0-alpha.5] - 2026-10-27

Fifth alpha. Adds the business trip wizard (a step-by-step trip page with a three-row itinerary and an expenses table
with planned and actual costs), a time tracking row on the Today page, and planner improvements (allocations counted
in utilisation, remedy banners, contracts on the project page, number formatting). A project must now match its
customer, the contract form no longer asks for an assignee list, import and export moved to Settings, and many fixes
are included. Adds migration `0013-trip_item_id`; an upgraded database can no longer be opened by alpha.4. Back up your
data folder before upgrading (the app also does it automatically). Not for production bookkeeping yet; the tax rules
marked *(verify)* in `docs/compliance.md` still need your tax adviser.

### Added
- **Business trip wizard**: a trip opens on a step-by-step page (Plan, Itinerary, Expenses, Review) instead of one big
  dialog. Starting a trip uses a small *New trip* dialog (reason, customer, project, period, start place, destination
  and country). Each step saves with *Back* or *Next*; the stepper links do not save. A stored trip opens on Expenses,
  a new trip on the itinerary.
- **Itinerary**: legs with departure, from, to, country and transport mode (up to 60 per trip). The itinerary is three
  rows for the whole trip (departure, stay, return); *Add stay* adds more places. The statement PDF prints the itinerary.
- **Trip expenses table**: planned items (hotel, train, flight, private car, taxi, other) with an optional expected cost
  and optional `from`, `to` and `date_to`, shown with expected and actual costs, receipt state and *Add bill* per row.
  A bill can be booked against a planned item of its trip. A trip item that still has bills cannot be removed (422
  `Item has bills`); deleting a draft trip unlinks its bills from the trip and the item. Planned costs are planning
  figures only: they are not part of the statement, allowance, VAT or reports.
- **Time tracking on the Today page**: a time card with a default manual row, a project picker (non-archived projects
  only), manual entries with the computed duration, and start and stop of a timer on a project. A money toggle is shown
  for a project with a rate; a hint explains a project without one.
- **Contracts on the project page**: a Contracts card lists the project's contracts (period, hours, rate, status) with
  "+ New contract" (prefilled with the project and its customer) and a hint with the customer's contracts that have no
  project. Needs the contracts right; without write access the list is read-only.
- **Planner remedies**: the "Allocate my capacity" button stays visible while planned time is still not covered, also
  when allocations exist. The "Not covered" banner offers "Allocate further capacity" and an "Allocate" button per
  project; planning warnings about a shortfall or an over-allocation get a short remedy line. The buttons need the
  planning write right.

### Changed
- **Planner**: the timeline no longer has the per-project row of stacked bars (allocated / planned / gap); it was
  unreadable with more than three projects. The week table and the project filter are unchanged.
- **A project must match its customer**: the project pickers on offers, invoices, contracts and trips list only the
  chosen customer's projects (and projects without a customer), and the API refuses a mismatch with 422 (`Project belongs
  to another customer`). A contract without a customer takes its project's customer, and accepting an offer into a
  project of another customer is refused. Checked on offers, invoices, contracts and trips, and on the conversions
  (offer to invoice, accepting an offer that creates a contract, invoice from time). Not checked: incoming offers,
  allocations, contracts saved from a plan and bulk import. An offer that already has a project of another customer
  (legacy data) must be corrected first (edit the offer so customer and project match) before it can be accepted (when
  the offer has a plan) or converted; other edits of such a record are still allowed.
- **Contract form without assignees**: the contract form no longer asks who works on a contract; a contract records only
  what is owed to the customer. Existing assignments are kept; the planner's use of them is changed separately
  (`docs/specs/project-capacity.md`).
- **Import and export in Settings**: the "Import" and "Export" links (boss only) moved from the suppliers page to
  Settings, under "Data & sync": "Data export and import" and "Import documents from another tool".
- **Database migration `0013-trip_item_id`**: adds `expenses.trip_item_id`, which links a bill to a planned trip item.
  An upgraded database can no longer be opened by alpha.4. Back up your data folder before upgrading; the app also
  backs up automatically.

### Fixed
- **Planner utilisation counts the allocations.** The "Utilisation" of a week (and of each project) was committed hours
  over capacity and ignored the allocations, so an over-allocated person never showed more than 100 %. Utilisation is
  now the larger of committed and allocated hours per day and project. The week table has a new "Allocated" column
  (red above the capacity) and the API rows a new `allocated` field. Without allocations the numbers are unchanged.
  Weeks with allocations can show a higher utilisation and a `tight` or `over` status that they did not show before.
- **Planner numbers use the app's number format**: hours in the contract rows and tooltips were shown with a decimal
  point (12.5 h) while the rest of the planner used the decimal comma; all planner numbers now show 12,5 h.
- Planner: "Earliest start for an offer" skips vacation, sick and other absence days and public holidays of the
  assignee (a weekend start moves to the next workday), and counts a vacation drafted in the planner that is not yet
  applied. The result shows the weekday.
- **Business trips failed with a server error in the installed packages** (Windows/Linux bundle and wheel): the rate
  tables and the checklist were not included. Creating or previewing a trip works again; a test now checks that every
  data file of the package is declared, and the smoke test previews a trip.
- A draft offer or invoice can be deleted again: the document editor has a "Delete draft" button (numbered documents
  still cannot be deleted).
- The randomized API suite no longer fails when a run crosses midnight: the model accepts the server's date stamp on the
  day before or after the call.
- Browser test suite (test-only): the supplier list test waits for the reset list before typing into the search box
  (it failed intermittently in CI), and the monkey e2e walk closes the dialogs that have their own Cancel/Close button
  (Allocations, two-factor) instead of getting stuck in them.

## [0.4.0-alpha.4] - 2026-10-26

Fourth alpha. Adds the planner per project (each project gets its own ring-fenced share of your capacity, with
allocations and an "Allocate my capacity" bootstrap), suppliers and subcontractors (supplier master data, incoming
offers you accept or unaccept, external allocations in the planner, forecast and team timeline, a commitments report,
and adoption of vendors from expenses). Adds migrations `0011-allocations` and `0012-suppliers`; an upgraded database
can no longer be opened by alpha.3. Back up your data folder before upgrading (the app also does it automatically).
Not for production bookkeeping yet; the tax rules marked *(verify)* in `docs/compliance.md` still need your tax adviser.

### Added
- **Planner per project**: the planner shows the capacity of each person split into ring-fenced shares per project,
  with allocations (planned hours per project and week), per-day over-allocation warnings, a project filter and a
  week detail in the forecast. "Allocate my capacity" bootstraps the allocations from your working time, with a
  preview before anything is saved. Hours are spread over the available days of each allocation.
- **Suppliers**: a supplier master data list, detail page and form, visible to the roles allowed by the rights table
  (`docs/roles.md`).
- **Incoming offers from subcontractors**: offers can be accepted and unaccepted again; accepting shows a warning
  when the first week has no demand. Offers follow a status workflow.
- **External allocations**: subcontractor time is allocated to projects like employee time and shows in the planner,
  the forecast (external capacity, gap, cost and a subcontractor toggle) and the team timeline. Allocations can be
  cancelled from the allocations dialog; planned, invoiced and open net figures are shown per allocation.
- **Commitments**: a block on the offers and a commitments report of what is committed to subcontractors; an expense
  that overruns its commitment shows a warning.
- **Vendor adoption**: expenses can be linked to a supplier, and suppliers can be suggested and adopted from existing
  expenses.

### Changed
- Team timeline and planner show subcontractor windows and cancelled subcontractor allocations up to the day before
  the cancellation.

### Fixed
- Business trips: finalizing a trip with open checklist lines now asks first and sends one request (no refused `PUT`
  with a `409` in the console); a new trip is saved as a draft before it is finalized.
- Business trips: the cost centre choice "Charge to the customer or project" is kept when you pick the project
  afterwards and is stored as soon as a customer or project is chosen.
- The import and numbering pages no longer fail with a script error for a user who is not the boss (the helper that
  shows the "only available to the boss" message was missing).
- Offers: saving keeps only the client fields, and accept, unaccept and status actions run in one transaction; a
  damaged offer line is refused instead of being stored.
- Vendor adoption keeps the chosen supplier and name, skips refused expenses and keeps the dialog focus and result.
- Accept and adoption dialogs close with Escape like their Close buttons.
- Planner: the simulate fields are sent only when used, so older servers keep working.

## [0.4.0-alpha.3] - 2026-10-25

Third alpha. Adds business trips (page, allowance, mileage, statement), the team timeline (page and API), personal
API tokens with an audit log (`docs/api-tokens.md`), the data export and import page (`docs/data-export.md`), and fixes
to the planner, the bill preview and request validation. Requires Python 3.12 or newer. Back up your data folder before
upgrading (the app also does it automatically); the schema changes with the migrations `0009-trips` and
`0010-api_tokens`, and an upgraded database can no longer be opened by alpha.2. Not for production bookkeeping yet; the
tax rules marked *(verify)* in `docs/compliance.md` still need your tax adviser.

Known limitations:
- Business trips: only the 2026 rate table exists, and in it every country except Germany is a **placeholder** (nine
  countries, not the BMF figures). A country that is not in the table is calculated with the Luxembourg row and the
  trip shows a note. A trip with a day in a year other than 2026 is refused with "No rate table for year ...". Do not
  use trips abroad for real statements yet.
- The export is a copy for moving or safekeeping, not a legally compliant archive (GoBD). Calendar links, secrets,
  API tokens and the audit log are not exported: reconnect the calendars after an import. An import needs an empty
  instance.

### Fixed
- Request bodies: every write route now validates its body with the strict models and hard limits; a note with an
  invalid character (timer note) no longer causes a server error (`500`).
- Documents: a customer or project rate that reprices a new draft no longer drops the quantities you already typed.
- Planner: a job with a total number of hours was spread over all workdays of its period, including vacation and
  holidays, so the week before a vacation looked overloaded although the work fitted before it. The hours are now
  spread over the available days (workdays that are neither a holiday nor time off); `docs/planning.md` has the rule.
- Bill preview: a PDF or image that the browser downloads or shows blank now has a visible "Not showing? Open or download the bill" line.
### Added
- **Team timeline page** (`#/timeline`): who is away and who has contracts, shown at the level the boss sets for the
  role; read-only. The API is described below.
- **Data export and import page** (Settings > Data export and import, boss only): download a full archive or customers and
  suppliers only, check an archive and import it into an empty instance with an explicit confirmation
  (`docs/contracts/data-export.md`).
- **API tokens in the web UI** (`#/tokens`, and a card on the Settings page for the boss): list with status and last use,
  create dialog that shows the token exactly once (copy button, "I have saved it" before closing), revoke, revoke all,
  activity log per token, boss view of all users. Needs the API token routes of `docs/contracts/api-tokens.md`.
- **API tokens (backend)**: signed-in users create personal tokens (`POST /api/tokens`; the secret is shown once and
  only its SHA-256 is stored) and use them as `Authorization: Bearer pat_...`. A token has the rights of its owner,
  optionally read-only, expires after 1-365 days (default 90), can be revoked at once, and at most 20 are active per
  user. Token routes: `GET /api/tokens`, `POST /api/tokens/{id}/revoke`, `POST /api/tokens/revoke-all`,
  `GET /api/tokens/{id}/audit`. A token can never manage tokens, passwords, two-factor authentication or users, and
  can not write settings. Every request made with a token is logged (method, route template, status; 365 days).
  Invalid tokens are throttled per client IP; `429` answers (login too) now carry `Retry-After`. Migration
  `0010-api_tokens`. See `docs/contracts/api-tokens.md`.
- **Team timeline API** (`GET /api/team/timeline`): who is away and when, public holidays and contracts for a window of
  at most 365 days. What a viewer gets depends on a level per role that the boss sets with
  `team_timeline_visibility` in the settings (`off`, `away`, `time-off`, `full`; defaults: employee `away`, accountant
  `off`). Hidden details are removed on the server. New permission area `team_timeline`. See
  `docs/contracts/team-timeline.md` and `docs/roles.md`.
- **Business trips** (page `#/trips`: trip dialog with a row per day and meal flags, checklist, link bills via the new
  *Trip* field in the bill dialog, finalise, trip statement; migration `0009-trips`). The backend computes trips with destinations per day, meal allowance (*Verpflegungsmehraufwand*) with
  reductions for provided meals, the three-month limit, mileage at 0,30 € per km, linked bills, a checklist, and a
  printable trip statement (`/api/trips`). Figures are computed by the server and frozen when a trip is finalised.
  Allowance and mileage appear in the finance report as deductible lines. Tax rules marked *(verify)* in
  `docs/compliance.md`. New rights area `trips`.

## [0.4.0-alpha.2] - 2026-10-23

Second alpha. Adds roles, sanity warnings, calendars, document numbering and import, itemised expenses with a bill
preview, the planner, and migration identifiers. Back up your data folder before upgrading (the app also does it
automatically); an alpha.1 database is upgraded in place and can no longer be opened by alpha.1. Not for production
bookkeeping yet; the tax rules marked *(verify)* in `docs/compliance.md` still need your tax adviser.

### Added
- **Document numbering with sequences**: per-type counters for invoices and offers, patterns with `{year}`, `{yy}`,
  `{month}`, `{n}` / `{n:05d}`, reset scope never / yearly / monthly, optional shared sequence, adjustable next
  number with a preview, safety warnings (backwards, gap, duplicate, unsortable) that need confirmation, and an audit
  log (`/api/numbering`). Numbers are allocated atomically in the finalize transaction. See `docs/numbering.md`.
- **Import of existing documents**: invoices, offers, customers and expenses from CSV, XLSX or permitA38 JSON, with
  detected columns (German and English), totals checked to the cent, customer matching, duplicate handling, original
  PDFs attached by number, dry run, all-or-nothing runs and undo (`permita38 import-documents`,
  `/api/import/*`). See `docs/import.md`.
- **Adoption guide** `docs/adopting.md`: what to change when you start using permitA38.
- **Roles and rights** (`docs/roles.md`): the roles `boss`, `employee` (formerly `member`, behaviour unchanged) and
  `accountant` (read access to customers, projects, time, contracts, offers, invoices, finance and settings; can
  enter expenses and upload bills). A per-area permission matrix (`permita38/core/rights.py`) is enforced on every
  API route; the web app hides what a role cannot use. The user record and `/api/bootstrap` carry the resulting
  `permissions`. Migration `0006-roles` renames `member` to `employee`; `member` is still accepted
  as input. `permitA38 create-user --role` accepts `employee` and `accountant`.
- **Sanity-check layer** (`docs/sanity-checks.md`): advisory plausibility warnings (`sanity_warnings`, never stored,
  never blocking) for invoice/offer/expense dates, totals, VAT, duplicates and outliers; USt-IdNr (with check digit),
  Steuernummer, IBAN and BIC format checks for customers and settings; working-time warnings (ArbZG breaks, 10 h,
  11 h rest, Sunday/holiday) on time entries; shown in the web app as a banner.
- **Calendars: meetings reduce your capacity.** Connect a personal calendar by its ICS link (Proton Calendar
  "Share via link", Nextcloud, Google, Outlook, Apple, Fastmail: `https://` or `webcal://`) or by uploading an `.ics`
  file. Read-only, refreshed every 6 hours by default, and the stored events are expanded recurrences (RRULE, EXDATE,
  RECURRENCE-ID) inside a bounded window. Busy time counts only inside each person's working hours and time zone,
  overlaps are merged, and a daily target caps it. No meeting titles are stored by default; the subscription link is
  a secret, is never shown again and never logged. Out-of-office entries are offered as suggestions, never created.
  Settings → Calendars includes a guided Proton Calendar card. Database migration `0007-calendars` adds the calendar tables and the per-user working time fields; the boss account
  manages its own calendars. Command: `permita38 calendar refresh`. See [docs/calendar.md](docs/calendar.md).
- `SafeFetcher.fetch_resource`: the SSRF-safe download for files (https only, conditional requests with ETag and
  Last-Modified, size and content-type limits).
- **Itemised expenses in the dialog**: tick *Itemise this bill* to book a bill with several lines (own amount, VAT rate
  and deductible share per line), with totals per VAT rate while you type. See `docs/getting-started.md`, section 8.
- **Bill preview** in the expense dialog: the chosen or stored bill is shown beside the lines; images zoom and pan
  (buttons, mouse wheel, keys, drag), PDFs use the browser's viewer.
- **Itemised expenses (API)** (`docs/specs/itemised-expenses.md`): an expense can carry up to 50 `lines`, each with its
  own gross amount, VAT rate and deductible share (and optional business-meal VAT share or category). VAT is computed
  per rate group as on a printed bill; the server derives net and VAT per line and the totals for the tax figures use
  the lines (largest-remainder split, so no negative VAT on tiny amounts). Bills without lines work as before. Migration `0008-expense_lines`.
- **Planning and vacation planner** (`docs/planning.md`): per-day capacity (weekly hours, holidays, absences, busy
  time from `services.busy`) against confirmed contracts and open offers in the worst case; offer feasibility with
  exact weeks, causes and options; numbers that do not add up on offers and invoices; project periods with manual
  and offer-based extensions; revenue basis (contracted, open offers, assumed); vacation entitlement; and the
  **Plan & vacation** page with drag-to-vacation, moving and resizing bars, keyboard editing, draft and apply,
  scenarios and comparison, and suggestions (vacation windows, earliest start, what must move).
  Migration `0003-planning`.
- **Migration identifiers instead of contiguous numbers** (`docs/specs/migration-ids.md`): migrations are
  `NNNN-slug.sql` files with a `-- migration: <id>` / `-- requires: <id>` header, ordered by the `requires` chain, so
  parallel branches no longer collide on "the next number". Applied ids are recorded in a new `schema_migrations`
  table; databases written by alpha.1 (integer `PRAGMA user_version` 1 to 3) are adopted automatically, and
  `user_version` keeps counting applied migrations so old binaries refuse upgraded databases. `permita38 migrate`
  prints ids and `migrate --status` lists the chain.

### Changed
- Numbered invoices can no longer be deleted (cancel them instead) so that the numbers stay gapless.
- Numbering, import columns and counters come with migration `0005-numbering`. Back up before upgrading; the app does
  this automatically.
- `/api/health`: `revision` and `current_revision` are migration ids (`revision` is `null` for an empty database);
  new field `applied`. `CURRENT_REVISION` is gone. Pre-migration backups are named
  `pre-migration-<timestamp>-before-<head id>.sqlite3`.
- Forecast revenue is based first on contracted hours, then open offers, and only then on assumed hours; every week
  states its basis. Contract hours are spread over the workdays of the assignee.

### Fixed
- Itemised expenses: line amounts must be whole cents
- Attachments: a file uploaded with a `.html` or `.svg` name was served from the app's own origin and could run as a
  page. Only PDF and image types are now served inline; all other files are downloads. Uploads whose content does not
  match a PDF or image extension are refused (415).
- Planner: after the first keyboard move the bar lost keyboard focus (the page redrew), so it could not be moved or
  resized again. Focus now survives redraws, Ctrl+←/→ resizes the start, and each draft change has its own Discard
  button (and Esc on a focused bar).
- Planner: bars could not be dragged at all (the pointer sat on the bar, so no day was found under it); a clicked bar
  was neither focused nor visibly selected (Firefox hides `:focus-visible` after a click); Alt+←/→ was taken by the
  browser's Back/Forward. Dragging now measures the distance, clicking selects and outlines the bar, and the keys are
  ←/→ (move), PageUp/PageDown (a week), Shift+←/→ (end), Ctrl+←/→ (start).
- Expenses: there was no "Business meals" category to choose. It exists now and proposes 70 % deductible (your own value is
  never overwritten); a category entered elsewhere stays selectable when editing.
- Expenses: the deductible share was also applied to the input VAT, so business meals (70 % deductible) under-claimed 30 % of
  the VAT. Input VAT of bills in the category *Business meals* is now reclaimed in full (§ 15 Abs. 1a UStG, to be
  confirmed by your tax adviser); other categories are unchanged. Bills you entered earlier keep their old figures: open
  and save them again after choosing the category. New column `expenses.vat_deductible` (migration `0004-expense_vat_deductible`).
- Money & Taxes: a year outside 2000–2100 in the address (typed or stale) showed a validation error page; it is clamped
  now and the arrows stop at the ends (found by the nightly randomized browser run).

## [0.4.0-alpha.1] - 2026-10-22

First public alpha. Expect rough edges and read [docs/release-plan.md](docs/release-plan.md) for the scope, known
limitations and what is planned for the next alphas. Not for production bookkeeping yet.

### Added
- **Optional TOTP two-factor authentication** (RFC 6238): enrolment with QR code, two-step login, replay protection,
  attempt throttling, ten hashed one-time recovery codes, boss reset (`POST /api/users/{id}/totp/reset`) and
  `permita38 reset-totp`. Database migration 0002 adds the columns; new dependency `segno`.
- **Customer prefill from the Impressum of a company website** (`POST /api/customers/lookup-impressum`, boss only):
  deterministic parser (schema.org JSON-LD/microdata, German/English legal-notice wording, obfuscated e-mail
  addresses, ISO-8859-1/UTF-8) with validators (USt-IdNr check digit, ZIP, e-mail, phone), per-field confidence and
  evidence, and a review UI in the customer form that never overwrites existing input. Read-only: nothing is saved.
  Switch: `features.impressum_lookup` (`PERMITA38_FEATURE_IMPRESSUM_LOOKUP`).
- **SSRF-safe fetching** (`permita38/core/netsafe.py`): http(s) on ports 80/443 only, no credentials, public
  addresses only (IPv4/IPv6, metadata, CGNAT, NAT64/6to4/Teredo, ULA) re-checked on every redirect with the
  connection pinned to the checked address, max 3 redirects, request budget, timeouts incl. an overall deadline,
  2 MB cap (also for gzip), content-type allow-list, per-user rate limit.
- **Input validation (first version of the sanity layer):** strict request models reject impossible dates
  (`2026-13-45`, outside 2000-2100, end before start), times, minutes outside 1-1440, more than 24 h per person and
  day, non-finite or unrealistic amounts and rates, negative expenses, unknown VAT rates, unknown status/kind/layout
  values, bad colours/ids, over-long text and oversized documents. Errors are HTTP 422 naming the field and never
  echo the input. See `docs/validation.md`.
- **Docker support:** multi-stage `Dockerfile` (non-root, health check, pinned dependencies), hardened
  `docker-compose.yml`, HTTPS reverse-proxy examples (Caddy, nginx) and `docs/docker.md`.
- **Server configuration through the environment** (`PERMITA38_*`: host, port, secret key / key file, CORS, token
  lifetime, proxy trust, cookie `Secure` flag, log level) and a container mode that keeps the generated secret in the
  data volume. First-run bootstrap of the boss account from `PERMITA38_BOOTSTRAP_*` (closes the public setup page) and
  `permita38 create-user`. The auth cookie gets the `Secure` flag on https / behind a trusted proxy.
- **Release engineering:** tag-triggered `Release` workflow (sdist/wheel, PyInstaller bundles for Windows and Linux,
  multi-arch image, CycloneDX SBOM, SHA256SUMS, build provenance attestations, draft pre-release),
  `scripts/release.py` (version/CHANGELOG/tag checks, always-annotated tags), `make release`, `RELEASING.md`,
  `docs/release-plan.md`, `docs/roadmap.md`, `docs/maintainer-setup.md`, `THIRD_PARTY_NOTICES.md` with a GPLv3 license
  gate, CodeQL, Dependabot, issue/PR templates and a quarterly tax-rule review reminder.
- Test suites per subsystem: `tests/backend` (incl. repository contract tests and randomized API tests),
  `tests/web` (Playwright and seeded random user simulations), `tests/release`, and a plan for `tests/android`.

### Changed
- The package version is single-sourced from `permita38.__version__` (PEP 440, e.g. `0.4.0a1` for tag `v0.4.0-alpha.1`).
- `docker.yaml` only validates pull requests; publishing the image moved into the Release workflow (no `latest` tag for
  pre-releases).
- `PERMITA38_DATA` now ranks command line > environment > YAML (it used to be below the YAML file), and environment
  values are no longer written into the YAML file.
- `/api/auth/status` no longer reveals the data folder path; it is part of the boss-only `/api/bootstrap` response.
- Session tokens now carry a session version, so enabling/disabling 2FA and password changes end older sessions
  immediately.

### Fixed
- **Member permissions (security):** members could read the full record (rate, budget, notes) of projects they are not
  assigned to, see every task incl. task rates, and set `rate` / `invoice_id` on their own time entries (overriding
  the billing rate or hiding hours from invoices). Members now only see their projects and those projects' tasks
  without rates, and billing fields on entries are boss/system-only.
- **VAT and money rounding:** amounts were computed with binary floats, so 19 % of 621.50 was booked as 118.08 while
  the editor showed 118,09. All money is now computed with exact decimals (`permita38/core/money.py`): line amounts
  and VAT per rate are rounded half-up to whole cents, and the web editor (`web/money.js`) uses the identical rule
  (checked against the backend by a cross-language test).
- **One damaged record could break everybody:** an invalid date or number in a stored record made `/forecast`,
  `/dashboard` or `/finance` answer HTTP 500 (and, through file sync, on every device). Such records are now skipped
  with a logged warning, and invalid values are rejected when they are entered.
- A lone Unicode surrogate, absurdly large numbers and out-of-range `year` parameters caused HTTP 500 instead of 422.
- The offer/invoice editor lost new documents on every re-render, "Paid" did not record a paid date, unknown document
  ids crashed the page, negative values broke the Money chart and members opening boss-only pages saw an error card.

### Known limitations
- The wheel on PyPI-style installs contains only the API; the web UI ships in the desktop bundles and the Docker image.
- The Windows bundle is unsigned (SmartScreen warns). macOS builds are not provided yet.
- Roles/rights, accounting and the VAT return, legal-retention backups, soft-warning checks, per-IP throttling and
  server-side session revocation are not implemented yet; see the roadmap.

## [0.3.0]

### Changed
- **Data is stored in SQLite** (`<data folder>/permita38.sqlite3`) instead of one JSON file per record. Real tables and
  typed columns; unknown fields are kept in a per-row `extra` JSON column. Attachments stay as files.
- New **storage layer**: services, calculations and the API depend on a backend-neutral `Repository` interface
  (`permita38/core/repository/`). The schema is described once (`schema.py`); SQL for SQLite, PostgreSQL and MariaDB is
  generated by `Dialect` classes. Only SQLite is implemented – the other dialects and their migration files are prepared
  and unit-tested as strings, with a backend-independent contract test suite. See `docs/porting-to-postgres.md`.
- Multi-step operations (invoice from time, deleting an invoice, accepting an offer) are now transactional.
- Tests moved to `tests/backend/`.

### Added
- **Versioned migrations** per SQL dialect (`permita38/core/schema/migrations/<dialect>/`), schema revision stored in the
  database, automatic backup before migrating, and a startup check that refuses a database newer than the app.
- CLI: `permita38 migrate`, `backup [--dest FILE]`, `import-json <dir>`, `create-migration <name>`, `dump-ddl`.
- Automatic daily database backup (`database.auto_backup`, newest `backup_keep` kept) and conflict detection for synced
  database copies (Syncthing, Nextcloud, Dropbox).
- `database:` section in the per-device config (`backend`, `path`, `sqlite_wal`, `auto_migrate`, `auto_backup`).
- Importer for the earlier JSON-file layout.

### Removed
- `permita38/core/store.py` (replaced by the repository package).

## [0.2.0]

### Changed
- Renamed the project from *Timely* to **permitA38** (package, CLI and config are `permita38`).
- New architecture inspired by stustapay: a FastAPI backend (routers → services → storage) and a separate
  vanilla-JS frontend in `web/`, connected by an OpenAPI contract (`api/openapi.json`, interactive docs at `/api/docs`).
- Per-device YAML configuration (`~/.config/permita38/config.yaml`) replaces the old remembered-path file.
- Data folder defaults to `~/permitA38`; environment variable is `PERMITA38_DATA`.
- Endpoints are RESTful (`POST` create, `PUT` update, `DELETE` returns 204) and errors are `{"detail": ...}`.

### Added
- Login screen with username and password, signed bearer tokens, login throttling and password change.
- `permita38 set-password` recovery command and `permita38 show-openapi`.
- Optional separate hosting of the frontend (CORS via `cors_origins`, `serve_web: false`).
- pytest suite (TestClient), ruff/mypy tooling, pre-commit and GitHub Actions CI.
- GPL-3.0-or-later license.

### Removed
- PIN-based user picker (replaced by real accounts).

## [0.1.0]
- Initial version as *Timely*: time tracking, weekly goal, forecast, offers, invoices, expenses, tax estimates.

[Unreleased]: https://github.com/roggenbrot42/permitA38/compare/v0.4.0-alpha.9...HEAD
[0.4.0-alpha.9]: https://github.com/roggenbrot42/permitA38/compare/v0.4.0-alpha.8...v0.4.0-alpha.9
[0.4.0-alpha.8]: https://github.com/roggenbrot42/permitA38/compare/v0.4.0-alpha.7...v0.4.0-alpha.8
[0.4.0-alpha.7]: https://github.com/roggenbrot42/permitA38/compare/v0.4.0-alpha.6...v0.4.0-alpha.7
[0.4.0-alpha.6]: https://github.com/roggenbrot42/permitA38/compare/v0.4.0-alpha.5...v0.4.0-alpha.6
[0.4.0-alpha.5]: https://github.com/roggenbrot42/permitA38/compare/v0.4.0-alpha.4...v0.4.0-alpha.5
[0.4.0-alpha.4]: https://github.com/roggenbrot42/permitA38/compare/v0.4.0-alpha.3...v0.4.0-alpha.4
[0.4.0-alpha.3]: https://github.com/roggenbrot42/permitA38/compare/v0.4.0-alpha.2...v0.4.0-alpha.3
[0.4.0-alpha.2]: https://github.com/roggenbrot42/permitA38/compare/v0.4.0-alpha.1...v0.4.0-alpha.2
[0.4.0-alpha.1]: https://github.com/roggenbrot42/permitA38/releases/tag/v0.4.0-alpha.1
[0.2.0]: https://github.com/roggenbrot42/permitA38/releases/tag/v0.2.0
