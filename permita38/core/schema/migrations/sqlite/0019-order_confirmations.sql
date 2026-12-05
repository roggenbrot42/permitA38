-- migration: cfee8235
-- requires: 7ca84bdc
-- permitA38 migration: order_confirmations (sqlite)

-- 1. schema: the customer's PO on offers and invoices, and the new table
ALTER TABLE "offers" ADD COLUMN "po_number" TEXT;
ALTER TABLE "offers" ADD COLUMN "po_date" TEXT;
ALTER TABLE "offers" ADD COLUMN "po_attachment" TEXT;
ALTER TABLE "invoices" ADD COLUMN "po_number" TEXT;
ALTER TABLE "invoices" ADD COLUMN "po_date" TEXT;
ALTER TABLE "invoices" ADD COLUMN "po_attachment" TEXT;
ALTER TABLE "templates" ADD COLUMN "intro_order_confirmation" TEXT;
ALTER TABLE "templates" ADD COLUMN "outro_order_confirmation" TEXT;
CREATE TABLE "order_confirmations" (
    "id" TEXT PRIMARY KEY,
    "created" INTEGER,
    "updated" INTEGER,
    "number" TEXT,
    "customer_id" TEXT,
    "project_id" TEXT,
    "status" TEXT,
    "date" TEXT,
    "due_date" TEXT,
    "valid_until" TEXT,
    "paid_date" TEXT,
    "service_from" TEXT,
    "service_to" TEXT,
    "title" TEXT,
    "reference" TEXT,
    "template_id" TEXT,
    "language" TEXT,
    "intro" TEXT,
    "outro" TEXT,
    "notes" TEXT,
    "vat_rate" REAL,
    "lines" TEXT,
    "plan" TEXT,
    "offer_id" TEXT,
    "po_number" TEXT,
    "po_date" TEXT,
    "po_attachment" TEXT,
    "imported" INTEGER,
    "original_number" TEXT,
    "external_id" TEXT,
    "import_batch" TEXT,
    "totals_unverified" INTEGER,
    "original_pdf" TEXT,
    "extra" TEXT
);
CREATE INDEX "idx_order_confirmations_status" ON "order_confirmations" ("status");
CREATE INDEX "idx_order_confirmations_customer" ON "order_confirmations" ("customer_id");
CREATE INDEX "idx_order_confirmations_number" ON "order_confirmations" ("number");
CREATE INDEX "idx_order_confirmations_project" ON "order_confirmations" ("project_id");

-- 2. guards: generated from core/repository/schema.py GUARDS by Dialect.guard_sql (a test keeps them equal)
CREATE TRIGGER "guard_order_confirmations_number_unique_ins" BEFORE INSERT ON "order_confirmations"
WHEN NEW."number" IS NOT NULL AND NEW."number" <> '' AND EXISTS (SELECT 1 FROM "order_confirmations" WHERE "number" = NEW."number" AND "id" <> NEW."id")
 AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "number" IS NEW."number")
BEGIN SELECT RAISE(ABORT, 'permita38:numbering.duplicate'); END;
CREATE TRIGGER "guard_order_confirmations_number_unique_upd" BEFORE UPDATE OF "number" ON "order_confirmations"
WHEN NEW."number" IS NOT NULL AND NEW."number" <> '' AND EXISTS (SELECT 1 FROM "order_confirmations" WHERE "number" = NEW."number" AND "id" <> NEW."id")
 AND (NEW."number" IS NOT OLD."number")
BEGIN SELECT RAISE(ABORT, 'permita38:numbering.duplicate'); END;
CREATE TRIGGER "guard_invoices_po_date_date_ins" BEFORE INSERT ON "invoices"
WHEN NEW."po_date" IS NOT NULL AND NEW."po_date" <> '' AND NOT (NEW."po_date" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND NOT EXISTS (SELECT 1 FROM "invoices" WHERE "id" = NEW."id" AND "po_date" IS NEW."po_date")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_invoices_po_date_date_upd" BEFORE UPDATE OF "po_date" ON "invoices"
WHEN NEW."po_date" IS NOT NULL AND NEW."po_date" <> '' AND NOT (NEW."po_date" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND (NEW."po_date" IS NOT OLD."po_date")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_offers_po_date_date_ins" BEFORE INSERT ON "offers"
WHEN NEW."po_date" IS NOT NULL AND NEW."po_date" <> '' AND NOT (NEW."po_date" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND NOT EXISTS (SELECT 1 FROM "offers" WHERE "id" = NEW."id" AND "po_date" IS NEW."po_date")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_offers_po_date_date_upd" BEFORE UPDATE OF "po_date" ON "offers"
WHEN NEW."po_date" IS NOT NULL AND NEW."po_date" <> '' AND NOT (NEW."po_date" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND (NEW."po_date" IS NOT OLD."po_date")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_date_date_ins" BEFORE INSERT ON "order_confirmations"
WHEN NEW."date" IS NOT NULL AND NEW."date" <> '' AND NOT (NEW."date" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "date" IS NEW."date")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_date_date_upd" BEFORE UPDATE OF "date" ON "order_confirmations"
WHEN NEW."date" IS NOT NULL AND NEW."date" <> '' AND NOT (NEW."date" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND (NEW."date" IS NOT OLD."date")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_due_date_date_ins" BEFORE INSERT ON "order_confirmations"
WHEN NEW."due_date" IS NOT NULL AND NEW."due_date" <> '' AND NOT (NEW."due_date" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "due_date" IS NEW."due_date")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_due_date_date_upd" BEFORE UPDATE OF "due_date" ON "order_confirmations"
WHEN NEW."due_date" IS NOT NULL AND NEW."due_date" <> '' AND NOT (NEW."due_date" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND (NEW."due_date" IS NOT OLD."due_date")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_valid_until_date_ins" BEFORE INSERT ON "order_confirmations"
WHEN NEW."valid_until" IS NOT NULL AND NEW."valid_until" <> '' AND NOT (NEW."valid_until" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "valid_until" IS NEW."valid_until")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_valid_until_date_upd" BEFORE UPDATE OF "valid_until" ON "order_confirmations"
WHEN NEW."valid_until" IS NOT NULL AND NEW."valid_until" <> '' AND NOT (NEW."valid_until" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND (NEW."valid_until" IS NOT OLD."valid_until")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_paid_date_date_ins" BEFORE INSERT ON "order_confirmations"
WHEN NEW."paid_date" IS NOT NULL AND NEW."paid_date" <> '' AND NOT (NEW."paid_date" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "paid_date" IS NEW."paid_date")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_paid_date_date_upd" BEFORE UPDATE OF "paid_date" ON "order_confirmations"
WHEN NEW."paid_date" IS NOT NULL AND NEW."paid_date" <> '' AND NOT (NEW."paid_date" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND (NEW."paid_date" IS NOT OLD."paid_date")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_service_from_date_ins" BEFORE INSERT ON "order_confirmations"
WHEN NEW."service_from" IS NOT NULL AND NEW."service_from" <> '' AND NOT (NEW."service_from" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "service_from" IS NEW."service_from")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_service_from_date_upd" BEFORE UPDATE OF "service_from" ON "order_confirmations"
WHEN NEW."service_from" IS NOT NULL AND NEW."service_from" <> '' AND NOT (NEW."service_from" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND (NEW."service_from" IS NOT OLD."service_from")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_service_to_date_ins" BEFORE INSERT ON "order_confirmations"
WHEN NEW."service_to" IS NOT NULL AND NEW."service_to" <> '' AND NOT (NEW."service_to" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "service_to" IS NEW."service_to")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_service_to_date_upd" BEFORE UPDATE OF "service_to" ON "order_confirmations"
WHEN NEW."service_to" IS NOT NULL AND NEW."service_to" <> '' AND NOT (NEW."service_to" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND (NEW."service_to" IS NOT OLD."service_to")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_po_date_date_ins" BEFORE INSERT ON "order_confirmations"
WHEN NEW."po_date" IS NOT NULL AND NEW."po_date" <> '' AND NOT (NEW."po_date" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "po_date" IS NEW."po_date")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_po_date_date_upd" BEFORE UPDATE OF "po_date" ON "order_confirmations"
WHEN NEW."po_date" IS NOT NULL AND NEW."po_date" <> '' AND NOT (NEW."po_date" GLOB '[0-9][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]')
 AND (NEW."po_date" IS NOT OLD."po_date")
BEGIN SELECT RAISE(ABORT, 'permita38:format.date'); END;
CREATE TRIGGER "guard_order_confirmations_service_order_ins" BEFORE INSERT ON "order_confirmations"
WHEN NEW."service_from" IS NOT NULL AND NEW."service_from" <> '' AND NEW."service_to" IS NOT NULL AND NEW."service_to" <> '' AND NEW."service_to" < NEW."service_from"
 AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "service_from" IS NEW."service_from" AND "service_to" IS NEW."service_to")
BEGIN SELECT RAISE(ABORT, 'permita38:state.period_reversed'); END;
CREATE TRIGGER "guard_order_confirmations_service_order_upd" BEFORE UPDATE OF "service_from", "service_to" ON "order_confirmations"
WHEN NEW."service_from" IS NOT NULL AND NEW."service_from" <> '' AND NEW."service_to" IS NOT NULL AND NEW."service_to" <> '' AND NEW."service_to" < NEW."service_from"
 AND (NEW."service_from" IS NOT OLD."service_from" OR NEW."service_to" IS NOT OLD."service_to")
BEGIN SELECT RAISE(ABORT, 'permita38:state.period_reversed'); END;
CREATE TRIGGER "guard_order_confirmations_offer_id_ref_ins" BEFORE INSERT ON "order_confirmations"
WHEN (NEW."offer_id" IS NOT NULL AND trim(NEW."offer_id", ' ' || char(9, 10, 11, 12, 13)) <> '') AND NOT EXISTS (SELECT 1 FROM "offers" WHERE "id" = NEW."offer_id")
 AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "offer_id" IS NEW."offer_id")
BEGIN SELECT RAISE(ABORT, 'permita38:ref.dangling'); END;
CREATE TRIGGER "guard_order_confirmations_offer_id_ref_upd" BEFORE UPDATE OF "offer_id" ON "order_confirmations"
WHEN (NEW."offer_id" IS NOT NULL AND trim(NEW."offer_id", ' ' || char(9, 10, 11, 12, 13)) <> '') AND NOT EXISTS (SELECT 1 FROM "offers" WHERE "id" = NEW."offer_id")
 AND (NEW."offer_id" IS NOT OLD."offer_id")
BEGIN SELECT RAISE(ABORT, 'permita38:ref.dangling'); END;
CREATE TRIGGER "guard_order_confirmations_offer_id_ref_del" BEFORE DELETE ON "offers"
WHEN EXISTS (SELECT 1 FROM "order_confirmations" WHERE "offer_id" = OLD."id")
BEGIN SELECT RAISE(ABORT, 'permita38:ref.in_use'); END;
CREATE TRIGGER "guard_order_confirmations_customer_id_ref_ins" BEFORE INSERT ON "order_confirmations"
WHEN (NEW."customer_id" IS NOT NULL AND trim(NEW."customer_id", ' ' || char(9, 10, 11, 12, 13)) <> '') AND NOT EXISTS (SELECT 1 FROM "customers" WHERE "id" = NEW."customer_id")
 AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "customer_id" IS NEW."customer_id")
BEGIN SELECT RAISE(ABORT, 'permita38:ref.dangling'); END;
CREATE TRIGGER "guard_order_confirmations_customer_id_ref_upd" BEFORE UPDATE OF "customer_id" ON "order_confirmations"
WHEN (NEW."customer_id" IS NOT NULL AND trim(NEW."customer_id", ' ' || char(9, 10, 11, 12, 13)) <> '') AND NOT EXISTS (SELECT 1 FROM "customers" WHERE "id" = NEW."customer_id")
 AND (NEW."customer_id" IS NOT OLD."customer_id")
BEGIN SELECT RAISE(ABORT, 'permita38:ref.dangling'); END;
CREATE TRIGGER "guard_order_confirmations_customer_id_ref_del" BEFORE DELETE ON "customers"
WHEN EXISTS (SELECT 1 FROM "order_confirmations" WHERE "customer_id" = OLD."id")
BEGIN SELECT RAISE(ABORT, 'permita38:ref.in_use'); END;
CREATE TRIGGER "guard_order_confirmations_project_id_ref_ins" BEFORE INSERT ON "order_confirmations"
WHEN (NEW."project_id" IS NOT NULL AND trim(NEW."project_id", ' ' || char(9, 10, 11, 12, 13)) <> '') AND NOT EXISTS (SELECT 1 FROM "projects" WHERE "id" = NEW."project_id")
 AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "project_id" IS NEW."project_id")
BEGIN SELECT RAISE(ABORT, 'permita38:ref.dangling'); END;
CREATE TRIGGER "guard_order_confirmations_project_id_ref_upd" BEFORE UPDATE OF "project_id" ON "order_confirmations"
WHEN (NEW."project_id" IS NOT NULL AND trim(NEW."project_id", ' ' || char(9, 10, 11, 12, 13)) <> '') AND NOT EXISTS (SELECT 1 FROM "projects" WHERE "id" = NEW."project_id")
 AND (NEW."project_id" IS NOT OLD."project_id")
BEGIN SELECT RAISE(ABORT, 'permita38:ref.dangling'); END;
CREATE TRIGGER "guard_order_confirmations_project_id_ref_del" BEFORE DELETE ON "projects"
WHEN EXISTS (SELECT 1 FROM "order_confirmations" WHERE "project_id" = OLD."id")
BEGIN SELECT RAISE(ABORT, 'permita38:ref.in_use'); END;
CREATE TRIGGER "guard_offers_po_attachment_implies_ins" BEFORE INSERT ON "offers"
WHEN (COALESCE((NEW."po_attachment" IS NOT NULL AND trim(NEW."po_attachment", ' ' || char(9, 10, 11, 12, 13)) <> ''), 0) AND NOT COALESCE((NEW."po_number" IS NOT NULL AND trim(NEW."po_number", ' ' || char(9, 10, 11, 12, 13)) <> ''), 0))
 AND NOT EXISTS (SELECT 1 FROM "offers" WHERE "id" = NEW."id" AND "po_attachment" IS NEW."po_attachment" AND "po_number" IS NEW."po_number")
BEGIN SELECT RAISE(ABORT, 'permita38:state.implies:guard_offers_po_attachment_implies'); END;
CREATE TRIGGER "guard_offers_po_attachment_implies_upd" BEFORE UPDATE OF "po_attachment", "po_number" ON "offers"
WHEN (COALESCE((NEW."po_attachment" IS NOT NULL AND trim(NEW."po_attachment", ' ' || char(9, 10, 11, 12, 13)) <> ''), 0) AND NOT COALESCE((NEW."po_number" IS NOT NULL AND trim(NEW."po_number", ' ' || char(9, 10, 11, 12, 13)) <> ''), 0))
 AND (NEW."po_attachment" IS NOT OLD."po_attachment" OR NEW."po_number" IS NOT OLD."po_number")
BEGIN SELECT RAISE(ABORT, 'permita38:state.implies:guard_offers_po_attachment_implies'); END;
CREATE TRIGGER "guard_invoices_po_attachment_implies_ins" BEFORE INSERT ON "invoices"
WHEN (COALESCE((NEW."po_attachment" IS NOT NULL AND trim(NEW."po_attachment", ' ' || char(9, 10, 11, 12, 13)) <> ''), 0) AND NOT COALESCE((NEW."po_number" IS NOT NULL AND trim(NEW."po_number", ' ' || char(9, 10, 11, 12, 13)) <> ''), 0))
 AND NOT EXISTS (SELECT 1 FROM "invoices" WHERE "id" = NEW."id" AND "po_attachment" IS NEW."po_attachment" AND "po_number" IS NEW."po_number")
BEGIN SELECT RAISE(ABORT, 'permita38:state.implies:guard_invoices_po_attachment_implies'); END;
CREATE TRIGGER "guard_invoices_po_attachment_implies_upd" BEFORE UPDATE OF "po_attachment", "po_number" ON "invoices"
WHEN (COALESCE((NEW."po_attachment" IS NOT NULL AND trim(NEW."po_attachment", ' ' || char(9, 10, 11, 12, 13)) <> ''), 0) AND NOT COALESCE((NEW."po_number" IS NOT NULL AND trim(NEW."po_number", ' ' || char(9, 10, 11, 12, 13)) <> ''), 0))
 AND (NEW."po_attachment" IS NOT OLD."po_attachment" OR NEW."po_number" IS NOT OLD."po_number")
BEGIN SELECT RAISE(ABORT, 'permita38:state.implies:guard_invoices_po_attachment_implies'); END;
CREATE TRIGGER "guard_order_confirmations_po_attachment_implies_ins" BEFORE INSERT ON "order_confirmations"
WHEN (COALESCE((NEW."po_attachment" IS NOT NULL AND trim(NEW."po_attachment", ' ' || char(9, 10, 11, 12, 13)) <> ''), 0) AND NOT COALESCE((NEW."po_number" IS NOT NULL AND trim(NEW."po_number", ' ' || char(9, 10, 11, 12, 13)) <> ''), 0))
 AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "po_attachment" IS NEW."po_attachment" AND "po_number" IS NEW."po_number")
BEGIN SELECT RAISE(ABORT, 'permita38:state.implies:guard_order_confirmations_po_attachment_implies'); END;
CREATE TRIGGER "guard_order_confirmations_po_attachment_implies_upd" BEFORE UPDATE OF "po_attachment", "po_number" ON "order_confirmations"
WHEN (COALESCE((NEW."po_attachment" IS NOT NULL AND trim(NEW."po_attachment", ' ' || char(9, 10, 11, 12, 13)) <> ''), 0) AND NOT COALESCE((NEW."po_number" IS NOT NULL AND trim(NEW."po_number", ' ' || char(9, 10, 11, 12, 13)) <> ''), 0))
 AND (NEW."po_attachment" IS NOT OLD."po_attachment" OR NEW."po_number" IS NOT OLD."po_number")
BEGIN SELECT RAISE(ABORT, 'permita38:state.implies:guard_order_confirmations_po_attachment_implies'); END;
