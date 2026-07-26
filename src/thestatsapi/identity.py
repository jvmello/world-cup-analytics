"""Internal identity resolution: TheStatsAPI ids -> project-owned surrogate ids.

Resolved directly from the in-memory `GoldServingBuild` substrate, *before*
anything is written to `gold.*` — see `GoldServingRepository.replace_year` in
serving.py. `core.*` is a persistent registry that survives gold rebuilds: a
TheStatsAPI id always resolves to the same internal id, no matter how many
times gold is rebuilt from bronze. See specs/018-internal-ids/ for the design.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable

SOURCE = "thestatsapi"
DEFAULT_SCHEDULE_CSV = Path("docs/world_cup_2026_official_schedule.csv")


@dataclass(frozen=True)
class IdentityMaps:
    """Raw TheStatsAPI id -> internal id, resolved for one build."""

    team: dict[str, int] = field(default_factory=dict)
    player: dict[str, int] = field(default_factory=dict)
    match: dict[str, int] = field(default_factory=dict)
    match_key: dict[str, str] = field(default_factory=dict)


def resolve_identity_from_build(
    cur: Any,
    year: int,
    build: Any,
    *,
    schedule_csv: Path | str = DEFAULT_SCHEDULE_CSV,
) -> tuple[IdentityMaps, dict[str, int]]:
    """Resolve every TheStatsAPI id in `build` into core.* internal ids and
    stamp `*_internal_id` / `match_key` onto each row dict *in place*, so the
    normal gold insert path picks them up like any other column.

    Returns (maps, report) — `maps` is reused to enrich api_payloads JSON
    bodies with the same ids/keys (see `enrich_payload`).
    """
    _load_official_schedule(cur, schedule_csv)

    team_map = _resolve_entities(
        cur,
        "team",
        _collect_names(
            build,
            [
                ("matches", "home_team_id", "home_team_name"),
                ("matches", "away_team_id", "away_team_name"),
                ("match_players", "team_id", "team_name"),
                ("match_shots", "team_id", "team_name"),
                ("teams_agg", "team_id", "team_name"),
                ("standings", "team_id", "team_name"),
            ],
        ),
    )
    player_map = _resolve_entities(
        cur,
        "player",
        _collect_names(
            build,
            [
                ("match_players", "player_id", "player_name"),
                ("match_shots", "player_id", "player_name"),
                ("players_agg", "player_id", "player_name"),
            ],
        ),
    )
    match_map = _resolve_matches(cur, year, build)
    match_key_map = _stamp_match_keys(cur, year, build, match_map)

    for row in build.matches:
        row["match_internal_id"] = match_map.get(row.get("match_id"))
        row["match_key"] = match_key_map.get(row.get("match_id"))
        row["home_team_internal_id"] = team_map.get(row.get("home_team_id"))
        row["away_team_internal_id"] = team_map.get(row.get("away_team_id"))
    for row in build.match_players:
        row["match_internal_id"] = match_map.get(row.get("match_id"))
        row["team_internal_id"] = team_map.get(row.get("team_id"))
        row["player_internal_id"] = player_map.get(row.get("player_id"))
    for row in build.match_shots:
        row["match_internal_id"] = match_map.get(row.get("match_id"))
        row["team_internal_id"] = team_map.get(row.get("team_id"))
        row["player_internal_id"] = player_map.get(row.get("player_id"))
    for row in build.players_agg:
        row["player_internal_id"] = player_map.get(row.get("player_id"))
        row["team_internal_id"] = team_map.get(row.get("team_id"))
    for row in build.teams_agg:
        row["team_internal_id"] = team_map.get(row.get("team_id"))
    for row in build.standings:
        row["team_internal_id"] = team_map.get(row.get("team_id"))

    match_ids = {row.get("match_id") for row in build.matches if row.get("match_id")}
    report = {
        "teams_resolved": len(team_map),
        "players_resolved": len(player_map),
        "matches_resolved": len(match_map),
        "matches_without_match_key": sum(1 for mid in match_ids if not match_key_map.get(mid)),
    }
    return IdentityMaps(team=team_map, player=player_map, match=match_map, match_key=match_key_map), report


def enrich_payload(value: Any, maps: IdentityMaps) -> Any:
    """Recursively inject `*_internal_id` (and `match_key`) into a payload
    tree wherever a recognized raw TheStatsAPI id field is found — mirrors
    the gold.* column names 1:1 (match_internal_id, team_internal_id,
    player_internal_id, home/away_team_internal_id) so the same field always
    means the same thing everywhere in the public API, list or detail.
    Mutates `value` in place and returns it for convenience.
    """
    if isinstance(value, dict):
        _stamp(value, "match_id", "match_internal_id", maps.match)
        if value.get("match_id") in maps.match_key:
            value["match_key"] = maps.match_key[value["match_id"]]
        _stamp(value, "team_id", "team_internal_id", maps.team)
        _stamp(value, "player_id", "player_internal_id", maps.player)
        _stamp(value, "home_team_id", "home_team_internal_id", maps.team)
        _stamp(value, "away_team_id", "away_team_internal_id", maps.team)
        for child in value.values():
            enrich_payload(child, maps)
    elif isinstance(value, list):
        for item in value:
            enrich_payload(item, maps)
    return value


def _stamp(row: dict[str, Any], id_field: str, internal_field: str, mapping: dict[str, int]) -> None:
    raw = row.get(id_field)
    if raw is None:
        return
    internal_id = mapping.get(str(raw))
    if internal_id is not None:
        row[internal_field] = internal_id


def _collect_names(
    build: Any,
    sources: Iterable[tuple[str, str, str]],
) -> dict[str, str | None]:
    names: dict[str, str | None] = {}
    for table, id_field, name_field in sources:
        for row in build.rows_for(table):
            external_id = row.get(id_field)
            if not external_id:
                continue
            name = row.get(name_field)
            if external_id not in names or (name and not names[external_id]):
                names[external_id] = name
    return names


def _resolve_entities(cur: Any, entity_type: str, names: dict[str, str | None]) -> dict[str, int]:
    return {
        external_id: _resolve_or_create_simple(cur, entity_type, external_id, name)
        for external_id, name in names.items()
    }


def _resolve_or_create_simple(cur: Any, entity_type: str, external_id: str, name: str | None) -> int:
    internal_id = _lookup_external(cur, entity_type, external_id)
    if internal_id is not None:
        return internal_id
    table = "core.teams" if entity_type == "team" else "core.players"
    cur.execute(f"INSERT INTO {table} (display_name) VALUES (%s) RETURNING id", (name,))
    internal_id = cur.fetchone()[0]
    _link_external(cur, entity_type, external_id, internal_id)
    return internal_id


def _resolve_matches(cur: Any, year: int, build: Any) -> dict[str, int]:
    match_ids = {row.get("match_id") for row in build.matches if row.get("match_id")}
    result: dict[str, int] = {}
    for match_id in match_ids:
        internal_id = _lookup_external(cur, "match", match_id)
        if internal_id is None:
            cur.execute("INSERT INTO core.matches (edition_year) VALUES (%s) RETURNING id", (year,))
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
                    int(record["year"]) if record.get("year") else 2026,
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


def _stamp_match_keys(cur: Any, year: int, build: Any, match_map: dict[str, int]) -> dict[str, str]:
    """Join each match's (venue, local date) against core.official_schedule
    — validated as a unique key across the 104 official 2026 matches (see
    specs/018-internal-ids/) — tolerating +/-1 day to absorb the UTC/local
    calendar-day boundary. Only matches with exactly one candidate are
    stamped; ambiguous/unmatched ones are left out of the map (and out of
    core.matches.match_key) for manual review instead of a guess.
    """
    cur.execute(
        "SELECT official_match_number, match_date, venue_name FROM core.official_schedule WHERE edition_year = %s",
        (year,),
    )
    schedule = cur.fetchall()

    match_key_map: dict[str, str] = {}
    updates: list[tuple[int, str, int]] = []
    for row in build.matches:
        match_id = row.get("match_id")
        internal_id = match_map.get(match_id)
        if not match_id or internal_id is None:
            continue
        venue = (row.get("venue_name") or "").strip().casefold()
        local_date = _parse_utc_date(row.get("match_date"))
        if not venue or local_date is None:
            continue
        candidates = [
            number
            for number, sched_date, sched_venue in schedule
            if sched_date is not None
            and (sched_venue or "").strip().casefold() == venue
            and abs((sched_date - local_date).days) <= 1
        ]
        if len(candidates) == 1:
            match_key = f"{year}-{candidates[0]}"
            match_key_map[match_id] = match_key
            updates.append((internal_id, match_key, candidates[0]))

    if updates:
        import psycopg2.extras

        psycopg2.extras.execute_values(
            cur,
            """
            UPDATE core.matches AS cm
            SET match_key = v.match_key, official_match_number = v.official_match_number
            FROM (VALUES %s) AS v(id, match_key, official_match_number)
            WHERE cm.id = v.id AND cm.match_key IS NULL
            """,
            updates,
            template="(%s, %s, %s::int)",
        )
    return match_key_map


def _parse_utc_date(value: Any) -> date | None:
    if not value:
        return None
    text = str(value)
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None
