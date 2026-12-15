-- Hosted migration: math_evidence_seed_dataset_import_timeout_v1.
-- The enriched taxonomy increases a legitimate batch import beyond the API
-- authenticator's default 8s. Keep a bounded exemption on this service-only RPC.
-- Apply after mixed_dataset_store_performance.sql on existing installations.
-- No role-wide timeout, function body, validation, table or grants are changed.
alter function public.math_store_dataset(jsonb) set statement_timeout = '45s';
notify pgrst, 'reload schema';
