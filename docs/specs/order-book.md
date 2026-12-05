# Specification draft: order book (Auftragsbuch)

Status: draft by the architect (Opus), 2026-12-05, from the maintainer's request "order confirmations can go into an
order book". To be decided by the maintainer: scope and release (section 5).

## 1. Idea

An order confirmation is not a bookkeeping event. Under the GoBD and HGB nothing is booked until an invoice is
issued, so order confirmations stay out of the journal (`alpha9-merge.md` section 4).

What the business still wants to see is its **order book**: every confirmed order, how much of it has been invoiced,
and the remaining backlog (*Auftragsbestand*). The order book is a **register next to the journal**. It is derived
from the existing records, with no postings and no new money columns in the journal.

## 2. Content

Each finalized order confirmation (status not `draft`, not `cancelled`) is one row:

| Column | Source |
|---|---|
| OC number, date, customer, project, customer order (PO) number and date | the order confirmation |
| Ordered (net) | the order confirmation's net total (its lines) |
| Invoiced (net) | the net of the **issued** invoices attributed to the same contract or offer, minus their credit notes, using the attribution of `GET /api/contracts/closing` |
| Backlog (net) | ordered − invoiced, never below 0 |
| Paid | the payments of those invoices (0.5: from the `payments` rows) |
| State | open / partly invoiced / fully invoiced / fulfilled (contract `done`) / cancelled |

Totals per year and per customer. A filter covers period, customer and state.

Money is computed in Python with `core/money.py` and returned as decimal strings. The browser does not compute.

## 3. Where

* **API:** `GET /api/order-book?from&to&customer_id&state`, rights `Needs("contracts")`, read-only.
* **Web:** a tab "Order book" on the contracts/sales page, and an export as CSV with decimal commas.
* **Reports:** the backlog at a cut-off date. It is not part of the EÜR, the balance sheet or the VAT return. Under
  HGB, orders are not shown in the balance sheet.

## 4. Not in scope

* No journal entries, and no statistical accounts in the SKR charts.
* No automatic closing of contracts. alpha.9's suggestion stays.

## 5. Open for the maintainer

* **Release:** after 0.5.0-alpha.1 (proposal: 0.5.0-alpha.2), so the VAT release is not delayed. Or in 0.5.0-alpha.1?
* **Basis:** net only, or also gross?
* **Content:** should order confirmations without a contract (an offer only) appear? Proposal: yes, attributed through
  the offer.
