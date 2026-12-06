-- Vínculo manual de identidade entre jogadores de fontes diferentes (ex.:
-- Messi tem um core.players.id na StatsBomb e OUTRO no TheStatsAPI — este
-- registro é o que diz "esses dois ids são a mesma pessoa").
--
-- Aditivo e independente de core.players/core.external_ids: NENHUM
-- internal_id existente é reescrito ou mesclado. `identity.py`/
-- `_resolve_or_create_simple` continua criando um internal_id por
-- (source, external_id) exatamente como hoje — este vínculo é uma camada
-- extra, só consultada em leitura (ver GoldPayloadRepository.other_edition_appearances).
--
-- Nenhuma linha nasce 'confirmed': todo par entra como 'pending', gerado
-- por um script de sugestão por nome (src/identity_matching.py), e só um
-- humano (via a fila de revisão) pode confirmar ou rejeitar. Ver
-- specs/020-player-identity-links/ (a ser criado) para o desenho completo.

CREATE TABLE IF NOT EXISTS core.player_identity_links (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    player_a_id BIGINT NOT NULL REFERENCES core.players (id),
    player_b_id BIGINT NOT NULL REFERENCES core.players (id),
    match_score NUMERIC,
    match_reason TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'confirmed', 'rejected')),
    reviewed_by TEXT,
    reviewed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (player_a_id < player_b_id),
    UNIQUE (player_a_id, player_b_id)
);

CREATE INDEX IF NOT EXISTS idx_player_identity_links_status
    ON core.player_identity_links (status);
