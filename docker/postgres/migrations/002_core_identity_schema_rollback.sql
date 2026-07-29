-- Rollback de 002_core_identity_schema.sql.
-- Seguro: `core` é aditivo e não é referenciado por nenhuma FK formal em
-- gold.*/ingestion.* (ver 003 — as colunas *_internal_id lá dependem dos
-- ids gerados aqui, então rode o rollback de 003 antes deste).

DROP SCHEMA IF EXISTS core CASCADE;
