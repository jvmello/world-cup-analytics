"""Suggests cross-source player identity links for manual review.

`core.players` gets one internal_id per **source** (see `src/identity.py`'s
`_resolve_or_create_simple`) — the same real person (e.g. Messi) already
shares one internal_id across every StatsBomb edition (StatsBomb's own
player_id is stable across seasons), but gets a *separate* internal_id for
TheStatsAPI's 2026. This script never merges those rows or writes anything
that becomes visible on its own: it only proposes candidate pairs, scored by
name similarity, into `core.player_identity_links` with status='pending'.
A human confirms or rejects each one through the identity-review surface
(`webapp/main.py`'s `/api/admin/identity-links` routes, gated by
`ENABLE_IDENTITY_REVIEW`) before `GoldPayloadRepository.other_edition_appearances`
(webapp/gold_payloads.py) will ever surface it publicly.

No source carries a stable cross-source key (no shared id, no date of
birth — see specs/019-statsbomb-multi-edition/plan.md for what StatsBomb's
own silver data captures and why none of it reaches Postgres today), so
name similarity is the only signal available. That is exactly why every
candidate stays 'pending' until a human looks at it — this script never
auto-confirms, regardless of score.

Idempotent: re-running only adds pairs that don't already have a row
(`ON CONFLICT (player_a_id, player_b_id) DO NOTHING`) — it never touches a
pair a human already confirmed or rejected.
"""

from __future__ import annotations

import argparse
import difflib
import re
import unicodedata
from typing import Any

from gold_schema import database_url_from_env

# Only these two sources currently share real-world people across a
# source boundary — StatsBomb's 1958-2018 archive and 2019/2022/2023 all
# collapse to the same "statsbomb" source (and already dedupe against each
# other via identity.py), so the only missing link is statsbomb <-> thestatsapi.
SOURCE_A = "thestatsapi"
SOURCE_B = "statsbomb"


def normalize_name(name: str | None) -> str:
    if not name:
        return ""
    decomposed = unicodedata.normalize("NFKD", name)
    stripped = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", stripped).strip().casefold()


def _fetch_players(cur: Any) -> dict[str, list[dict[str, Any]]]:
    cur.execute(
        """
        SELECT e.source, e.internal_id, p.display_name,
               agg.stats ->> 'player_nickname' AS nickname
        FROM core.external_ids e
        JOIN core.players p ON p.id = e.internal_id
        LEFT JOIN LATERAL (
            SELECT stats FROM gold.players_agg
            WHERE player_internal_id = e.internal_id AND scope = 'all'
            LIMIT 1
        ) agg ON true
        WHERE e.entity_type = 'player' AND e.source IN (%s, %s)
        """,
        (SOURCE_A, SOURCE_B),
    )
    by_source: dict[str, list[dict[str, Any]]] = {SOURCE_A: [], SOURCE_B: []}
    seen: set[tuple[str, int]] = set()
    for source, internal_id, display_name, nickname in cur.fetchall():
        key = (source, internal_id)
        if key in seen:
            continue
        seen.add(key)
        by_source[source].append(
            {"internal_id": internal_id, "display_name": display_name, "nickname": nickname}
        )
    return by_source


def score_pair(a: dict[str, Any], b: dict[str, Any]) -> tuple[float, str] | None:
    """Best similarity across full-name/nickname combinations, or None if
    neither side has a usable name at all."""
    name_a, name_b = normalize_name(a["display_name"]), normalize_name(b["display_name"])
    nick_a, nick_b = normalize_name(a.get("nickname")), normalize_name(b.get("nickname"))
    candidates: list[tuple[float, str]] = []
    if name_a and name_b:
        candidates.append((difflib.SequenceMatcher(None, name_a, name_b).ratio(), "nome completo"))
    if nick_a and name_b:
        candidates.append((difflib.SequenceMatcher(None, nick_a, name_b).ratio(), "apelido"))
    if name_a and nick_b:
        candidates.append((difflib.SequenceMatcher(None, name_a, nick_b).ratio(), "apelido"))
    if nick_a and nick_b:
        candidates.append((difflib.SequenceMatcher(None, nick_a, nick_b).ratio(), "apelido"))
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])


def upsert_candidate(cur: Any, internal_id_a: int, internal_id_b: int, score: float, reason: str) -> int:
    player_a_id, player_b_id = sorted((internal_id_a, internal_id_b))
    cur.execute(
        """
        INSERT INTO core.player_identity_links (player_a_id, player_b_id, match_score, match_reason)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (player_a_id, player_b_id) DO NOTHING
        """,
        (player_a_id, player_b_id, round(score, 4), reason),
    )
    return cur.rowcount


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Suggest StatsBomb <-> TheStatsAPI player identity links for manual review."
    )
    parser.add_argument(
        "--threshold", type=float, default=0.82,
        help="Minimum name-similarity ratio (0-1) to keep a candidate. Default 0.82.",
    )
    parser.add_argument("--database-url", default=None)
    args = parser.parse_args(argv)

    import psycopg2

    database_url = args.database_url or database_url_from_env()
    with psycopg2.connect(database_url) as conn:
        with conn.cursor() as cur:
            by_source = _fetch_players(cur)
            players_a, players_b = by_source[SOURCE_A], by_source[SOURCE_B]
            print(
                f"[identity_matching] comparing {len(players_a)} {SOURCE_A} x "
                f"{len(players_b)} {SOURCE_B} players (threshold={args.threshold})"
            )
            candidates = 0
            inserted = 0
            for player_a in players_a:
                for player_b in players_b:
                    scored = score_pair(player_a, player_b)
                    if scored is None or scored[0] < args.threshold:
                        continue
                    score, reason = scored
                    candidates += 1
                    inserted += upsert_candidate(
                        cur, player_a["internal_id"], player_b["internal_id"], score, reason
                    )
    print(
        f"[identity_matching] {candidates} candidate pairs >= threshold, "
        f"{inserted} new rows inserted (existing pending/confirmed/rejected pairs left untouched)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
