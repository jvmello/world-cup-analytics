# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).
A partir da v1.0.0, mudanças de DDL são versionadas em
`docker/postgres/migrations/` (ver `specs/017-v1-governanca/`).

## Não lançado

### Removido (2026-12-05)
- Menu e página "Finalizações e xG" (mostrava uma partida isolada por vez); o
  endpoint `/api/editions/{ano}/shots` e a capability `shots` continuam. O selo
  "Copa do Mundo Masculina/Feminina" e a linha "Arquivo da Copa do Mundo …" saíram
  do cabeçalho (o seletor já diz a edição; o rótulo segue no topo de cada página).

### Adicionado
- Logo oficial da StatsBomb instalada em `webapp/static/statsbomb-logo.png` (PNG com
  transparência fornecido pelo dono; reduzido de 5885 para 1400 px de largura, só
  escala). Aparece no rodapé das edições StatsBomb e em `/about`, sempre sobre uma
  placa branca e alinhada ao texto; o catálogo também aceita `.svg` e `.jpg`.
- Aviso dispensável "Novas edições disponíveis!" ao lado do seletor de edição
  (`index.html`/`app.js`): fechar grava no navegador a lista de edições já vistas
  (`wc.editions-notice-dismissed`), então só volta quando surgir uma edição nova.
- Gráficos de comparação (Jogadores e Seleções) ganharam rótulos nas pontas dos
  eixos, por métrica ("← menos gols" / "mais gols →"; em "xG cedido" e
  "finalizações sofridas" a ponta boa é a de baixo e fica em destaque). A nota
  que ficava numa coluna estreita à direita das abas só aparece onde explica algo
  que os eixos não dizem (linha de referência, leitura de canto) e foi para uma
  linha própria.
- Perfil de criação preenche a largura: até quatro listas Top 8 (passes para
  finalização, xA, cruzamentos **ou** passes progressivos conforme a edição,
  assistências). Rankings de jogadores e de seleções mostram todas as métricas da
  categoria em grade de 3 colunas, sem o seletor de métrica.
- 9 bandeiras que faltavam (Chile, China, Irlanda, Itália, Jamaica, Filipinas,
  Tailândia, Vietnã, Zâmbia; SVGs de `hjnilsson/country-flags`, domínio público)
  e um teste que falha se qualquer país conhecido pela UI ficar sem bandeira ou
  cor de seleção.
- Linhas de jogadores das edições StatsBomb passam a trazer, derivados das
  colunas existentes (`DataService._derive_player_rates`, sem tocar na ingestão):
  conversão, xG por finalização, gols − xG, métricas por 90 e ações defensivas.
  Antes, "Finalizações × Conversão", "Gols por 90 × xG por 90" e os rankings
  "Por 90"/"Conversão" apareciam vazios nas Copas passadas. A aba "Duelos × %
  ganhos" some quando a edição não tem duelos perdidos (a StatsBomb não traz).
- Skins refeitos de 2018, 2019 e 2023 a partir das referências visuais enviadas
  (`styles.css`): **2018** passa a usar o vermelho da barra de placar da
  transmissão (`#8a0000`) e texto branco (aba ativa em faixa vermelha, pílula do
  placar, minutos de gol, filete vermelho no cabeçalho); **2019** (pôster oficial)
  fica em índigo com faixas diagonais pontilhadas, acento ciano, destaque laranja
  e o fio de néon sob a navegação; **2023** (logo) fica em preto com texto
  creme, acento limão, destaque laranja e a faixa de cinco cores do bloco
  "AU NZ 2023". Verificado no navegador: 0 textos abaixo de 4,5:1 (3:1 em texto
  grande) em início, competição, partidas, detalhe da partida, jogadores e
  seleções das três edições, e sem overflow a 390 px.
- Novo token `--score-pill-text` (padrão = `--score-pill-bg`): `--score-pill-bg`
  agora é só o PREENCHIMENTO (pílulas, abas ativas, barras) e `--score-pill-fg` o
  texto por cima; texto, traço, borda e anel de foco usam `--score-pill-text`.
  Era necessário porque o vermelho escuro do 2018 não é legível sobre o azul
  (1,8:1). 2022 e 2026 resolvem os mesmos valores de antes.
- Homologação de edições (`webapp/editions.py`): só edições listadas em
  `HOMOLOGATED_EDITIONS` (hoje 2018, 2019, 2022, 2023 e 2026) existem para o
  site — catálogo, todas as rotas `/api/editions/{ano}/...` e as páginas
  `/{ano}` da SPA respondem **404** para qualquer outro ano (1958–1990, que são
  amostras parciais, ficam fora mesmo com dado em disco/Postgres). Homologar uma
  edição é um ato por edição: edição **completa** (total em `EXPECTED_MATCHES`),
  **estilo feito à mão** (`body[data-skin="<ano>"]` em `styles.css` + ano em
  `styledEditions` no `app.js`) e o ano em `HOMOLOGATED_EDITIONS`;
  `tests/test_edition_homologation.py` falha se um ano homologado não tiver o
  estilo ou o total de partidas. A 2018 entra homologada com skin tirado da capa
  do programa oficial (azul-royal, vermelho do troféu, dourado) e as bandeiras
  que faltavam (Islândia, Peru, Rússia, Nigéria). `DataService`/`create_app`
  aceitam `homologated_editions` (só para testes com anos fora do manifesto).
  O 404 de `/{ano}` mantém o **status HTTP 404** (robôs e links), mas serve o
  app e o front renderiza "Edição não disponível" com as edições disponíveis
  como saída (cabeçalho, seletor e rodapé da edição padrão), em vez de JSON cru.
  A 2018 ainda precisa de ingestão no Postgres para ir a produção
  (`statsbomb-serving YEAR=2018`) e do calendário oficial em `docs/`.
- Vínculo de identidade de jogador entre fontes/edições (ex.: Messi na
  StatsBomb 2022 e na TheStatsAPI 2026): nova tabela `core.player_identity_links`
  (`docker/postgres/migrations/004_player_identity_links.sql`), script de
  sugestão por similaridade de nome `src/identity_matching.py`
  (`make identity-matching-candidates`) e uma fila de revisão separada e
  desligada por padrão (`/identity-review`, flag `ENABLE_IDENTITY_REVIEW`,
  reaproveita `ADMIN_API_KEY`) — nenhum vínculo fica visível publicamente sem
  confirmação humana. `player_detail` agora expõe `other_editions` (só
  vínculos confirmados) e o perfil do jogador mostra "Também aparece em" com
  link direto pra outra edição. Nomes de jogador da StatsBomb agora preferem
  o apelido (`player_nickname`, já capturado mas não usado) sobre o nome
  legal completo, com o nome completo preservado em `full_name`.
- Detalhe de partida/seleção/jogador (`match_detail`/`team_detail`/
  `player_detail`/`profiles`) ganhou implementação genérica de verdade pra
  edições sem `gold.api_payloads` (StatsBomb) — antes retornavam
  `available: false` incondicionalmente, mesmo com dado pronto no substrato
  Postgres. Reaproveita `gold.matches`/`match_players`/`match_shots`/
  `players_agg`/`teams_agg` já existentes; radar/benchmarks/comparáveis
  ficam vazios (sem percentis cross-edição ainda) e a UI já degrada
  graciosamente nesse caso.
- Unificação visual entre edições: a Home/overview usa o mesmo template rico
  (KPIs, ranking de líderes de gols/xG/assistências, recorte do mata-mata,
  destaques) para todas as edições — antes só 2026 tinha essas seções,
  edições históricas caíam num resumo bem mais simples
  (`renderArchiveOverview`, removido). `DataService.overview()` (caminho
  genérico, usado por toda edição sem `gold.api_payloads`) ganhou
  `leaders.players.{goals,xg,assists}`, `leaders.teams.{xg,xg_difference,
  goals_for,xga}` e `knockout_summary.rounds` — computados a partir dos
  mesmos frames que já existiam (`teams_frame`/`players_frame`/
  `matches_frame`), sem criar uma segunda máquina de payloads. Métricas
  exclusivas da TheStatsAPI sem equivalente na StatsBomb (rating, impacto na
  partida, radar por posição) continuam de fora dessas 3 edições — mesmas
  telas e seções, não os mesmos números. Nomes de seleção femininas
  (StatsBomb 2019/2023) tiveram o sufixo " Women's"/" W" removido
  (`src/statsbomb/silver.py:_clean_team_name`) e alguns nomes normalizados
  pra bater com a convenção já usada (`Korea Republic`→`South Korea`,
  `China PR`→`China`, `Republic of Ireland`→`Ireland`) — CSVs de calendário
  oficial e o gold no Postgres foram regenerados. `StatsBombSeason` ganhou
  um campo `gender` ("men"/"women"), propagado até `/api/editions` — só o
  dado por enquanto, sem filtro/separação na UI (fica pra quando o acervo
  histórico cobrir os dois gêneros em mais edições). `countryMeta` (app.js)
  ganhou as seleções que só aparecem nessas 3 edições (Chile, China, Itália,
  Jamaica, Nigéria, Tailândia, Filipinas, Irlanda, Vietnã, Zâmbia) — sem
  bandeira própria ainda, cai no fallback de sigla já existente.
- Três novas edições via StatsBomb open data: 2019 (Copa do Mundo Feminina,
  França), 2022 (Copa do Mundo, Catar) e 2023 (Copa do Mundo Feminina,
  Austrália/Nova Zelândia) — pacote novo `src/statsbomb/` (bronze/silver em
  parquet, gold no mesmo Postgres `gold`/`core` da TheStatsAPI, resolvido
  pela mesma `identity.py` generalizada com `source="statsbomb"`).
  `gold.api_payloads` fica vazio de propósito pra essas edições — em vez de
  replicar o formato rico de payload do 2026 (radar/percentis/narrativa,
  sem equivalente nos dados abertos), `webapp/data_service.py` passou a
  ler o substrato Postgres através do mesmo caminho de frames genérico que
  já servia as 7 edições StatsBomb antigas (1958-2018) via parquet —
  `_gold_cutover_active(year)` virou dinâmico (checa se `gold.api_payloads`
  tem linhas) em vez de fixo em `year == 2026`. Calendário oficial FIFA por
  edição (`docs/world_cup_{2019,2022,2023}_official_schedule.csv`) gerado a
  partir dos próprios dados extraídos (data/estádio/times reais, ordem
  cronológica = numeração oficial), cross-checado contra rsssf.org antes de
  virar CSV — match_key resolvido pra 100% das partidas de 2022/2023 e
  50/52 de 2019. Seletor de edição reabilitado (estava com `disabled` fixo
  no HTML desde quando só 2026 tinha dado por trás — 2026 continua sendo o
  default); cada edição ganhou paleta própria e um selo "Copa do Mundo
  Feminina" quando aplicável; atribuição StatsBomb Open Data visível no
  rodapé e na página Sobre pras 3 edições novas (licença: uso não
  comercial). Bronze bruto mantido em disco (ponto de rollback). Dois bugs
  reais achados rodando a ingestão de verdade contra os dados de 2023: `pd
  .NA`/`NaN` é truthy em Python (`x or y` mantinha o NaN em vez de cair pro
  fallback, virando a string literal `"nan"` em `group_name`) e um jogo de
  mata-mata processado fora de ordem cronológica sobrescrevia o grupo real
  de um time pelo do adversário do mata-mata (Noruega/Inglaterra apareciam
  no grupo errado). `src/gold_schema.py` extraído de
  `src/thestatsapi/serving.py` (schema/staging/swap 100% agnóstico de
  fonte) pra ser compartilhado pelas duas fontes. Ver
  `specs/019-statsbomb-multi-edition/`.
- Identidade interna própria do projeto, independente do TheStatsAPI — schema
  `core` novo (`teams`, `players`, `matches`, `external_ids`,
  `official_schedule`), migrações `002_core_identity_schema.sql`/
  `003_add_internal_id_columns.sql` (com rollback). Cada partida ganha
  `match_key` (`{ano}-{numero_oficial}`, ex. `2026-7`), derivado por
  `(venue, data local ±1 dia)` contra o calendário oficial publicado
  (`docs/world_cup_2026_official_schedule.csv`) — o campo `matchday` do
  TheStatsAPI é a rodada, não o número oficial FIFA 1–104, então não podia
  virar a base do `match_key` (confirmado: Brasil x Marrocos é `matchday: 1`
  no TheStatsAPI, mas é a partida oficial nº 7). `src/thestatsapi/identity.py`
  resolve os ids a partir do substrato em memória do build (antes de
  qualquer escrita no gold) e substitui, **em todo payload da API — listagens
  e detalhe —, o id bruto do TheStatsAPI pelo id interno, sob o mesmo nome de
  campo** (`match_id`/`team_id`/`player_id`/`home_team_id`/`away_team_id`,
  incluindo o clube de origem do jogador — `club_team_id` — e variantes como
  `winner_id`/`eliminated_id` e `id` solto em lineups/comparáveis), mais
  `match_key` ao lado de `match_id`. **Nenhum id do TheStatsAPI aparece mais
  em resposta pública** — a tabela `core.external_ids` é a única ponte entre
  os dois espaços de id, e só é usada no servidor. Rotas de partida
  (`/api/editions/{year}/matches/{ref}`, `/players/{ref}`, `/teams/{ref}`)
  continuam aceitando `match_key`, id interno ou o id bruto legado no path
  (resolução no servidor, nunca exposta). Frontend (`app.js`) monta
  links/URLs direto com os ids que já vêm no payload — `routePath`/
  `profileHref`/`compareHref` só precisam de tradução para o `match_key`
  (via `indexIdentity`), já que team/player id já chegam como id interno.
  Dois bugs pegos só em teste teste real (não em unit test): (1) construir o
  payload mutando os dicts do substrato *in place* corrompia dados
  reaproveitados por outro endpoint no mesmo build (o "jogo a jogo" do
  perfil de jogador ficava sempre "indisponível") — corrigido com
  `copy.deepcopy` antes de enriquecer; (2) uma comparação `===` entre o id
  (agora número) e o parâmetro da URL (sempre string) quebrava a
  reconstrução do modo Comparar ao recarregar a página — corrigido com
  coerção via `String()`. Fora de escopo por ora: rechaveamento da curadoria
  admin (SQLite) e das tabelas de controle de ingestão — continuam pelo id
  bruto, ver `specs/018-internal-ids/`. Requer rebuild do gold.
- URL de partida dentro do app usa só o número oficial (`/2026/matches/104`),
  sem repetir o ano — o `match_key` completo (`2026-104`) continua sendo o
  identificador canônico (útil fora de um path já escopado por edição), a
  API só passou a aceitar o número puro como atalho, reconstruindo
  `{year}-{ref}` com o ano que já vem no path. De quebra, a Final (Argentina
  x Espanha) ganhou `match_key` (estava sem, porque o bundle `match_detail`
  dela no bronze não tem `venue` — o join principal por `(venue, data)` não
  tinha como casar): `_stamp_match_keys` ganhou um fallback por nome de fase
  quando o venue falta, válido só quando a fase ocorre uma única vez no
  campeonato ("Final", "Terceiro lugar") — sem isso o link dessa partida
  caía pro id interno bruto (`/2026/matches/50`) em vez do número oficial.
- Última partida sem `match_key` (oitavas Espanha x Áustria, mesmo problema
  de `venue` ausente no bronze, mas numa fase com várias partidas — o
  fallback por fase sozinho não desambigua) resolvida com um terceiro
  fallback: casar os placeholders de vaga do chaveamento
  ("Group H Winner"/"Group J Runner-up") do calendário oficial contra a
  classificação de grupo já calculada (`gold.standings`) — sem precisar de
  nenhum dado novo, já que Espanha (1º do grupo H) x Áustria (2º do grupo J)
  bate exatamente com a partida 84 do calendário. Não cobre "Group X/Y/Z 3º
  lugar" (depende de qual dos 12 terceiros se classifica) nem "Vencedor da
  partida N" (rodadas posteriores, dependem de outra partida já resolvida).
  **Bug pego na validação, corrigido antes de fechar**: a primeira versão
  desse fallback reconsultava candidatos pra **todas** as partidas a cada
  build, inclusive as já resolvidas — como o próprio número de uma partida
  já resolvida entra na lista de "números já usados", ela ficava sem
  candidato pra si mesma e o build inteiro regredia (chegou a zerar
  `match_key` de 103 das 104 partidas numa rodada intermediária). Corrigido
  pulando partidas que já têm `match_key` de um build anterior antes de
  entrar em qualquer busca de candidato.

### Corrigido (re-auditoria pré-deploy de 2026-12-05; 2026 e StatsBomb exigem rebuild do gold)
- **Perfil do jogador abria o corpo de OUTRO jogador** (2018: 17 casos, 2022: 19; ex.: cabeçalho Mbappé, corpo Bremer): o
  `player_id` bruto da StatsBomb colide com o `player_internal_id` de outra pessoa e a API resolve o número como ID interno.
  Perfil, perfil de seleção e modo Comparar agora chamam a API pelo ID interno (`apiEntityId`); a busca por ID da URL tenta o
  interno antes do bruto.
- Partidas/Início: mata-mata das edições StatsBomb mostrava "Grupo C" na final (o `group_name` de mata-mata é o grupo da
  seleção); o grupo só vale na fase de grupos (`matchGroupName`). 2026: o jogo de 3º lugar saía como "Fase de grupos" porque
  o provedor não manda `stage_name` — `_fallback_stage` reaproveita `_knockout_round` (**exige `thestatsapi.serving`**).
- Competição 2018: a aba "Melhores terceiros" (e "Classificado como melhor terceiro" para o Japão) só aparece quando o
  formato deixa passar 2+ terceiros; o Japão (fair play) agora é "Classificado no desempate".
- Números das edições StatsBomb ("4.234 xG", "657.7 min"), que em pt-BR leem-se como milhares, agora saem como `4,23`/`657,7`
  (`formatValue` converte strings decimais); "Influência 54.2" → "54,2"; "— no alvo" vazio some.
- Detalhe da partida: **gols contra** passam a constar da lista de gols do hero (credito ao adversário, "(contra)") — 30
  jogos tinham placar diferente da lista (**exige `statsbomb.serving --year N`**); a barra "Resumo / Visão geral / …" não
  tem mais links para seções que não existem; no celular (≤480 px) o placar vai para uma linha própria e não cobre mais o
  nome das seleções; "Visão geral da partida" tem barra única (abas + legenda) com a nota "menor é melhor" abaixo.
- Início: tile **Campeã** no resumo das edições encerradas; Competição: a final diz "França campeã, vencendo Croácia" (não "eliminou").
- Acessibilidade: anel de foco global (~20 componentes tinham `outline:none` e nada no lugar); anel do menu principal não é mais
  recortado; `aria-label` das linhas de partida traz o placar/pênaltis/fase; cabeçalho a 320 px sem rolagem horizontal;
  smooth-scroll respeita `prefers-reduced-motion`; contraste do "Encerrado" 2023 e do ":" do placar; a lista alternativa dos
  gráficos anuncia "primeiros 500 de N"; texto dos eixos dos scatters legível no celular.

### Corrigido (segunda leva da re-auditoria, 2026-12-05)
- Edições femininas: "197 jogadores", "Todos os jogadores", "Comparar com outro jogador"… agora saem no feminino
  (substantivo + artigos/pronomes que concordam; nomes de pessoas nunca são tocados). `/about` descreve todas as
  edições (antes só "Copa do Mundo 2026"). Resumo de Jogadores: "Gols (sem contra)" (a Home/Seleções contam os gols contra).
- Mata-mata (Competição): cartão com as duas seleções empilhadas e o placar à direita (os nomes eram cortados a ~40 px:
  "Argen…", "Inglat…") e quadro com tantas colunas quanto fases existem (5 nas edições sem Fase de 32; a coluna "Final"
  não nasce mais fora da tela). Início: avisa "Mostrando 4 de N jogos" por fase; links usam o `match_key` público
  (`knockout_summary` agora traz `match_key`; vale após o rebuild do gold).
- Partidas: nomes das seleções no calendário são texto (a linha inteira é UM link; antes um `<a>` aninhado engolia o
  clique e abria o perfil da seleção); jogos decididos nos pênaltis mostram "Pênaltis 4–3"; sem a linha "Status"
  quando tudo já foi encerrado; aba ativa da Competição centralizada no celular; Jogadores: filtros dobram num
  "Filtros" no celular. Título da aba do navegador com a edição e a partida/jogador; link "← Todas as partidas" no hero.
- Perfil de jogador nas edições StatsBomb: radar de desempenho sem benchmark (antes a aba Geral ficava sem radar), sem o
  rótulo "Comparativo: Média da posição" quando não há comparativo e sem a coluna "No alvo" toda em traços.
  Seleções: some a aba "Finalizações feitas × sofridas" quando a fonte não traz finalizações sofridas.
- Acessibilidade/legibilidade: nomes acessíveis em português ("Passes para finalização", "xA", "Distribuição de passes");
  bandeiras ao lado do nome são decorativas (o leitor de tela dizia "Bandeira de Bélgica Bélgica"); seletor de edição não
  carrega uma edição a cada seta do teclado (espera 0,7 s); bordas de campos/abas ≥3:1; pontos escuros do scatter com aro
  claro; piso de 10 px para texto de interface (havia 8 px em 36 regras); "Prognóstico" virou "Campanha até aqui".

### Corrigido (terceira leva: re-auditoria de copy e de dataviz, 2026-12-05; 2026 e StatsBomb exigem rebuild do gold)
- Dados falsos na tela: `number(null)` virava 0 e as edições StatsBomb mostravam "Finalizações sofridas: 0 chutes" para todas as
  seleções (ranking "menor é melhor" premiava o zero) — métrica ausente agora some do ranking e do seletor de produção
  coletiva; o veredito "Campanhas espelhadas" do Comparar seleções só aparece com ≥3 eixos em comum (antes contradizia o
  radar); o cartão do jogador na partida 2026 não escreve mais "null".
- Texto (pt-BR): decimais com vírgula e singular nos "Top impactos" 2026 ("0,35 xG", "1 ação defensiva"); a "História do jogo"
  2026 lista todos os gols (cortava em 3), não repete "e … e" e não se contradiz ("finalizou mais … embora tenha acertado
  menos o alvo"); concordância "1 ação/vitória/cobrança de pênalti" também em tooltips e rótulos SVG; sobras em inglês
  (Contrapressão, "Jogos sem sofrer gols", "Gráfico de dispersão indisponível", "Pos.", "Leitura do confronto"); rótulos de
  bastidor (Grupo de posição, Mínimo de minutos, "Precisão de passe"); "Última fase" quando o torneio acabou; rodapé do 2026
  cita a TheStatsAPI; glossário com Impacto, Momentum e VAR; posse com "%"; "Cidade do México"/"Filadélfia"; "Kick Off" →
  "Saída de bola"; um só aviso de estado vazio no Perfil e "Jogador/Seleção não encontrado"; URL desconhecida no navegador
  abre uma página 404 em português (a API segue devolvendo JSON); `<title>` estático sem o ano.
- Dispersões (Jogadores e Seleções): ticks redondos (1-2-2,5-5) em vez de "1,04 · 2,09 · 3,13", legenda dos eixos em HTML
  (as pontas "← menos / mais →" colidiam com os ticks: 3 a 6 colisões por gráfico, agora 0 em 31 gráficos), escala numérica
  também em xG criado × cedido, "Posse × precisão" sem base zero e, no celular, desenho em ~340 unidades (texto de ~10,8 px
  reais, antes 4–7 px). Mesmo tratamento no fluxo de xG (ticks de 15 min, rótulos de gol empilhados, eixo Y), momentum
  (eixo Y com unidade, "em cima/embaixo") e "Jogo a jogo" da seleção.
- Radar: rótulos longos ("Participação", "Progressão") não saem mais do cartão e a alternativa em texto fica abaixo do
  gráfico (cobria o eixo). Mata-mata: cada fase na ordem da chave real (Brasil × México → Brasil × Bélgica) e a coluna
  "Final" do 2026 cabe a 1440 px; cartões dizem "campeã"/"terceira colocada". Listas de barras com a mesma linha de base;
  "Finalizações por minuto" sem a bolinha de gol sobre o número; mapa de pressão com legendas HTML traduzidas e nota sobre a
  escala; rede de passes com sobrenome nos nós; estrelas de gol mantêm a cor do time; pênaltis StatsBomb com ✓/✗; nota quando
  o gráfico mostra menos gols que o placar (gol contra) e quando Gols/xG do topo diferem do mapa (Seleção › Finalizações).

### Corrigido (auditoria UI/UX de 2026-11-30 — Fase 1; requer rebuild do gold das edições StatsBomb)
- "Visão geral da partida": a legenda dos times (minúscula) ficava empilhada e colada
  sobre as abas de período (grandes) com a nota "menor é melhor" espremida entre
  elas. Agora é uma barra única (abas à esquerda, legenda à direita, mesma escala
  tipográfica) e a nota virou uma legenda própria abaixo; o 2026 (sem abas) mantém
  a legenda de largura total com divisor.
- "Caminho do mata-mata" (Home) mostra o placar das partidas encerradas no lugar
  de "Encerrado" repetido em toda linha, e os pênaltis ganham o placar da
  disputa ("Inglaterra nos pênaltis (4–3)").
- Cabeçalho do card de partida mostrava "FINALENCERRADO" colado nas edições
  que não são a 2026 (fase e situação são elementos irmãos sem espaço no HTML);
  `.score-meta > span` agora tem respiro e quebra de linha.
- **Disputa de pênaltis contada como jogo (StatsBomb, todas as edições)**: os chutes da
  disputa (`period` 5) entravam em gols, chutes, xG, xG flow, momentum e no gráfico de
  "mapa interativo" (a final de 2022, 3×3, mostrava "12 gols"; Messi tinha 9 gols em vez de 7),
  os eventos da disputa esticavam os "minutos jogados" além da prorrogação e o jogo ficava sem
  vencedor (Argentina 3–3 França aparecia como empate). `src/statsbomb/serving.py` agora roda
  tudo sobre o tempo de jogo, calcula `penalty_home_score`/`penalty_away_score`/`winner_name` e
  `decided_by` (`regulation`/`extra_time`/`penalties`, mesmo contrato do 2026) e guarda as
  cobranças só como linhas de `match_shots` (`payload.period == 5`). A API devolve `shootout_shots`
  e `went_to_extra_time` no detalhe da partida; o modo "Pênaltis" desenha tempo de jogo + disputa
  e mostra o placar da disputa. Sem DDL (o `period` já viajava no `payload`).
- "NaN" como texto na UI ("Posição: NaN", "Árbitro | NaN"): valores ausentes do pandas
  (`float('nan')`/`pd.NA`/`NaT`) eram gravados como a string `'NaN'` nas colunas TEXT do gold
  (`src/gold_schema.py::_pg_value` agora grava NULL).
- Jogadores que nunca entraram em campo (reservas não utilizados) apareciam como "4 jogos,
  0 min, 0 gols" com perfil completo e em todas as listas: `build_players_agg_rows` só agrega
  quem tem minutos, e "jogos" passa a contar partidas em que o jogador realmente jogou.
- Melhores terceiros de 2019: Nigéria, China, Brasil e Camarões apareciam como "Eliminado" apesar
  de terem jogado as oitavas (`best_thirds` vazio e "8 melhores" fixo no front). O backend deriva
  os terceiros que chegaram ao mata-mata (`best_thirds`, `best_third_slots`); o front usa o número
  de vagas do payload (2026 continua com 8).
- Duas semifinais de 2019 sem `match_key` (jogos em dias seguidos no mesmo estádio ficavam
  ambíguos com a tolerância de ±1 dia): o dia exato desempata (`identity._venue_date_candidates`).
- Partida inexistente (`/2022/matches/999999`) desenhava a casca "MANDANTE × VISITANTE" com cartões
  "em breve": agora mostra "Partida não encontrada" com link para a lista. O eyebrow padrão dos
  estados vazios deixou de ser "Em breve" (prometia dado que nunca virá) e virou "Indisponível".
- Contraste/legibilidade: placar do hero ilegível nas edições com pill clara (1,7–2,3:1);
  rótulos "NN' Gol" do xG flow pretos sobre fundo escuro; `.bar-rank`/posição com texto sobre o
  destaque; accent da 2019 (4,3:1); bolinhas de legenda mandante/visitante cinzas fora do 2026;
  mandante e visitante com a mesma cor (ou indistinguíveis em deuteranopia) em ~13% das
  partidas StatsBomb (`matchPalette` troca a cor do visitante); transbordo horizontal a 390 px
  (selo "Copa do Mundo Feminina", painéis de seleções); mapa de chutes do 2026 no mobile
  (metade ficava fora da tela).
- Acessibilidade: `<h1>` oculto no Início e no detalhe da partida; o foco vai para `<main>` após
  trocar de rota (caía no `<body>`); `aria-busy` não é mais liberado por uma navegação já
  substituída; a tela "Edição não disponível" é `role="status"`.

### Pendências da auditoria UI/UX fechadas (2026-12-01)
- **Minuto no padrão da súmula (StatsBomb)**: o `minute` da StatsBomb é o minuto *decorrido* (piso do relógio), então o
  pênalti do Messi aos 22:35 da final de 2022 aparecia como 22' (a súmula diz 23') e o acréscimo do 1º tempo como
  "47'" em vez de "45+2'". `statsbomb_minute_parts` (data_service) soma 1 e separa o acréscimo por período
  (45/90/105/120); chutes, fluxo de xG, eventos de ação e a história do jogo recebem `minute_label`, e os gols
  seguem o contrato do 2026 (`minute` base + `extra_time`). O front usa um único `clockLabel`. A disputa de pênaltis
  não tem minuto. Os gráficos continuam no relógio contínuo (não distorce o eixo).
- **Acessibilidade dos gráficos SVG**: um observador único (`improveChartAccessibility`) trata todo gráfico, inclusive
  os que se redesenham: acima de 6 marcadores interativos (mapa de chutes ~300, dispersão ~800) eles saem da ordem de Tab
  — os tooltips de mouse ficam — e a mesma informação vira uma lista em texto ("Ver os N pontos do gráfico em texto");
  até 6, o marcador ganha `role="img"` e o `<svg>` vira `group`. Na final de 2022 os pontos de Tab dentro de SVG caíram
  de ~378 para 2; `/2019/players` de ~800 para 8; zero `aria-label` sem role e zero `svg[role=img]` com filhos focáveis.
- **Painel lateral (drawer) é um modal de verdade**: o fundo fica `inert`, o Tab fica preso dentro (fallback p/ navegadores
  sem `inert`), Esc fecha e o foco volta ao gatilho. O seletor de edição avisa de antemão que a página muda ao escolher
  (WCAG 3.2.2) e o tooltip dos gráficos fecha com Esc (1.4.13).
- **Glossário**: seção "Glossário de siglas e termos" em `/about#glossario` (xG, xGA, Gols − xG, xA, PPDA, pressão e
  contrapressão, progressão, passes para finalização, Influência, conversão, por 90, clean sheets, percentil), link no
  rodapé e definição (hover) nos rótulos que carregam o termo (correspondência no início de rótulos curtos, nunca em prosa).
- **Atribuição StatsBomb**: a licença (cláusula 1.4) exige o **logo oficial**, que vem do Media Pack da StatsBomb (portal
  interativo — não dá para baixar por script e não foi imitado). O encaixe está pronto: solte `statsbomb-logo.svg` (ou
  `.png`/`.jpg`) em `webapp/static/`; `/api/editions` passa a trazer `assets.statsbomb_logo` e o logo aparece no rodapé das
  edições StatsBomb e em `/about`, sobre uma placa branca. Sem o arquivo nada é desenhado (e não há 404 no console).

### Fase 4 da auditoria UI/UX (2026-12-01) — novas visualizações
- **Produção por posição virou um campinho com mapa de calor**: as 14 posições do produto no lugar em que jogam
  (Goleiro, Zagueiro, Lateral e Ala esq./dir., Volante, Meio-campista central, Meia lateral esq./dir., Meia
  ofensivo, Ponta esq./dir. e Atacante — centroavante e segundo atacante são uma zona só). A intensidade da bolha
  é a produção da posição (por 90 minutos, ou total) na métrica escolhida; o ranking ao lado traz os nomes
  completos, o número de jogadores e serve de alternativa em texto. Funções que a fonte não diz o lado (o 2026
  costuma trazer só "Lateral"/"Ponta") aparecem nos dois flancos com anel tracejado e nota explicando.
  Calculado no front a partir de `items`, para todas as edições.
- **Donut para estatísticas com poucos rótulos**: `donutChart` substitui o antigo `pieChart` (que estava sem uso);
  `breakdownChart` usa donut até 5 rótulos (parte do corpo, situação com poucos tipos) e mantém a lista de barras
  acima disso. A legenda mantém valor absoluto e percentual. Valem para "Perfil das finalizações" (Jogadores),
  "Perfil coletivo" (Seleções) e o detalhamento do jogador. As edições StatsBomb passaram a enviar
  `shot_breakdowns` em `players` e `teams` (só tempo de jogo, sem a disputa de pênaltis) — antes só o 2026 tinha.
  O teste que protegia "barras no lugar de pizza" (spec 011/012) foi atualizado a esta decisão.
- **Jogador por jogo (detalhe da partida)**: "Detalhamento da atuação" com as estatísticas agrupadas (Passes,
  Condução e progressão, Defesa, Ataque, Goleiro — cada número só aparece se a fonte tem) e donuts de passes
  certos×errados (e duelos ganhos×perdidos quando existem); e um **mapa de calor das ações em campo** (grade
  40×27 suavizada, com texto alternativo por terço do campo), alternável com o mapa de ações individuais, com
  filtro por tipo (todas, passes, conduções, ações defensivas).

### Fase 3 da auditoria UI/UX (2026-12-01) — performance
- **Detalhe de partida StatsBomb: de ~5,4 s para ~0,9 s** (medido dentro do container, Postgres real). A causa
  era `substrate_rows` carregando **todos** os ~155 mil `match_events` da edição (3 s no banco + 2 s só montando
  `RealDictRow`) para ficar com algumas centenas de uma partida. Agora `substrate_rows(year, table, match_id=…)`
  filtra no SQL (as chaves primárias já começam por `(edition_year, match_id, …)`), usa cursor simples + `zip` no
  lugar de `RealDictCursor`, e as tabelas pequenas da edição (`matches`, `players_agg`, `teams_agg`, `standings`,
  `match_players`, `match_shots`…) têm cache de 60 s (`GOLD_SUBSTRATE_TTL_SECONDS`). `match_events` nunca é lido
  inteiro. Doubles de teste sem o parâmetro continuam funcionando.
- **Compressão**: `GZipMiddleware` (≥ 1 KB) — o detalhe de uma partida cai de 1,9 MB para ~170 KB na rede, `app.js`
  e `styles.css` de ~720 KB para uma fração. Se o Caddy também comprimir, ele só pula o que já vem comprimido.
- **Estáticos revalidáveis**: `Cache-Control: no-cache` (com ETag/Last-Modified do `StaticFiles`) no lugar de
  `no-store` — um deploy continua valendo na hora, mas um `app.js`/`styles.css` inalterado vira um 304. O HTML
  da SPA segue `no-store`.
- **Mapa de pressão (PNG)**: cache LRU em memória (48 imagens) por edição+partida — a repetição cai de 4–6 s para
  ~20 ms; menos níveis de KDE e 120 dpi (136 KB em vez de 272 KB, render ~33% mais rápido); `width`/`height`
  no `<img>` reservam o espaço e acabam com o salto de layout (CLS 0,129); a URL usa o `match_key`, não o id bruto.
- **`/api/editions/2026/players`: de 73 MB para ~15 MB** (antes da compressão). `leaders` (7 rankings, até 1.036
  jogadores cada) e `scatter` repetiam a linha completa de ~100 campos de cada jogador (45 MB + 14 MB); agora
  guardam só identidade, posição e os números de cabeçalho (`_PLAYER_SLIM_KEYS`) e `items` continua com tudo — a
  página de Jogadores do SPA lê apenas `items`. **Requer rebuild do gold 2026.**

### Fase 2 da auditoria UI/UX (2026-12-01) — padronização entre edições
- **Rótulo da Copa sempre visível**: "Copa do Mundo Feminina" ou "Copa do Mundo Masculina" no topo de
  toda edição (antes só a feminina tinha selo), no kicker das páginas e no seletor ("2023 · Feminina",
  "2022 · Masculina"). Derivado do `gender` do catálogo, sem tocar nos dados.
- **Vocabulário de exibição único** (`localizeLabel` em `app.js`, aplicado ao texto visível, ao
  `placeholder` e ao `aria-label`): "Centroavante" e "Segundo atacante" viram "Atacante" em todas as
  edições (o detalhamento por posição se funde); nas edições femininas as posições e os rótulos de
  pessoas vão para o feminino (Goleira, Zagueira, Lateral direita, Meia ofensiva, Jogadoras, Artilheira,
  Melhor criadora, Árbitra, Buscar jogadora…). Correspondência exata, então prosa e nomes não são
  reescritos; as chaves internas (`macroposition`, cohorts de radar) continuam canônicas.
  `resolvedPlayerPosition` devolve o rótulo já localizado.
- Concordância de número: "1 gols", "1 finalizações", "aos 1 minutos" etc. passam a "1 gol", "1 finalização",
  "1 minuto" (decimais como "0,1 gols" não mudam).
- "Secondary Striker" (só nas escalações de 2018) agora tem papel; Eriksen, De Bruyne, Gavranović e Seferović
  deixam de aparecer sem posição / em inglês. Requer rebuild da 2018.
- Nomes: o gol/chute/ação no hero e nos mapas usa o mesmo nome de exibição do elenco ("Lionel Messi", não
  "Lionel Andrés Messi Cuccittini") — `match_shots`/`match_events` agora recebem o apelido por `player_id`.
  De quebra, o mapa de ações por jogador volta a achar os eventos de quem tem apelido (o casamento era por nome).
- Seleções (StatsBomb): taxas por jogo (`goals_per_game`, `xg_per_game`, `xga_per_game`, `shots_per_game`,
  `goals_against_per_game`) derivadas dos totais — "Produção ofensiva e defensiva" deixa de ser um gráfico vazio e
  os destaques deixam de dizer "— xG criado por jogo".
- Jogadores (StatsBomb): os filtros (grupo amplo, posição detalhada, seleção) passam a existir
  (`filters` no payload, `api_position_group` por jogador); antes cada um tinha uma única opção morta.
- Edições encerradas deixam de falar como torneio em andamento: rodadas da chave "Encerrada" (não "Na
  sequência"), sem os atalhos "Hoje"/"Próximos jogos" quando não há jogo por vir, "Última fase" no lugar de
  "Fase atual", e o seletor de seleção do Perfil mostra "Grupo G" (ou "Copa {ano}") sem "Copa 2026 · Em disputa".
- Erros por tipo: 404 ("Não encontramos este conteúdo", sem "Tentar novamente"), 5xx ("Os dados estão
  indisponíveis no momento") e falha de rede ("A conexão com os dados falhou"); o carregamento mostra um aviso
  após 5 s ("Ainda carregando…").

### Adicionado
- Calendário oficial da 2018 (`docs/world_cup_2018_official_schedule.csv`, 64 jogos) e tabela
  de grupos da 2018 (a StatsBomb só preenche 6 dos 48 jogos de grupo; os 8 grupos foram conferidos
  contra os componentes do grafo de jogos). **Pendente de conferência**: os 16 jogos com o mesmo
  horário de início (últimas rodadas dos grupos) estão ordenados por `match_id` da StatsBomb, ainda
  não cruzados com a numeração oficial da FIFA.

### Corrigido
- Resolução de internal id cross-source (`resolve_match_ref`,
  `resolve_internal_ref`, `identity_for` em `webapp/gold_payloads.py`) tinha
  um filtro `source = 'thestatsapi'` hardcoded — quebrava por completo os
  links de partida/jogador/seleção nas edições StatsBomb
  (`/2022/matches/<internal_id>` nunca resolvia). `internal_id` já
  identifica a linha sozinho (uma linha em `core.*` só é escrita por uma
  fonte), o filtro era desnecessário e incorreto.
- Classificação de grupo (`build_standings_rows`, `src/statsbomb/serving.py`)
  agregava estatísticas do torneio inteiro (incluindo mata-mata) em vez de só
  a fase de grupos — uma seleção que chegasse à final aparecia com 7 jogos e
  14 pontos numa tabela de grupo de 4 times (máximo real: 3 jogos). Agora
  filtra por `stage == "Group Stage"` antes de agregar.
- Calendário de partidas (StatsBomb) não vinha ordenado por data (ordem
  arbitrária do parquet/substrato) e todo jogo aparecia sem bandeira/link de
  time — a UI trata `home_defined`/`away_defined` ausentes como "time ainda
  não definido" (placeholder de chave de mata-mata), mas esses campos só
  eram calculados no caminho TheStatsAPI. `matches_frame` agora ordena por
  `match_date` e carimba `home_defined`/`away_defined` como `True` sempre
  que o nome do time já é conhecido (sempre o caso em dado histórico).
- CSS de várias telas (Jogadores, Seleções, Perfil, parte de Partidas/
  Competição) ficava presa a `[data-skin="2026"]` mesmo sendo estrutura
  compartilhada entre edições — StatsBomb (2019/2022/2023) renderizava sem
  estilo nenhum nessas seções. De-escopado para seletores universais,
  variáveis de cor genéricas (`--bg`/`--accent`/etc.) no lugar das
  `--wc26-*`; o que é genuinamente exclusivo de 2026 (score-pill,
  impact-score, paleta arco-íris de 12 grupos) permanece escopado.
- "Quem avançou" chamava de "avançou" a vitória na disputa de 3º lugar e (quando
  acontecer) a vitória na Final — mas ninguém avança de nenhuma das duas: a
  disputa de 3º lugar é o último jogo de classificação, e quem vence a Final não
  avança, conquista o título. `homeQualifiedStory()` (o texto que a Home
  realmente renderiza — recalculado no front, não vem do campo `narrative` do
  backend) e o gerador equivalente em `home_pulse()` agora tratam essas duas
  fases: "garantiu o 3º lugar" e "conquistou o título mundial". Requer rebuild
  do gold.

## v1.1.0 — 2026-07-18

### Adicionado
- Jogadores por clube: novo bloco na tela de Jogadores mostra o clube de origem de
  cada convocado (não o clube atual — quem se transferiu no meio da Copa, como
  Marc Cucurella, Chelsea → Real Madrid em julho, continua contando pelo clube de
  onde foi convocado). A fonte (`player_stats`) já trazia `club_team_id` por
  partida, mas ele refletia a afiliação do jogador no momento em que cada bundle
  foi buscado, não uma origem estável — dava pra ver isso na prática: as partidas
  de junho do Cucurella vinham com um `club_team_id` e as de julho com outro,
  batendo exatamente com a janela de transferências (que só abre em julho, sempre
  depois do início da fase de grupos). Por isso o clube de origem é resolvido pela
  partida cronologicamente mais antiga do jogador, não pela primeira da lista.
  Nomes de clube vêm de uma ingestão nova e idempotente
  (`/football/teams/{team_id}`, um bronze por clube distinto, ~470 chamadas
  no backfill inicial) plugada no sync para resolver clubes novos automaticamente.
  Requer rebuild do gold.
- Versão exibida no rodapé do site (`v1.0.1`), lida de `/api/health`. Fonte
  única em `webapp/__version__` — o container de produção roda sem `.git`
  montado, então não dá pra derivar isso do git em runtime; precisa ser
  bumpado manualmente junto com este changelog e a tag correspondente.
  Corrigido de quebra: `FastAPI(version=...)` estava hardcoded em "1.0.0" e
  nunca tinha sido atualizado.

### Corrigido
- Prognóstico ausente na Final e na disputa de 3º lugar: a fonte às vezes
  demora a propagar o vencedor de uma rodada pro placeholder da rodada
  seguinte (`W101`/`W102`, `L101`/`L102`), mesmo com o resultado já
  disponível nos nossos dados — a Final chegou a ficar com um lado resolvido
  ("Spain") e o outro ainda cru ("W102"). A tela de chaveamento já resolve
  isso via `winner_matchups`; a rota de prognóstico nunca usava esse
  mecanismo, então caía sempre em "partida não encontrada". Novo
  `_knockout_resolved_matches` reaproveita a resolução do chaveamento nos
  dois pontos de entrada (`_fixture_prognosis` e o build do gold). No
  caminho, um bug de forma: os dois pontos passavam `service.fixtures(year)`
  (formato bruto, `home_team` como dict aninhado) pro resolvedor, que espera
  o formato achatado de `_match_summary`/`match_items` — com o formato
  errado, a fase nem era reconhecida e o nome do time virava o repr de um
  dict. Requer rebuild do gold.
- Cores de uniforme ausentes no prognóstico da Final e da disputa de 3º lugar:
  `kits_for()` era chamado dentro de `_match_summary()`, antes de
  `_knockout_resolved_matches()` trocar os placeholders (`W102`/`L102`) pelos
  nomes reais — a busca por (fase, {times}) nunca batia. A disputa de 3º lugar
  tinha uma segunda causa: a fonte nunca envia `stage_name` pra essa partida,
  então `kits_for()` (que usa `stage` pra achar o arquivo da fase) não
  resolvia mesmo com os nomes já certos; `_knockout_resolved_matches` agora
  também define `stage: "third_place"` nesse caso. Kits recalculados depois
  da resolução, em `_fixture_prognosis` e no build do gold. De quebra, a
  curadoria de `kit_pallete/*.md` mudou de paleta normalizada (nomes de cor
  genéricos, ex. "vermelho", reaproveitados entre seleções) pra amostragem
  direta da camisa de cada partida (hex e nome variam mesmo pro mesmo time
  entre partidas diferentes) — o parser (`kit_colors.py`) só aceitava nomes
  de cor simples/hifenizados e quebrava com descrições mais longas; passou a
  aceitar qualquer texto até o hex. Requer rebuild do gold.

## v1.0.1 — 2026-07-15

### Adicionado
- Tracking de uso: dashboard interno `/ops/metrics` (Basic Auth, 404 sem
  credenciais configuradas — mesma postura do admin desativado) mostra
  chamadas de API por endpoint, latência média/p95 e taxa de erro, lidos de
  `analytics.api_requests` (schema já existia na baseline, sem uso até
  agora). Middleware fire-and-forget grava cada chamada `/api/*` sem
  adicionar latência à resposta. Complementado por Umami self-hosted
  (`analytics.jvmello.dev`, infra em `jvmello-infra`) para "quais seções são
  mais usadas" nos dois sites (worldcup.jvmello.dev via `window.umami.track()`
  a cada troca de rota da SPA; jvmello.dev, que já tinha o script e a CSP
  prontos, só falta o `website-id`). Migração `001_api_request_metrics.sql`.
- Prognóstico pré-jogo: partidas ainda não realizadas (qualquer fase, desde
  que os dois times já estejam definidos e com estatísticas na Copa) passam a
  mostrar gols/jogo, xG/jogo, finalizações/jogo e cartões/jogo lado a lado,
  em barras pintadas com a cor de uniforme de cada seleção — sem veredito de
  quem deve vencer. Antes disso a página só mostrava "partida não
  encontrada". Pré-computado no build do gold (`_build_fixture_prognosis`
  reaproveita os agregados de seleção já calculados no mesmo build); fallback
  ao vivo no bronze quando o gold ainda não tem a linha.

### Corrigido
- Ordem da chave de mata-mata: as colunas de Fase de 32 até Semifinais eram
  ordenadas por data do jogo, então dois confrontos que alimentam o mesmo jogo
  da rodada seguinte apareciam espalhados (ex.: Suíça × Argélia longe de
  Colômbia × Gana, embora as duas decidam quem enfrenta quem nas oitavas).
  Agora a ordem é derivada da chave real: cada rodada é montada a partir da
  seguinte, rastreando os dois lados de cada confronto até seu jogo de origem
  (pelo código `W<N>`/`L<N>` da fonte enquanto o confronto não é decidido, ou
  pelo nome real do time já decidido). Efeito colateral corrigido junto: a
  disputa de 3º lugar não tinha `stage_name` na fonte e sumia da chave;
  passou a ser reconhecida pelo placeholder `L<N>` (perdedor da semifinal N),
  e esse mesmo placeholder — que vazava como texto bruto ("L101") assim que a
  partida veio à tona — agora resolve para "Perdedor de X x Y". Requer
  rebuild do gold.
- Ranking de artilharia sem desempate real: jogadores empatados em gols
  ficavam na ordem que sobrava de uma ordenação anterior por xG (efeito
  colateral, não critério de verdade) — ex.: Mbappé (8 gols, 3 assistências)
  na frente de Messi (8 gols, 4 assistências) só por ter xG levemente maior.
  `player_leaders` agora desempata gols por mais assistências e, se ainda
  empatado, por menos minutos jogados. Requer rebuild do gold.

## v1.0.0 — 2026-07-13

Primeira versão em produção (worldcup.jvmello.dev).

### Dados e infraestrutura
- Camada gold de serving no PostgreSQL: payloads pré-computados por endpoint,
  build atômico (staging + swap) a partir do bronze, fallback bronze.
- Sync automático (`thestatsapi.sync`): varre partidas encerradas, ingere
  bundles faltantes e rematerializa o gold; lock contra sobreposição; cron.
- Deploy via jvmello-infra (Caddy + Cloudflare, Postgres fechado, backups).
- Admin desativado por ora (rotas comentadas, teste-trava).

### Produto
- Home editorial: resumo com barra de progresso, pulso com fase em destaque,
  destaques sem repetição, líderes divididos (jogadores × seleções).
- Partidas: hoje/próximos + últimos resultados, busca por seleção, badges
  hoje/amanhã, atalho de fase.
- Competição: aba padrão pela fase atual, resumo estrutural, salto A–L.
- Detalhe de partida: cores de camisa reais por partida (kit colors FIFA),
  mapa de pênaltis com disputa separada do xG, veredito de pênaltis no header,
  impacto com soft-knee e pesos de disputa, tabela de jogadores enxuta.
- Jogadores/Seleções: scatters legíveis (pontos + destaques), quadrantes
  interpretativos, destaques variados, breakdowns em barras.
- Perfis: contextos de destaque, diagnóstico da seleção, radar 540px,
  comparáveis com ação de comparar, seletor recolhível.
- Comparar: seletor colapsável, radar grande, tabela agrupada colapsável,
  leituras de confronto.
- Sobre: página completa (fontes, metodologia, limitações, contato).

### Corrigido
- Números de camisa nas escalações: o provedor publica majoritariamente números
  de clube (976 dos 1.248 jogadores da edição vestem outro número na Copa), além
  de lacunas e duplicatas. A fonte primária passou a ser curadoria das listas de
  convocados da Wikipédia (CC BY-SA): extração em
  `src/thestatsapi/wikipedia_jerseys.py`, 1.143 casados por nome + 105 revisados
  à mão (`data/admin/jersey_curation/`), mapa versionado em
  `webapp/jersey_overrides.py` cobrindo as 48 seleções × 26 números únicos na
  faixa 1–26. O mapa vence o número por partida do provedor; valores do provedor
  só sobrevivem para quem estiver fora do mapa, com deduplicação por time como
  salvaguarda.
- Placar de partidas decididas na prorrogação: o placar público agora inclui os
  gols do tempo extra (fonte: `after_extra_time`), e "venceu nos pênaltis" só
  aparece quando houve disputa de verdade (`penalty_shootout` + flag da fonte).
  Antes, Argentina 3–1 Suíça (prorrogação) era exibido como "1–1, Argentina
  venceu nos pênaltis por 3–1". Novo badge e narrativa "na prorrogação" no
  herói da partida, no pulso da Home e no chaveamento.
- Mapa de chutes da partida: eixo vertical espelhado para coincidir com a visão
  de TV (o eixo y da fonte cresce no sentido oposto ao da transmissão). Ajuste
  somente no frontend; o mapa recortado do perfil já estava na orientação certa.
- Gols contra (13 na edição): a fonte só os marca no shotmap (`goal_type: "own"`,
  atribuído ao time beneficiado); a timeline de eventos credita o gol ao time do
  próprio autor, sem flag. Agora o gol aparece na lista do lado beneficiado com
  "(contra)", vira "Gol contra" na timeline (lado corrigido via shotmap) e sai
  do mapa de chutes, dos agregados de xG e da "chance mais clara" da narrativa —
  gols contra não são finalizações do time creditado. Contagem de gols da
  partida segue incluindo-os (fato do placar).
