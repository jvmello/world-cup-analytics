"""Shared Postgres `gold`/`core` serving schema — source-agnostic staging and
swap mechanics used by every ingestion pipeline (`thestatsapi`, `statsbomb`,
...). None of this module knows anything about TheStatsAPI or StatsBomb
specifically; each pipeline's own `serving.py` builds a `GoldServingBuild`
from its own bronze/silver data and hands it to `GoldServingRepository`,
which resolves identity (`identity.resolve_identity_from_build`, tagged by
`source`) and writes it into `gold.*`/`core.*` the same way regardless of
where the rows came from. See specs/018-internal-ids/ and
specs/019-statsbomb-multi-edition/ for the design history.
"""

from __future__ import annotations

import gc
import os
from dataclasses import dataclass
from typing import Any, Callable, Iterable

import identity
from webapp.thestatsapi_service import json_safe


def database_url_from_env() -> str:
    explicit = os.getenv("THESTATSAPI_DATABASE_URL") or os.getenv(
        "INGESTION_DATABASE_URL"
    )
    if explicit:
        return explicit

    postgres_db = os.getenv("POSTGRES_DB")
    postgres_user = os.getenv("POSTGRES_USER")
    postgres_password = os.getenv("POSTGRES_PASSWORD")
    if postgres_db and postgres_user and postgres_password:
        host = os.getenv("POSTGRES_HOST", "postgres")
        port = (
            os.getenv("POSTGRES_INTERNAL_PORT", "5432")
            if host == "postgres"
            else os.getenv("POSTGRES_PORT", "5432")
        )
        return (
            f"postgresql://{postgres_user}:{postgres_password}"
            f"@{host}:{port}/{postgres_db}"
        )

    return "sqlite:///data/ingestion/world_cup_ingestion.db"


GOLD_TABLES = (
    "matches",
    "match_players",
    "match_shots",
    "match_events",
    "players_agg",
    "teams_agg",
    "standings",
    "edition_summary",
    "api_payloads",
)


SCHEMA_STATEMENTS = (
    "CREATE SCHEMA IF NOT EXISTS gold",
    """
    CREATE TABLE IF NOT EXISTS gold.matches (
        edition_year INTEGER NOT NULL,
        match_id TEXT NOT NULL,
        match_date TIMESTAMPTZ,
        stage TEXT,
        group_name TEXT,
        status TEXT,
        venue_name TEXT,
        venue_city TEXT,
        referee TEXT,
        home_team_id TEXT,
        home_team_name TEXT,
        away_team_id TEXT,
        away_team_name TEXT,
        home_score NUMERIC,
        away_score NUMERIC,
        penalty_home_score NUMERIC,
        penalty_away_score NUMERIC,
        winner_name TEXT,
        decided_by TEXT,
        home_xg NUMERIC,
        away_xg NUMERIC,
        home_shots INTEGER,
        away_shots INTEGER,
        home_high_turnovers INTEGER,
        away_high_turnovers INTEGER,
        home_passes_under_pressure INTEGER,
        away_passes_under_pressure INTEGER,
        home_passes_under_pressure_completed INTEGER,
        away_passes_under_pressure_completed INTEGER,
        home_ppda NUMERIC,
        away_ppda NUMERIC,
        detail JSONB NOT NULL DEFAULT '{}'::jsonb,
        built_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (edition_year, match_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS gold.match_players (
        edition_year INTEGER NOT NULL,
        match_id TEXT NOT NULL,
        player_id TEXT NOT NULL,
        team_id TEXT,
        team_name TEXT,
        player_name TEXT,
        position TEXT,
        resolved_position TEXT,
        benchmark_position TEXT,
        scope TEXT NOT NULL DEFAULT 'match',
        is_starter BOOLEAN,
        finished_match BOOLEAN,
        minutes_played NUMERIC,
        goals NUMERIC,
        assists NUMERIC,
        xg NUMERIC,
        xa NUMERIC,
        shots NUMERIC,
        passes NUMERIC,
        accurate_passes NUMERIC,
        key_passes NUMERIC,
        duels_won NUMERIC,
        successful_dribbles NUMERIC,
        tackles NUMERIC,
        interceptions NUMERIC,
        clearances NUMERIC,
        recoveries NUMERIC,
        saves NUMERIC,
        pressures NUMERIC,
        counterpressures NUMERIC,
        progressive_passes NUMERIC,
        progressive_carries NUMERIC,
        progressive_distance NUMERIC,
        pressured_passes NUMERIC,
        pressured_pass_accuracy NUMERIC,
        total_long_balls NUMERIC,
        accurate_long_balls NUMERIC,
        long_pass_accuracy NUMERIC,
        rating NUMERIC,
        impact_score NUMERIC,
        stats JSONB NOT NULL DEFAULT '{}'::jsonb,
        built_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (edition_year, match_id, player_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS gold.match_shots (
        edition_year INTEGER NOT NULL,
        match_id TEXT NOT NULL,
        shot_id TEXT NOT NULL,
        team_id TEXT,
        team_name TEXT,
        player_id TEXT,
        player_name TEXT,
        minute NUMERIC,
        x NUMERIC,
        y NUMERIC,
        xg NUMERIC,
        body_part TEXT,
        shot_type TEXT,
        shot_outcome TEXT,
        is_goal BOOLEAN,
        is_on_target BOOLEAN,
        is_penalty BOOLEAN,
        payload JSONB NOT NULL DEFAULT '{}'::jsonb,
        built_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (edition_year, match_id, shot_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS gold.match_events (
        edition_year INTEGER NOT NULL,
        match_id TEXT NOT NULL,
        event_id TEXT NOT NULL,
        event_type TEXT,
        team_id TEXT,
        team_name TEXT,
        player_id TEXT,
        player_name TEXT,
        period INTEGER,
        minute NUMERIC,
        x NUMERIC,
        y NUMERIC,
        end_x NUMERIC,
        end_y NUMERIC,
        completed BOOLEAN,
        progressive BOOLEAN,
        counterpress BOOLEAN,
        recipient_name TEXT,
        payload JSONB NOT NULL DEFAULT '{}'::jsonb,
        built_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (edition_year, match_id, event_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS gold.players_agg (
        edition_year INTEGER NOT NULL,
        scope TEXT NOT NULL,
        player_id TEXT NOT NULL,
        player_name TEXT,
        team_id TEXT,
        team_name TEXT,
        position TEXT,
        resolved_position TEXT,
        benchmark_position TEXT,
        games INTEGER,
        minutes_played NUMERIC,
        goals NUMERIC,
        assists NUMERIC,
        xg NUMERIC,
        xa NUMERIC,
        shots NUMERIC,
        passes NUMERIC,
        accurate_passes NUMERIC,
        pass_accuracy NUMERIC,
        key_passes NUMERIC,
        duels_won NUMERIC,
        successful_dribbles NUMERIC,
        tackles NUMERIC,
        interceptions NUMERIC,
        clearances NUMERIC,
        recoveries NUMERIC,
        saves NUMERIC,
        pressures NUMERIC,
        counterpressures NUMERIC,
        progressive_passes NUMERIC,
        progressive_carries NUMERIC,
        progressive_distance NUMERIC,
        pressured_passes NUMERIC,
        pressured_pass_accuracy NUMERIC,
        total_long_balls NUMERIC,
        accurate_long_balls NUMERIC,
        long_pass_accuracy NUMERIC,
        rating NUMERIC,
        impact_score NUMERIC,
        radar JSONB NOT NULL DEFAULT '[]'::jsonb,
        radar_dimensions JSONB NOT NULL DEFAULT '{}'::jsonb,
        benchmarks JSONB NOT NULL DEFAULT '{}'::jsonb,
        stats JSONB NOT NULL DEFAULT '{}'::jsonb,
        built_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (edition_year, scope, player_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS gold.teams_agg (
        edition_year INTEGER NOT NULL,
        team_id TEXT NOT NULL,
        team_name TEXT,
        group_name TEXT,
        played INTEGER,
        wins INTEGER,
        draws INTEGER,
        losses INTEGER,
        points INTEGER,
        goals_for INTEGER,
        goals_against INTEGER,
        goal_difference INTEGER,
        xg NUMERIC,
        xga NUMERIC,
        xg_difference NUMERIC,
        shots INTEGER,
        stats JSONB NOT NULL DEFAULT '{}'::jsonb,
        built_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (edition_year, team_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS gold.standings (
        edition_year INTEGER NOT NULL,
        group_name TEXT NOT NULL,
        position INTEGER NOT NULL,
        team_id TEXT NOT NULL,
        team_name TEXT,
        played INTEGER,
        wins INTEGER,
        draws INTEGER,
        losses INTEGER,
        points INTEGER,
        goals_for INTEGER,
        goals_against INTEGER,
        goal_difference INTEGER,
        classification_status TEXT,
        row JSONB NOT NULL DEFAULT '{}'::jsonb,
        built_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (edition_year, group_name, position, team_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS gold.edition_summary (
        edition_year INTEGER PRIMARY KEY,
        matches INTEGER,
        finished INTEGER,
        teams INTEGER,
        players INTEGER,
        goals INTEGER,
        shots INTEGER,
        xg NUMERIC,
        summary JSONB NOT NULL DEFAULT '{}'::jsonb,
        built_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS gold.api_payloads (
        edition_year INTEGER NOT NULL,
        endpoint TEXT NOT NULL,
        entity_id TEXT NOT NULL DEFAULT '',
        scope TEXT NOT NULL DEFAULT '',
        payload JSONB NOT NULL,
        built_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (edition_year, endpoint, entity_id, scope)
    )
    """,
)

TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "matches": (
        "edition_year", "match_id", "match_date", "stage", "group_name", "status",
        "venue_name", "venue_city", "referee", "home_team_id", "home_team_name",
        "away_team_id", "away_team_name", "home_score", "away_score",
        "penalty_home_score", "penalty_away_score", "winner_name", "decided_by",
        "home_xg", "away_xg", "home_shots", "away_shots",
        "home_high_turnovers", "away_high_turnovers",
        "home_passes_under_pressure", "away_passes_under_pressure",
        "home_passes_under_pressure_completed", "away_passes_under_pressure_completed",
        "home_ppda", "away_ppda", "detail",
        "match_internal_id", "match_key", "home_team_internal_id", "away_team_internal_id",
    ),
    "match_players": (
        "edition_year", "match_id", "player_id", "team_id", "team_name",
        "player_name", "position", "resolved_position", "benchmark_position",
        "scope", "is_starter", "finished_match", "minutes_played", "goals", "assists", "xg", "xa", "shots",
        "passes", "accurate_passes", "key_passes", "duels_won",
        "successful_dribbles", "tackles", "interceptions", "clearances",
        "recoveries", "saves", "pressures", "counterpressures",
        "progressive_passes", "progressive_carries", "progressive_distance",
        "pressured_passes", "pressured_pass_accuracy", "total_long_balls", "accurate_long_balls",
        "long_pass_accuracy",
        "rating", "impact_score", "stats",
        "match_internal_id", "team_internal_id", "player_internal_id",
    ),
    "match_shots": (
        "edition_year", "match_id", "shot_id", "team_id", "team_name",
        "player_id", "player_name", "minute", "x", "y", "xg", "body_part",
        "shot_type", "shot_outcome", "is_goal", "is_on_target", "is_penalty",
        "payload",
        "match_internal_id", "team_internal_id", "player_internal_id",
    ),
    "match_events": (
        "edition_year", "match_id", "event_id", "event_type", "team_id", "team_name",
        "player_id", "player_name", "period", "minute", "x", "y", "end_x", "end_y",
        "completed", "progressive", "counterpress", "recipient_name", "payload",
    ),
    "players_agg": (
        "edition_year", "scope", "player_id", "player_name", "team_id",
        "team_name", "position", "resolved_position", "benchmark_position",
        "games", "minutes_played", "goals", "assists", "xg", "xa", "shots",
        "passes", "accurate_passes", "pass_accuracy", "key_passes", "duels_won",
        "successful_dribbles", "tackles", "interceptions",
        "clearances", "recoveries", "saves", "pressures", "counterpressures",
        "progressive_passes", "progressive_carries", "progressive_distance",
        "pressured_passes", "pressured_pass_accuracy", "total_long_balls", "accurate_long_balls",
        "long_pass_accuracy",
        "rating", "impact_score", "radar", "radar_dimensions", "benchmarks",
        "stats",
        "player_internal_id", "team_internal_id",
    ),
    "teams_agg": (
        "edition_year", "team_id", "team_name", "group_name", "played", "wins",
        "draws", "losses", "points", "goals_for", "goals_against",
        "goal_difference", "xg", "xga", "xg_difference", "shots", "stats",
        "team_internal_id",
    ),
    "standings": (
        "edition_year", "group_name", "position", "team_id", "team_name",
        "played", "wins", "draws", "losses", "points", "goals_for",
        "goals_against", "goal_difference", "classification_status", "row",
        "team_internal_id",
    ),
    "edition_summary": (
        "edition_year", "matches", "finished", "teams", "players", "goals",
        "shots", "xg", "summary",
    ),
    "api_payloads": (
        "edition_year", "endpoint", "entity_id", "scope", "payload",
    ),
}


@dataclass(frozen=True)
class GoldServingBuild:
    year: int
    matches: list[dict[str, Any]]
    match_players: list[dict[str, Any]]
    match_shots: list[dict[str, Any]]
    match_events: list[dict[str, Any]]
    players_agg: list[dict[str, Any]]
    teams_agg: list[dict[str, Any]]
    standings: list[dict[str, Any]]
    edition_summary: list[dict[str, Any]]
    api_payloads: list[dict[str, Any]]

    @property
    def counts(self) -> dict[str, int]:
        return {table: len(getattr(self, table)) for table in GOLD_TABLES}

    def rows_for(self, table: str) -> list[dict[str, Any]]:
        if table not in GOLD_TABLES:
            raise KeyError(f"Unknown gold table: {table}")
        return getattr(self, table)


def gold_schema_sql() -> str:
    return ";\n\n".join(statement.strip() for statement in SCHEMA_STATEMENTS) + ";\n"


class GoldServingRepository:
    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url or database_url_from_env()
        if not self.database_url.startswith("postgres"):
            raise RuntimeError(
                "Gold serving requires PostgreSQL. Configure "
                "THESTATSAPI_DATABASE_URL or POSTGRES_* with a postgresql:// URL."
            )

    def replace_year(
        self,
        build: GoldServingBuild,
        *,
        source: str,
        api_payload_rows_factory: Callable[[identity.IdentityMaps], Iterable[dict[str, Any]]] | None = None,
    ) -> dict[str, int]:
        import psycopg2
        import psycopg2.extras

        counts: dict[str, int] = {}
        with psycopg2.connect(self.database_url) as conn:
            with conn.cursor() as cur:
                for statement in SCHEMA_STATEMENTS:
                    cur.execute(statement)
                # Resolve external ids -> core.* internal ids from the in-memory
                # substrate *before* anything is staged, so every gold row (including
                # api_payloads JSON bodies, generated next) carries match_internal_id/
                # team_internal_id/player_internal_id/match_key from the start.
                maps, report = identity.resolve_identity_from_build(
                    cur, build.year, build, source=source
                )
                print(
                    f"{source} identity resolved for {build.year}: "
                    f"teams={report['teams_resolved']}, players={report['players_resolved']}, "
                    f"matches={report['matches_resolved']}, "
                    f"without_match_key={report['matches_without_match_key']}"
                )
                api_payload_rows = (
                    api_payload_rows_factory(maps) if api_payload_rows_factory is not None else None
                )
                for table in GOLD_TABLES:
                    staging = f"_staging_{table}"
                    cur.execute(f"DROP TABLE IF EXISTS gold.{staging}")
                    cur.execute(
                        f"CREATE TABLE gold.{staging} "
                        f"(LIKE gold.{table} INCLUDING DEFAULTS INCLUDING CONSTRAINTS)"
                    )
                    rows = api_payload_rows if table == "api_payloads" and api_payload_rows is not None else build.rows_for(table)
                    counts[table] = _insert_rows(cur, staging, rows, psycopg2.extras)
                    if table != "api_payloads":
                        # Staged in PostgreSQL — free the in-memory rows before the (heavy)
                        # api_payloads generator runs, keeping the peak footprint to one
                        # phase at a time on small hosts.
                        build.rows_for(table).clear()
                for table in GOLD_TABLES:
                    staging = f"_staging_{table}"
                    cur.execute(f"DELETE FROM gold.{table} WHERE edition_year = %s", (build.year,))
                    columns = ", ".join(TABLE_COLUMNS[table])
                    cur.execute(
                        f"INSERT INTO gold.{table} ({columns}) "
                        f"SELECT {columns} FROM gold.{staging} WHERE edition_year = %s",
                        (build.year,),
                    )
                    cur.execute(f"DROP TABLE gold.{staging}")
        return counts


def _insert_rows(
    cur: Any,
    table: str,
    rows: Iterable[dict[str, Any]],
    extras: Any,
) -> int:
    base_table = table.removeprefix("_staging_")
    columns = TABLE_COLUMNS[base_table]
    template = "(" + ", ".join(["%s"] * len(columns)) + ")"
    sql = f"INSERT INTO gold.{table} ({', '.join(columns)}) VALUES %s"
    # Tables carrying multi-MB JSONB rows (full match detail / endpoint payloads) go in
    # tiny batches: a 100-row statement of those buffers hundreds of MB on both the client
    # and the PostgreSQL side, which OOM-kills the build on small hosts.
    chunk_size = 5 if base_table in {"api_payloads", "matches"} else 100
    count = 0
    chunk: list[dict[str, Any]] = []
    for row in rows:
        chunk.append(row)
        if len(chunk) < chunk_size:
            continue
        values = [
            tuple(_pg_value(row.get(column), extras) for column in columns)
            for row in chunk
        ]
        extras.execute_values(cur, sql, values, template=template, page_size=len(values))
        count += len(chunk)
        chunk = []
        if base_table == "api_payloads":
            gc.collect()
    if chunk:
        values = [
            tuple(_pg_value(row.get(column), extras) for column in columns)
            for row in chunk
        ]
        extras.execute_values(cur, sql, values, template=template, page_size=len(values))
        count += len(chunk)
        if base_table == "api_payloads":
            gc.collect()
    return count


def _pg_value(value: Any, extras: Any) -> Any:
    if isinstance(value, (dict, list)):
        return extras.Json(json_safe(value))
    # A missing pandas value read off a row is `float('nan')` (or pd.NA/NaT). psycopg2 would
    # write it as the literal string 'NaN' into TEXT columns — that is where "Posição: NaN" and
    # "Árbitro | NaN" came from in the UI (audit 2026-11-30) — and as a NaN NUMERIC otherwise.
    # Missing is NULL.
    if (isinstance(value, float) and value != value) or type(value).__name__ in {"NAType", "NaTType"}:
        return None
    return value
