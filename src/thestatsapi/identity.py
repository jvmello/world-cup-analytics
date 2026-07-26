"""Internal identity resolution: TheStatsAPI ids -> project-owned surrogate ids.

Called from `GoldServingRepository.replace_year` (see serving.py) *after* the
`gold._staging_*` tables for a build are populated and *before* the swap into
`gold.*`. `core.*` is a persistent registry that survives gold rebuilds — a
TheStatsAPI id always resolves to the same internal id, no matter how many
times gold is rebuilt from bronze. See specs/018-internal-ids/ for the design.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

SOURCE = "thestatsapi"
DEFAULT_SCHEDULE_CSV = Path("docs/world_cup_2026_official_schedule.csv")

# gold table -> (id column, name column) pairs to scan for distinct teams/players.
_TEAM_SOURCES: dict[str, tuple[str, str]] = {
    "_staging_match_players": ("team_id", "team_name"),
    "_staging_match_shots": ("team_id", "team_name"),
    "_staging_teams_agg": ("team_id", "team_name"),
    "_staging_standings": ("team_id", "team_name"),
}
_PLAYER_SOURCES: dict[str, tuple[str, str]] = {
    "_staging_match_players": ("player_id", "player_name"),
    "_staging_match_shots": ("player_id", "player_name"),
    "_staging_players_agg": ("player_id", "player_name"),
}


def resolve_identity(
    cur: Any,
    year: int,
    *,
    schedule_csv: Path | str = DEFAULT_SCHEDULE_CSV,
) -> dict[str, int]:
    """Resolve every TheStatsAPI id staged for `year` into core.* internal ids.

    Returns a small report dict (teams/players/matches resolved,
    matches_without_match_key) for the caller to log.
    """
    _load_official_schedule(cur, schedule_csv)

    team_map = _resolve_entities(cur, "team", _TEAM_SOURCES, year)
    player_map = _resolve_entities(cur, "player", _PLAYER_SOURCES, year)
    match_map = _resolve_matches(cur, year)

    _stamp_match_keys(cur, year)

    _backfill_column(cur, "_staging_matches", "home_team_id", "home_team_internal_id", team_map)
    _backfill_column(cur, "_staging_matches", "away_team_id", "away_team_internal_id", team_map)
    _backfill_column(cur, "_staging_matches", "match_id", "match_internal_id", match_map)
    _backfill_match_key(cur, year)

    _backfill_column(cur, "_staging_match_players", "match_id", "match_internal_id", match_map)
    _backfill_column(cur, "_staging_match_players", "team_id", "team_internal_id", team_map)
    _backfill_column(cur, "_staging_match_players", "player_id", "player_internal_id", player_map)

    _backfill_column(cur, "_staging_match_shots", "match_id", "match_internal_id", match_map)
    _backfill_column(cur, "_staging_match_shots", "team_id", "team_internal_id", team_map)
    _backfill_column(cur, "_staging_match_shots", "player_id", "player_internal_id", player_map)

    _backfill_column(cur, "_staging_players_agg", "player_id", "player_internal_id", player_map)
    _backfill_column(cur, "_staging_players_agg", "team_id", "team_internal_id", team_map)

    _backfill_column(cur, "_staging_teams_agg", "team_id", "team_internal_id", team_map)
    _backfill_column(cur, "_staging_standings", "team_id", "team_internal_id", team_map)

    cur.execute(
        "SELECT count(*) FROM core.matches WHERE edition_year = %s AND match_key IS NULL",
        (year,),
    )
    unmatched = cur.fetchone()[0]

    return {
        "teams_resolved": len(team_map),
        "players_resolved": len(player_map),
        "matches_resolved": len(match_map),
        "matches_without_match_key": unmatched,
    }


def _load_official_schedule(cur: Any, schedule_csv: Path | str) -> None:
    import psycopg2.extras

    path = Path(schedule_csv)
    if not path.exists():
        return
    rows: list[tuple[Any, ...]] = []
    with path.open(newline="", encoding="utf-8") as handle:
        for record in csv.DictReader(handle):
            rows.append(
                (
                    int(record["year"]) if "year" in record else None,
                    int(record["match_number"]),
                    record.get("stage"),
                    record.get("group") or None,
                    record.get("date") or None,
                    record.get("venue"),
                    record.get("city"),
                    record.get("team_a"),
                    record.get("team_b"),
                )
            )
    if not rows:
        return
    # The published schedule doesn't carry an explicit edition_year column
    # today (it's implied by the filename); default to 2026 when absent.
    rows = [(row[0] or 2026, *row[1:]) for row in rows]
    psycopg2.extras.execute_values(
        cur,
        """
        INSERT INTO core.official_schedule
            (edition_year, official_match_number, stage, group_name, match_date,
             venue_name, venue_city, team_a, team_b)
        VALUES %s
        ON CONFLICT (edition_year, official_match_number) DO UPDATE SET
            stage = EXCLUDED.stage,
            group_name = EXCLUDED.group_name,
            match_date = EXCLUDED.match_date,
            venue_name = EXCLUDED.venue_name,
            venue_city = EXCLUDED.venue_city,
            team_a = EXCLUDED.team_a,
            team_b = EXCLUDED.team_b
        """,
        rows,
    )


def _resolve_entities(
    cur: Any,
    entity_type: str,
    sources: dict[str, tuple[str, str]],
    year: int,
) -> dict[str, int]:
    names: dict[str, str | None] = {}
    for table, (id_col, name_col) in sources.items():
        cur.execute(
            f"SELECT DISTINCT {id_col}, {name_col} FROM gold.{table} "
            f"WHERE edition_year = %s AND {id_col} IS NOT NULL",
            (year,),
        )
        for external_id, name in cur.fetchall():
            if external_id not in names or (name and not names[external_id]):
                names[external_id] = name

    result: dict[str, int] = {}
    for external_id, name in names.items():
        result[external_id] = _resolve_or_create_simple(cur, entity_type, external_id, name)
    return result


def _resolve_or_create_simple(cur: Any, entity_type: str, external_id: str, name: str | None) -> int:
    internal_id = _lookup_external(cur, entity_type, external_id)
    if internal_id is not None:
        return internal_id
    table = "core.teams" if entity_type == "team" else "core.players"
    cur.execute(f"INSERT INTO {table} (display_name) VALUES (%s) RETURNING id", (name,))
    internal_id = cur.fetchone()[0]
    _link_external(cur, entity_type, external_id, internal_id)
    return internal_id


def _resolve_matches(cur: Any, year: int) -> dict[str, int]:
    cur.execute(
        "SELECT DISTINCT match_id FROM gold._staging_matches "
        "WHERE edition_year = %s AND match_id IS NOT NULL",
        (year,),
    )
    result: dict[str, int] = {}
    for (match_id,) in cur.fetchall():
        internal_id = _lookup_external(cur, "match", match_id)
        if internal_id is None:
            cur.execute(
                "INSERT INTO core.matches (edition_year) VALUES (%s) RETURNING id",
                (year,),
            )
            internal_id = cur.fetchone()[0]
            _link_external(cur, "match", match_id, internal_id)
        result[match_id] = internal_id
    return result


def _lookup_external(cur: Any, entity_type: str, external_id: str) -> int | None:
    cur.execute(
        "SELECT internal_id FROM core.external_ids "
        "WHERE source = %s AND entity_type = %s AND external_id = %s",
        (SOURCE, entity_type, external_id),
    )
    row = cur.fetchone()
    return row[0] if row else None


def _link_external(cur: Any, entity_type: str, external_id: str, internal_id: int) -> None:
    cur.execute(
        """
        INSERT INTO core.external_ids (entity_type, internal_id, source, external_id)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (source, entity_type, external_id) DO NOTHING
        """,
        (entity_type, internal_id, SOURCE, external_id),
    )


def _stamp_match_keys(cur: Any, year: int) -> None:
    """Join core.matches (this year, still missing match_key) against the
    official schedule via (venue, date +/-1 day) — validated unique key, see
    specs/018-internal-ids/. Only stamps matches with exactly one candidate;
    ambiguous/unmatched ones are left NULL for manual review.
    """
    cur.execute(
        """
        WITH candidates AS (
            SELECT
                cm.id AS internal_id,
                os.official_match_number,
                (os.edition_year || '-' || os.official_match_number) AS match_key,
                count(*) OVER (PARTITION BY cm.id) AS candidate_count
            FROM core.matches cm
            JOIN core.external_ids e
                ON e.entity_type = 'match' AND e.internal_id = cm.id AND e.source = %s
            JOIN gold._staging_matches sm ON sm.match_id = e.external_id
            JOIN core.official_schedule os
                ON os.edition_year = cm.edition_year
               AND lower(trim(os.venue_name)) = lower(trim(sm.venue_name))
               AND sm.match_date IS NOT NULL
               AND os.match_date BETWEEN (sm.match_date::date - 1) AND (sm.match_date::date + 1)
            WHERE cm.edition_year = %s AND cm.match_key IS NULL
        )
        UPDATE core.matches cm
        SET match_key = c.match_key, official_match_number = c.official_match_number
        FROM candidates c
        WHERE cm.id = c.internal_id AND c.candidate_count = 1
        """,
        (SOURCE, year),
    )


def _backfill_column(
    cur: Any,
    table: str,
    id_column: str,
    internal_column: str,
    mapping: dict[str, int],
) -> None:
    if not mapping:
        return
    import psycopg2.extras

    cur.execute(f"CREATE TEMP TABLE IF NOT EXISTS _id_map (external_id TEXT PRIMARY KEY, internal_id BIGINT)")
    cur.execute("TRUNCATE _id_map")
    psycopg2.extras.execute_values(
        cur,
        "INSERT INTO _id_map (external_id, internal_id) VALUES %s",
        list(mapping.items()),
    )
    cur.execute(
        f"""
        UPDATE gold.{table} t
        SET {internal_column} = m.internal_id
        FROM _id_map m
        WHERE t.{id_column} = m.external_id
        """
    )


def _backfill_match_key(cur: Any, year: int) -> None:
    cur.execute(
        """
        UPDATE gold._staging_matches sm
        SET match_key = cm.match_key
        FROM core.matches cm
        WHERE cm.edition_year = %s AND sm.match_internal_id = cm.id
        """,
        (year,),
    )
