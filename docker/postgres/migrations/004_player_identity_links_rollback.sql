-- Rollback de 004_player_identity_links.sql.
-- Seguro: a tabela é aditiva, referenciada por nada além de si mesma, e
-- nenhuma leitura em core.players/core.external_ids depende dela existir.

DROP TABLE IF EXISTS core.player_identity_links;
