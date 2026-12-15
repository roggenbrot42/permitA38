# Accounting, VAT returns and year end

From version 0.5.0 permitA38 can keep your books. Every invoice, payment, credit note, expense and trip is written to
a **journal** of balanced bookings on the accounts of the standard chart (SKR03 or SKR04). The VAT return (UStVA), the
ZM, the EÜR (or profit and loss and balance sheet), the open items and the DATEV export are all calculated from that
journal, so they always agree with each other.

> **Not confirmed by a tax adviser.** The tax rules and the chart mapping are implemented to the best of our
> knowledge but have not been checked by a tax adviser yet. While that is so, the app shows the banner "These figures
> are not yet confirmed by a tax adviser". Check every return with your Steuerberater before you file it. permitA38
> does not file anything for you (no ELSTER transmission).

All examples below use made-up figures.

## Who may do what

| | boss | accountant | employee |
|---|---|---|---|
| Read the journal, reports, VAT returns, ZM | yes | yes | no |
| Payments, credit notes, write-offs, manual entries | yes | yes | no |
| Finalize and file VAT returns and ZM, lock months, DATEV export | yes | yes | no |
| Set up accounting, close or end a year | yes | no | no |

The accountant has full bookkeeping rights but cannot change settings or people. API tokens can read these areas but
never write to them. See [roles](roles.md).

## 1. Setting up the books

Accounting is off until the boss sets it up (**Accounting** page, or `permita38 accounting init` on the command line).
Until then nothing is booked; issued invoices are already frozen and payments and credit notes are stored, and they
are booked when you set up. The wizard asks for:

- **Accounting start** – the first day of a month. Everything before it stays outside the app (see below).
- **Chart** – SKR03 or SKR04. Fixed for the year; it can only change at a year start.
- **Income basis** – *EÜR* (cash basis: income counts when it is paid) or *accrual* (balance sheet). A GmbH must use
  accrual. The basis cannot change after the first booking of a year.
- **VAT basis** – *Soll* (VAT is due when the service is performed, the legal default) or *Ist* (VAT is due when the
  money arrives; needs the tax office's permission, § 20 UStG).
- **VAT frequency** – monthly, quarterly, or none (exempt from advance returns); **Dauerfristverlängerung** yes/no.
- **Small business** (§ 19 UStG), optionally ending on a date inside the year.
- For accrual books: the opening balances (bank, cash, equity ...).

### The review list

The wizard copies your existing invoices, expenses and trips into the books. Whatever it cannot decide on its own goes
to the **review list**, and you cannot finish the set-up until every row is resolved. Nothing is guessed. Typical rows:

- an invoice that was paid and later cancelled, or one cancelled in the old version (its past figures changed),
- an expense with reverse charge but no supplier, or with a typed VAT amount that does not fit the treatment,
- an expense paid before the start for a bill after it,
- a VAT or EU service that belongs to a return outside the app (declared before the start),
- finalized invoices that are not sent yet and are dated before the start: mark them as sent or cancel them first.

### Before the start

Invoices issued before the start and still open on the start date get an **opening item** (a balance-sheet booking
without VAT and income, because those belong to earlier returns). Payments after the start then book normally. If you
have already filed returns for months after the start outside the app, the wizard asks for each ended period: enter
the filed figures and the filing date, or say "none filed". Those months are locked afterwards.

## 2. Mark as sent is the booking

- **Finalize** gives an invoice its number and the status *not sent*. It stays editable and nothing is booked.
- **Mark as sent** issues the invoice: the totals are frozen in a snapshot and the sale is booked. From now on the
  invoice cannot be edited or deleted. Mistakes are corrected with a credit note.
- **Reopen** (*Back to not sent…*) is only possible while the invoice was never issued, or issued before accounting was
  set up and without payments or credit notes. Once accounting is set up, an issued invoice cannot be reopened; issue
  a credit note instead.
- A cancelled invoice that was never sent posts nothing, and its number stays taken. Reopen it to bring it back.
- Marking an invoice as sent into a **locked month** is refused. Move the date to an open month or cancel it.

## 3. Payments, refunds and credit notes

On an issued invoice:

- **Payment** – date, amount, bank or cash. Several partial payments are fine; an overpayment becomes customer credit
  with a warning. A payment cannot be dated before the invoice or in the future.
- **Refund** – money you gave back; it cannot exceed what you kept.
- **Reverse** a payment that was entered by mistake (a returned transfer is a refund instead).
- **Credit note** – *Cancel invoice (storno)* credits everything that is left, *partial* credits an amount per VAT
  rate. A reason is required. Credit notes have their own number series (default `RK-2026-0001`) and a PDF that
  shows negative amounts and names the original invoice.
- **Write-off** – writes the open amount off as a loss. It is an internal voucher without number or PDF. If the money
  arrives later, the write-off is reversed automatically.
- **Settle with discount** – the customer pays less (cash discount): books a discount credit note for the rest, then
  the payment.

A payment, credit note or `paid_on` date in a locked month is not refused: it is booked on the first day of the first
open month. If it changes the VAT due for the locked month, it shows up as **drift** on that month's return (below).

## 4. Expenses and manual entries

Expenses carry a **tax treatment**: standard, no input VAT, reverse charge for an EU service, or reverse charge for a
third-country service (the app then books output and input VAT itself). Bills and their payments book separately.
Business trips book when finalized. For anything else (depreciation, accruals, an opening balance) use a **manual
journal entry** with an account for each line; it must balance, and it cannot be edited later, only reversed.

## 5. VAT return (UStVA)

On **Accounting → VAT returns** each period (month or quarter, as set for the year) shows the boxes (Kennzahlen) with
the lines behind every number. The workflow:

1. **Draft** – recalculated from the journal every time you open it.
2. **Finalize** – freezes the figures and **locks the months** of the period. If earlier months are still open you are
   asked to lock them too. Finalizing is blocked while finalized invoices dated in the period are not sent yet.
3. **Filed** – enter the filing date and the transfer reference once you have sent the return through ELSTER (or the
   online form) yourself. permitA38 does not transmit anything.
4. **Amended return** – if you find a difference afterwards, create an amended return for the same period. An open
   (not filed) final return can be reopened to draft; the months stay locked.

**Drift:** the journal is append-only, so a final return can differ from a fresh calculation when a later booking
still belongs to that period, for example a Soll invoice for a service in the period written after the return, or a
payment dated in the period entered later under Ist. The return shows "N entries after finalizing change the tax by
x,xx" with the lines; you file an amended return. Nothing moves on its own. Input VAT of late bills never drifts; it is
deducted in the month the bill is booked.

The page also shows the due date (10th day after the period, one month later with Dauerfrist, moved to the next
working day on weekends and public holidays of your state) and the Today page reminds you when a return is due soon or
overdue. **Special prepayment** (Sondervorauszahlung) and payments or refunds of VAT can be booked from the return.

## 6. ZM (Zusammenfassende Meldung)

If you sell services to businesses in other EU states, the **ZM tab** lists per calendar quarter each customer's VAT
ID and the sum in whole euros, with the due date (25th day after the quarter, next working day) and a CSV for the BZSt
online portal. Finalizing freezes it; later changes (a credit note, say) show as drift and are reported in the quarter
they occur. A small business files no ZM, so its list is for information only. The invoice form requires the
customer's VAT ID for this treatment.

## 7. Locks, year closing and year end

- **Locking** a month is final (GoBD *Festschreibung*): months lock in order, nothing can be unlocked, and no booking
  can be dated into a locked month. A return locks its months; the boss or accountant can also lock up to a month by
  hand (a preview shows what will be locked). Locking is blocked while finalized invoices dated in these months are
  not sent yet.
- **EÜR year end** – locks December and stores the last hash of the year. Open items stay open.
- **Accrual year closing** (boss) – needs all months but December locked, posts the provisions you confirm, carries the
  VAT balances to the previous-year account, books the closing balance and opens the next year with an opening entry.
- Both need the previous year to be closed first, and are blocked while finalized invoices of the year are not sent.

Under EÜR the income date is the payment date, so a late payment after the year end still lands in the EÜR of the year
it was paid; the EÜR marks an ended year as changed in that case.

## 8. DATEV export

**Accounting → DATEV** exports the journal for a date range as a DATEV-importable EXTF Buchungsstapel CSV plus a
report (counts, sums, known differences) in a zip file, for your tax adviser. Enter the consultant number, client
number, account length and label in **Settings** first. The VAT return in permitA38 stays authoritative for what you
file.

## 9. Checks and backups

- `permita38 check-db` verifies that every booking balances, that the hash chain of every year is unbroken and that
  issued invoices have their snapshot. A break means the journal was changed outside the app, or two devices wrote at
  once.
- **Data export** (Settings, or `permita38 export`) now includes the accounting tables; a restore checks the chain.
- Make a backup before every upgrade and before locking months or closing a year: locks cannot be undone.

## Known limitations

- **Tax rules are not confirmed by a tax adviser yet** (banner); open questions are collected in
  [tax-adviser-review.md](tax-adviser-review.md).
- **One writer at a time.** If the data folder is synced between computers, use permitA38 on one device at a time while
  accounting is on. A fork breaks the hash chain.
- **SQLite only.** PostgreSQL and MariaDB are not supported for accounting yet.
- **No MCP accounting tools.** The MCP server does not expose the journal, VAT returns or ZM.
- Not included: asset register and depreciation (use a manual entry), bank import and matching, foreign currencies,
  several businesses, payroll, the annual VAT and income tax returns, ELSTER transmission, partial payments on
  expenses, advance-payment invoices (a payment before the invoice date is refused).
- Switching the income basis between years while items are open is refused for now.
- Once upgraded, an older version cannot open the data folder (see the CHANGELOG upgrade note).
