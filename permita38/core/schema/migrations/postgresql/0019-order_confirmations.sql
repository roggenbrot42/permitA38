-- migration: cfee8235
-- requires: 7ca84bdc
-- permitA38 migration: order_confirmations (postgresql)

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
    "created" BIGINT,
    "updated" BIGINT,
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
    "vat_rate" DOUBLE PRECISION,
    "lines" JSONB,
    "plan" JSONB,
    "offer_id" TEXT,
    "po_number" TEXT,
    "po_date" TEXT,
    "po_attachment" TEXT,
    "imported" BOOLEAN,
    "original_number" TEXT,
    "external_id" TEXT,
    "import_batch" TEXT,
    "totals_unverified" BOOLEAN,
    "original_pdf" TEXT,
    "extra" JSONB
);
CREATE INDEX "idx_order_confirmations_status" ON "order_confirmations" ("status");
CREATE INDEX "idx_order_confirmations_customer" ON "order_confirmations" ("customer_id");
CREATE INDEX "idx_order_confirmations_number" ON "order_confirmations" ("number");
CREATE INDEX "idx_order_confirmations_project" ON "order_confirmations" ("project_id");

-- 2. guards: generated from core/repository/schema.py GUARDS by Dialect.guard_sql (a test keeps them equal)
CREATE UNIQUE INDEX "guard_order_confirmations_number_unique" ON "order_confirmations" ("number") WHERE "number" IS NOT NULL AND "number" <> '';
ALTER TABLE "invoices" ADD CONSTRAINT "guard_invoices_po_date_date" CHECK ("po_date" IS NULL OR "po_date" = '' OR "po_date" ~ '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE "offers" ADD CONSTRAINT "guard_offers_po_date_date" CHECK ("po_date" IS NULL OR "po_date" = '' OR "po_date" ~ '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE "order_confirmations" ADD CONSTRAINT "guard_order_confirmations_date_date" CHECK ("date" IS NULL OR "date" = '' OR "date" ~ '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE "order_confirmations" ADD CONSTRAINT "guard_order_confirmations_due_date_date" CHECK ("due_date" IS NULL OR "due_date" = '' OR "due_date" ~ '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE "order_confirmations" ADD CONSTRAINT "guard_order_confirmations_valid_until_date" CHECK ("valid_until" IS NULL OR "valid_until" = '' OR "valid_until" ~ '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE "order_confirmations" ADD CONSTRAINT "guard_order_confirmations_paid_date_date" CHECK ("paid_date" IS NULL OR "paid_date" = '' OR "paid_date" ~ '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE "order_confirmations" ADD CONSTRAINT "guard_order_confirmations_service_from_date" CHECK ("service_from" IS NULL OR "service_from" = '' OR "service_from" ~ '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE "order_confirmations" ADD CONSTRAINT "guard_order_confirmations_service_to_date" CHECK ("service_to" IS NULL OR "service_to" = '' OR "service_to" ~ '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE "order_confirmations" ADD CONSTRAINT "guard_order_confirmations_po_date_date" CHECK ("po_date" IS NULL OR "po_date" = '' OR "po_date" ~ '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE "order_confirmations" ADD CONSTRAINT "guard_order_confirmations_service_order" CHECK ("service_from" IS NULL OR "service_from" = '' OR "service_to" IS NULL OR "service_to" = '' OR "service_to" >= "service_from");
CREATE FUNCTION "guard_order_confirmations_offer_id_ref_chk"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW."offer_id" IS NOT NULL AND btrim(CAST(NEW."offer_id" AS TEXT), E' \t\n\r\f\v') <> '') AND NOT EXISTS (SELECT 1 FROM "offers" WHERE "id" = NEW."offer_id") AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "offer_id" IS NOT DISTINCT FROM NEW."offer_id") THEN
    RAISE EXCEPTION 'permita38:ref.dangling' USING ERRCODE = '23503';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER "guard_order_confirmations_offer_id_ref_ins" BEFORE INSERT ON "order_confirmations" FOR EACH ROW EXECUTE FUNCTION "guard_order_confirmations_offer_id_ref_chk"();
CREATE TRIGGER "guard_order_confirmations_offer_id_ref_upd" BEFORE UPDATE OF "offer_id" ON "order_confirmations" FOR EACH ROW
WHEN (OLD."offer_id" IS DISTINCT FROM NEW."offer_id") EXECUTE FUNCTION "guard_order_confirmations_offer_id_ref_chk"();
CREATE FUNCTION "guard_order_confirmations_offer_id_ref_use"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM "order_confirmations" WHERE "offer_id" = OLD."id") THEN
    RAISE EXCEPTION 'permita38:ref.in_use' USING ERRCODE = '23503';
  END IF;
  RETURN OLD;
END;
$$;
CREATE TRIGGER "guard_order_confirmations_offer_id_ref_del" BEFORE DELETE ON "offers" FOR EACH ROW EXECUTE FUNCTION "guard_order_confirmations_offer_id_ref_use"();
CREATE FUNCTION "guard_order_confirmations_customer_id_ref_chk"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW."customer_id" IS NOT NULL AND btrim(CAST(NEW."customer_id" AS TEXT), E' \t\n\r\f\v') <> '') AND NOT EXISTS (SELECT 1 FROM "customers" WHERE "id" = NEW."customer_id") AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "customer_id" IS NOT DISTINCT FROM NEW."customer_id") THEN
    RAISE EXCEPTION 'permita38:ref.dangling' USING ERRCODE = '23503';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER "guard_order_confirmations_customer_id_ref_ins" BEFORE INSERT ON "order_confirmations" FOR EACH ROW EXECUTE FUNCTION "guard_order_confirmations_customer_id_ref_chk"();
CREATE TRIGGER "guard_order_confirmations_customer_id_ref_upd" BEFORE UPDATE OF "customer_id" ON "order_confirmations" FOR EACH ROW
WHEN (OLD."customer_id" IS DISTINCT FROM NEW."customer_id") EXECUTE FUNCTION "guard_order_confirmations_customer_id_ref_chk"();
CREATE FUNCTION "guard_order_confirmations_customer_id_ref_use"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM "order_confirmations" WHERE "customer_id" = OLD."id") THEN
    RAISE EXCEPTION 'permita38:ref.in_use' USING ERRCODE = '23503';
  END IF;
  RETURN OLD;
END;
$$;
CREATE TRIGGER "guard_order_confirmations_customer_id_ref_del" BEFORE DELETE ON "customers" FOR EACH ROW EXECUTE FUNCTION "guard_order_confirmations_customer_id_ref_use"();
CREATE FUNCTION "guard_order_confirmations_project_id_ref_chk"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW."project_id" IS NOT NULL AND btrim(CAST(NEW."project_id" AS TEXT), E' \t\n\r\f\v') <> '') AND NOT EXISTS (SELECT 1 FROM "projects" WHERE "id" = NEW."project_id") AND NOT EXISTS (SELECT 1 FROM "order_confirmations" WHERE "id" = NEW."id" AND "project_id" IS NOT DISTINCT FROM NEW."project_id") THEN
    RAISE EXCEPTION 'permita38:ref.dangling' USING ERRCODE = '23503';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER "guard_order_confirmations_project_id_ref_ins" BEFORE INSERT ON "order_confirmations" FOR EACH ROW EXECUTE FUNCTION "guard_order_confirmations_project_id_ref_chk"();
CREATE TRIGGER "guard_order_confirmations_project_id_ref_upd" BEFORE UPDATE OF "project_id" ON "order_confirmations" FOR EACH ROW
WHEN (OLD."project_id" IS DISTINCT FROM NEW."project_id") EXECUTE FUNCTION "guard_order_confirmations_project_id_ref_chk"();
CREATE FUNCTION "guard_order_confirmations_project_id_ref_use"() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM "order_confirmations" WHERE "project_id" = OLD."id") THEN
    RAISE EXCEPTION 'permita38:ref.in_use' USING ERRCODE = '23503';
  END IF;
  RETURN OLD;
END;
$$;
CREATE TRIGGER "guard_order_confirmations_project_id_ref_del" BEFORE DELETE ON "projects" FOR EACH ROW EXECUTE FUNCTION "guard_order_confirmations_project_id_ref_use"();
ALTER TABLE "offers" ADD CONSTRAINT "guard_offers_po_attachment_implies" CHECK (NOT COALESCE((COALESCE(("po_attachment" IS NOT NULL AND btrim(CAST("po_attachment" AS TEXT), E' \t\n\r\f\v') <> ''), FALSE) AND NOT COALESCE(("po_number" IS NOT NULL AND btrim(CAST("po_number" AS TEXT), E' \t\n\r\f\v') <> ''), FALSE)), FALSE));
ALTER TABLE "invoices" ADD CONSTRAINT "guard_invoices_po_attachment_implies" CHECK (NOT COALESCE((COALESCE(("po_attachment" IS NOT NULL AND btrim(CAST("po_attachment" AS TEXT), E' \t\n\r\f\v') <> ''), FALSE) AND NOT COALESCE(("po_number" IS NOT NULL AND btrim(CAST("po_number" AS TEXT), E' \t\n\r\f\v') <> ''), FALSE)), FALSE));
ALTER TABLE "order_confirmations" ADD CONSTRAINT "guard_order_confirmations_po_attachment_implies" CHECK (NOT COALESCE((COALESCE(("po_attachment" IS NOT NULL AND btrim(CAST("po_attachment" AS TEXT), E' \t\n\r\f\v') <> ''), FALSE) AND NOT COALESCE(("po_number" IS NOT NULL AND btrim(CAST("po_number" AS TEXT), E' \t\n\r\f\v') <> ''), FALSE)), FALSE));
