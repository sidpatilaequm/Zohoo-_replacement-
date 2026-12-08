-- =====================================================================
-- Aequm Billing v5.4 — financial statements, TDS projection and GST
-- reconciliation
--
-- 1. fin_years                    a financial year kept on the Financial
--                                 Statements screen: whether its figures
--                                 are audited, and the assumptions used
--                                 to project it (JSON)
-- 2. fin_values                   one statement line of an entered year
--                                 (balance sheet, profit and loss, cash
--                                 flow), in rupees
-- 3. fin_journals                 manual journals for the year built from
--                                 the books
-- 4. vendors.fs_line              the statement line a vendor's invoices
--    expense_heads.fs_line        and an expense head are booked to
-- 5. stmt_txn_links.govt_kind     adds ITAX (income tax: advance tax and
--                                 self-assessment tax)
-- 6. group_perms                  the new screen (finstmt) is given to
--                                 every group that already has Reports
--
-- Run after 27_v53_bank_vendor_advance_and_govt_credit.sql. Additive and
-- safe to run more than once. Nothing existing is changed or removed.
-- Take a backup first, as for every migration.
-- =====================================================================

USE aequm_billing;

-- ------------------------------------------------------------ 1. fin_years
CREATE TABLE IF NOT EXISTS fin_years (
  tenant_id   INT          NOT NULL,
  fy          VARCHAR(9)   NOT NULL,
  basis       ENUM('AUDITED','PROVISIONAL') NOT NULL DEFAULT 'AUDITED',
  notes       VARCHAR(400) NULL,
  assumptions TEXT         NULL,
  updated_by  VARCHAR(120) NULL,
  updated_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (tenant_id, fy),
  CONSTRAINT fk_finy_t FOREIGN KEY (tenant_id) REFERENCES tenants(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ----------------------------------------------------------- 2. fin_values
CREATE TABLE IF NOT EXISTS fin_values (
  id        INT           NOT NULL AUTO_INCREMENT,
  tenant_id INT           NOT NULL,
  fy        VARCHAR(9)    NOT NULL,
  line_code VARCHAR(40)   NOT NULL,
  amount    DECIMAL(18,2) NOT NULL DEFAULT 0,
  PRIMARY KEY (id),
  UNIQUE KEY uq_finval (tenant_id, fy, line_code),
  CONSTRAINT fk_finv_t FOREIGN KEY (tenant_id) REFERENCES tenants(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- --------------------------------------------------------- 3. fin_journals
CREATE TABLE IF NOT EXISTS fin_journals (
  id         INT           NOT NULL AUTO_INCREMENT,
  tenant_id  INT           NOT NULL,
  jdate      DATE          NOT NULL,
  dr_line    VARCHAR(40)   NOT NULL,
  cr_line    VARCHAR(40)   NOT NULL,
  amount     DECIMAL(18,2) NOT NULL,
  note       VARCHAR(200)  NULL,
  created_by VARCHAR(120)  NULL,
  created_at DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY ix_finj (tenant_id, jdate),
  CONSTRAINT fk_finj_t FOREIGN KEY (tenant_id) REFERENCES tenants(id) ON DELETE CASCADE,
  CONSTRAINT finj_amt CHECK (amount > 0),
  CONSTRAINT finj_sides CHECK (dr_line <> cr_line)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ------------------------------------------------------- 4. mapping columns
SET @sql = (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE vendors ADD COLUMN fs_line VARCHAR(40) NULL',
    'SELECT 1')
  FROM information_schema.columns
  WHERE table_schema = DATABASE() AND table_name = 'vendors' AND column_name = 'fs_line'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql = (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE expense_heads ADD COLUMN fs_line VARCHAR(40) NULL',
    'SELECT 1')
  FROM information_schema.columns
  WHERE table_schema = DATABASE() AND table_name = 'expense_heads' AND column_name = 'fs_line'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql = (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE hsn_codes ADD COLUMN fs_line VARCHAR(40) NULL',
    'SELECT 1')
  FROM information_schema.columns
  WHERE table_schema = DATABASE() AND table_name = 'hsn_codes' AND column_name = 'fs_line'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql = (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE materials ADD COLUMN fs_line VARCHAR(40) NULL',
    'SELECT 1')
  FROM information_schema.columns
  WHERE table_schema = DATABASE() AND table_name = 'materials' AND column_name = 'fs_line'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql = (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE employees ADD COLUMN fs_line VARCHAR(40) NULL',
    'SELECT 1')
  FROM information_schema.columns
  WHERE table_schema = DATABASE() AND table_name = 'employees' AND column_name = 'fs_line'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql = (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE stmt_accounts ADD COLUMN fs_line VARCHAR(40) NULL',
    'SELECT 1')
  FROM information_schema.columns
  WHERE table_schema = DATABASE() AND table_name = 'stmt_accounts' AND column_name = 'fs_line'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql = (
  SELECT IF(COUNT(*) = 0,
    'ALTER TABLE directors ADD COLUMN fs_line VARCHAR(40) NULL',
    'SELECT 1')
  FROM information_schema.columns
  WHERE table_schema = DATABASE() AND table_name = 'directors' AND column_name = 'fs_line'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- ------------------------------------------------------------ 5. govt_kind
ALTER TABLE stmt_txn_links
  MODIFY govt_kind ENUM('GST','TDS','PF','ESI','OTHER','ITAX') NULL;

-- ---------------------------------------------------------- 6. permission
-- Whoever can open Reports can open Financial Statements. Change it per
-- group under Users and Access afterwards.
INSERT IGNORE INTO group_perms (group_id, perm)
SELECT gp.group_id, 'finstmt' FROM group_perms gp WHERE gp.perm = 'reports';
