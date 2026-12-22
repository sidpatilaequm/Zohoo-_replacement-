-- =====================================================================
-- Aequm Billing v5.6 — Remove Tour Partner demo/seed tenant
-- =====================================================================

USE aequm_billing;

SET @tp_id = (SELECT id FROM tenants WHERE name = 'Tour Partner' LIMIT 1);

SET FOREIGN_KEY_CHECKS = 0;
DELETE FROM user_roles WHERE tenant_id = @tp_id;
DELETE FROM tenants WHERE id = @tp_id;
SET FOREIGN_KEY_CHECKS = 1;
