-- migration: cfee8235
-- requires: 7ca84bdc
-- permitA38 migration: order_confirmations (mariadb)

-- 1. schema: the customer's PO on offers and invoices, and the new table
ALTER TABLE `offers` ADD COLUMN `po_number` VARCHAR(255);
ALTER TABLE `offers` ADD COLUMN `po_date` VARCHAR(255);
ALTER TABLE `offers` ADD COLUMN `po_attachment` VARCHAR(255);
ALTER TABLE `invoices` ADD COLUMN `po_number` VARCHAR(255);
ALTER TABLE `invoices` ADD COLUMN `po_date` VARCHAR(255);
ALTER TABLE `invoices` ADD COLUMN `po_attachment` VARCHAR(255);
ALTER TABLE `templates` ADD COLUMN `intro_order_confirmation` LONGTEXT;
ALTER TABLE `templates` ADD COLUMN `outro_order_confirmation` LONGTEXT;
CREATE TABLE `order_confirmations` (
    `id` VARCHAR(32) PRIMARY KEY,
    `created` BIGINT,
    `updated` BIGINT,
    `number` VARCHAR(255),
    `customer_id` VARCHAR(32),
    `project_id` VARCHAR(32),
    `status` VARCHAR(255),
    `date` VARCHAR(255),
    `due_date` VARCHAR(255),
    `valid_until` VARCHAR(255),
    `paid_date` VARCHAR(255),
    `service_from` VARCHAR(255),
    `service_to` VARCHAR(255),
    `title` VARCHAR(255),
    `reference` VARCHAR(255),
    `template_id` VARCHAR(255),
    `language` VARCHAR(255),
    `intro` LONGTEXT,
    `outro` LONGTEXT,
    `notes` LONGTEXT,
    `vat_rate` DOUBLE,
    `lines` LONGTEXT,
    `plan` LONGTEXT,
    `offer_id` VARCHAR(32),
    `po_number` VARCHAR(255),
    `po_date` VARCHAR(255),
    `po_attachment` VARCHAR(255),
    `imported` TINYINT(1),
    `original_number` VARCHAR(255),
    `external_id` VARCHAR(255),
    `import_batch` VARCHAR(255),
    `totals_unverified` TINYINT(1),
    `original_pdf` VARCHAR(255),
    `extra` LONGTEXT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
CREATE INDEX `idx_order_confirmations_status` ON `order_confirmations` (`status`);
CREATE INDEX `idx_order_confirmations_customer` ON `order_confirmations` (`customer_id`);
CREATE INDEX `idx_order_confirmations_number` ON `order_confirmations` (`number`);
CREATE INDEX `idx_order_confirmations_project` ON `order_confirmations` (`project_id`);

-- 2. guards: generated from core/repository/schema.py GUARDS by Dialect.guard_sql (a test keeps them equal)
ALTER TABLE `order_confirmations` ADD COLUMN `number_key` VARCHAR(255) AS (NULLIF(`number`, '')) VIRTUAL;
CREATE UNIQUE INDEX `guard_order_confirmations_number_unique` ON `order_confirmations` (`number_key`);
ALTER TABLE `invoices` ADD CONSTRAINT `guard_invoices_po_date_date` CHECK (`po_date` IS NULL OR `po_date` = '' OR `po_date` REGEXP '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE `offers` ADD CONSTRAINT `guard_offers_po_date_date` CHECK (`po_date` IS NULL OR `po_date` = '' OR `po_date` REGEXP '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE `order_confirmations` ADD CONSTRAINT `guard_order_confirmations_date_date` CHECK (`date` IS NULL OR `date` = '' OR `date` REGEXP '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE `order_confirmations` ADD CONSTRAINT `guard_order_confirmations_due_date_date` CHECK (`due_date` IS NULL OR `due_date` = '' OR `due_date` REGEXP '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE `order_confirmations` ADD CONSTRAINT `guard_order_confirmations_valid_until_date` CHECK (`valid_until` IS NULL OR `valid_until` = '' OR `valid_until` REGEXP '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE `order_confirmations` ADD CONSTRAINT `guard_order_confirmations_paid_date_date` CHECK (`paid_date` IS NULL OR `paid_date` = '' OR `paid_date` REGEXP '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE `order_confirmations` ADD CONSTRAINT `guard_order_confirmations_service_from_date` CHECK (`service_from` IS NULL OR `service_from` = '' OR `service_from` REGEXP '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE `order_confirmations` ADD CONSTRAINT `guard_order_confirmations_service_to_date` CHECK (`service_to` IS NULL OR `service_to` = '' OR `service_to` REGEXP '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE `order_confirmations` ADD CONSTRAINT `guard_order_confirmations_po_date_date` CHECK (`po_date` IS NULL OR `po_date` = '' OR `po_date` REGEXP '^[0-9]{4}-[01][0-9]-[0-3][0-9]$');
ALTER TABLE `order_confirmations` ADD CONSTRAINT `guard_order_confirmations_service_order` CHECK (`service_from` IS NULL OR `service_from` = '' OR `service_to` IS NULL OR `service_to` = '' OR `service_to` >= `service_from`);
CREATE TRIGGER `guard_order_confirmations_offer_id_ref_ins` BEFORE INSERT ON `order_confirmations` FOR EACH ROW
BEGIN
  IF (NEW.`offer_id` IS NOT NULL AND NEW.`offer_id` NOT REGEXP '^[\\x20\\x09-\\x0d]*$') AND NOT EXISTS (SELECT 1 FROM `offers` WHERE `id` = NEW.`offer_id`) AND NOT EXISTS (SELECT 1 FROM `order_confirmations` WHERE `id` = NEW.`id` AND `offer_id` <=> NEW.`offer_id`) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'permita38:ref.dangling'; END IF;
END;
CREATE TRIGGER `guard_order_confirmations_offer_id_ref_upd` BEFORE UPDATE ON `order_confirmations` FOR EACH ROW
BEGIN
  IF NOT (OLD.`offer_id` <=> NEW.`offer_id`) AND (NEW.`offer_id` IS NOT NULL AND NEW.`offer_id` NOT REGEXP '^[\\x20\\x09-\\x0d]*$') AND NOT EXISTS (SELECT 1 FROM `offers` WHERE `id` = NEW.`offer_id`) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'permita38:ref.dangling'; END IF;
END;
CREATE TRIGGER `guard_order_confirmations_offer_id_ref_del` BEFORE DELETE ON `offers` FOR EACH ROW
BEGIN
  IF EXISTS (SELECT 1 FROM `order_confirmations` WHERE `offer_id` = OLD.`id`) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'permita38:ref.in_use'; END IF;
END;
CREATE TRIGGER `guard_order_confirmations_customer_id_ref_ins` BEFORE INSERT ON `order_confirmations` FOR EACH ROW
BEGIN
  IF (NEW.`customer_id` IS NOT NULL AND NEW.`customer_id` NOT REGEXP '^[\\x20\\x09-\\x0d]*$') AND NOT EXISTS (SELECT 1 FROM `customers` WHERE `id` = NEW.`customer_id`) AND NOT EXISTS (SELECT 1 FROM `order_confirmations` WHERE `id` = NEW.`id` AND `customer_id` <=> NEW.`customer_id`) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'permita38:ref.dangling'; END IF;
END;
CREATE TRIGGER `guard_order_confirmations_customer_id_ref_upd` BEFORE UPDATE ON `order_confirmations` FOR EACH ROW
BEGIN
  IF NOT (OLD.`customer_id` <=> NEW.`customer_id`) AND (NEW.`customer_id` IS NOT NULL AND NEW.`customer_id` NOT REGEXP '^[\\x20\\x09-\\x0d]*$') AND NOT EXISTS (SELECT 1 FROM `customers` WHERE `id` = NEW.`customer_id`) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'permita38:ref.dangling'; END IF;
END;
CREATE TRIGGER `guard_order_confirmations_customer_id_ref_del` BEFORE DELETE ON `customers` FOR EACH ROW
BEGIN
  IF EXISTS (SELECT 1 FROM `order_confirmations` WHERE `customer_id` = OLD.`id`) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'permita38:ref.in_use'; END IF;
END;
CREATE TRIGGER `guard_order_confirmations_project_id_ref_ins` BEFORE INSERT ON `order_confirmations` FOR EACH ROW
BEGIN
  IF (NEW.`project_id` IS NOT NULL AND NEW.`project_id` NOT REGEXP '^[\\x20\\x09-\\x0d]*$') AND NOT EXISTS (SELECT 1 FROM `projects` WHERE `id` = NEW.`project_id`) AND NOT EXISTS (SELECT 1 FROM `order_confirmations` WHERE `id` = NEW.`id` AND `project_id` <=> NEW.`project_id`) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'permita38:ref.dangling'; END IF;
END;
CREATE TRIGGER `guard_order_confirmations_project_id_ref_upd` BEFORE UPDATE ON `order_confirmations` FOR EACH ROW
BEGIN
  IF NOT (OLD.`project_id` <=> NEW.`project_id`) AND (NEW.`project_id` IS NOT NULL AND NEW.`project_id` NOT REGEXP '^[\\x20\\x09-\\x0d]*$') AND NOT EXISTS (SELECT 1 FROM `projects` WHERE `id` = NEW.`project_id`) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'permita38:ref.dangling'; END IF;
END;
CREATE TRIGGER `guard_order_confirmations_project_id_ref_del` BEFORE DELETE ON `projects` FOR EACH ROW
BEGIN
  IF EXISTS (SELECT 1 FROM `order_confirmations` WHERE `project_id` = OLD.`id`) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'permita38:ref.in_use'; END IF;
END;
ALTER TABLE `offers` ADD CONSTRAINT `guard_offers_po_attachment_implies` CHECK (NOT COALESCE((COALESCE((`po_attachment` IS NOT NULL AND `po_attachment` NOT REGEXP '^[\\x20\\x09-\\x0d]*$'), 0) AND NOT COALESCE((`po_number` IS NOT NULL AND `po_number` NOT REGEXP '^[\\x20\\x09-\\x0d]*$'), 0)), 0));
ALTER TABLE `invoices` ADD CONSTRAINT `guard_invoices_po_attachment_implies` CHECK (NOT COALESCE((COALESCE((`po_attachment` IS NOT NULL AND `po_attachment` NOT REGEXP '^[\\x20\\x09-\\x0d]*$'), 0) AND NOT COALESCE((`po_number` IS NOT NULL AND `po_number` NOT REGEXP '^[\\x20\\x09-\\x0d]*$'), 0)), 0));
ALTER TABLE `order_confirmations` ADD CONSTRAINT `guard_order_confirmations_po_attachment_implies` CHECK (NOT COALESCE((COALESCE((`po_attachment` IS NOT NULL AND `po_attachment` NOT REGEXP '^[\\x20\\x09-\\x0d]*$'), 0) AND NOT COALESCE((`po_number` IS NOT NULL AND `po_number` NOT REGEXP '^[\\x20\\x09-\\x0d]*$'), 0)), 0));
