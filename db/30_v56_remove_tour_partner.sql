-- =====================================================================
-- Aequm Billing v5.6 — Remove Tour Partner demo/seed tenant
-- =====================================================================

USE aequm_billing;

DELETE FROM tenants WHERE name = 'Tour Partner';
