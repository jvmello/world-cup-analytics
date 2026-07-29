-- Schema `core`: identidade interna própria do projeto, independente do
-- TheStatsAPI (ou de qualquer fonte futura, ex. StatsBomb).
--
-- Diferente de `gold.*`, este schema NÃO é truncado/recriado pelo rebuild
-- do serving (`make thestatsapi-serving`) — é um registro persistente e
-- aditivo: uma vez que um team/player/match ganha um internal_id, ele nunca
-- muda, mesmo que o gold seja reconstruído do zero a partir do bronze.
--
-- `core.teams`/`core.players` não têm edition_year: são a entidade "crua"
-- (a seleção/o jogador), não a participação numa edição específica. Isso
-- deixa o modelo pronto para quando o mesmo id de uma fonte reaparecer em
-- outra edição (vira o mesmo internal_id automaticamente via
-- core.external_ids). `core.matches` carrega edition_year porque uma
-- partida pertence inerentemente a uma única edição.
--
-- Ver specs/018-internal-ids/ para o desenho completo e a justificativa do
-- match_key ('{ano}-{numero_oficial}', ex. '2022-64').

CREATE SCHEMA IF NOT EXISTS core;

CREATE TABLE IF NOT EXISTS core.teams (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    display_name TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS core.players (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    display_name TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS core.matches (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    edition_year INTEGER NOT NULL,
    match_key TEXT,
    official_match_number INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (match_key)
);

CREATE TABLE IF NOT EXISTS core.external_ids (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    entity_type TEXT NOT NULL,
    internal_id BIGINT NOT NULL,
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source, entity_type, external_id)
);

CREATE INDEX IF NOT EXISTS idx_external_ids_lookup
    ON core.external_ids (entity_type, internal_id);

-- Calendário oficial pré-torneio (referência estática versionada em
-- docs/world_cup_2026_official_schedule.csv), usado só para derivar
-- match_key via join por (venue, data local) — nunca é lido em runtime
-- pela API.
CREATE TABLE IF NOT EXISTS core.official_schedule (
    edition_year INTEGER NOT NULL,
    official_match_number INTEGER NOT NULL,
    stage TEXT,
    group_name TEXT,
    match_date DATE,
    venue_name TEXT,
    venue_city TEXT,
    team_a TEXT,
    team_b TEXT,
    PRIMARY KEY (edition_year, official_match_number)
);
