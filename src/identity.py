"""Internal identity resolution: external source ids -> project-owned
surrogate ids. Shared across every ingestion pipeline (`thestatsapi`,
`statsbomb`, ...) — each one calls `resolve_identity_from_build` with its own
`source` tag ("thestatsapi", "statsbomb"), and every source funnels into the
same `core.teams`/`core.players`/`core.matches`/`core.external_ids` registry.

Resolved directly from the in-memory `GoldServingBuild` substrate, *before*
anything is written to `gold.*` — see `GoldServingRepository.replace_year` in
gold_schema.py. `core.*` is a persistent registry that survives gold
rebuilds: a given (source, external_id) pair always resolves to the same
internal id, no matter how many times gold is rebuilt from bronze. Different
sources never resolve to the same internal id automatically — see
specs/018-internal-ids/ and specs/019-statsbomb-multi-edition/ for the design
(and why cross-source entity unification is explicitly out of scope).
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable

# Matches "Group H Winner" / "Group J Runner-up" — the schedule's bracket-slot
# placeholders before the knockout draw resolves. Deliberately doesn't cover
# "Group A/B/C/D 3rd Place" (depends on which 8 of 12 third-place teams
# qualify — that resolution lives in each pipeline's own knockout-state logic,
# out of scope for this fallback) or "Match 74 Winner" (round of 16+, needs
# another match already resolved).
_GROUP_SLOT_RE = re.compile(r"^Group ([A-Za-z])\s+(Winner|Runner-up)$")


@dataclass(frozen=True)
class IdentityMaps:
    """External id (one source) -> internal id, resolved for one build."""

    team: dict[str, int] = field(default_factory=dict)
    player: dict[str, int] = field(default_factory=dict)
    match: dict[str, int] = field(default_factory=dict)
    match_key: dict[str, str] = field(default_factory=dict)


def _default_schedule_csv(year: int) -> Path:
    return Path(f"docs/world_cup_{year}_official_schedule.csv")


def resolve_identity_from_build(
    cur: Any,
    year: int,
    build: Any,
    *,
    source: str,
    schedule_csv: Path | str | None = None,
) -> tuple[IdentityMaps, dict[str, int]]:
    """Resolve every external id in `build` (tagged `source`) into core.*
    internal ids and stamp `*_internal_id` / `match_key` onto each row dict
    *in place*, so the normal gold insert path picks them up like any other
    column.

    Returns (maps, report) — `maps` is reused to enrich api_payloads JSON
    bodies with the same ids/keys (see `enrich_payload`).
    """
    _load_official_schedule(cur, schedule_csv or _default_schedule_csv(year))

    team_names = _collect_names(
        build,
        [
            ("matches", "home_team_id", "home_team_name"),
            ("matches", "away_team_id", "away_team_name"),
            ("match_players", "team_id", "team_name"),
            ("match_shots", "team_id", "team_name"),
            ("teams_agg", "team_id", "team_name"),
            ("standings", "team_id", "team_name"),
        ],
    )
    # A player's domestic club (club_team_id/club_name, e.g. "Real Madrid") is a
    # different entity than the World Cup squads above, but it's still just a
    # "team" as far as this source/core.teams is concerned — same registry, same
    # UNIQUE(source, entity_type, external_id) external_ids row shape. Only lives
    # nested inside the raw player dict (the `stats` JSONB column), not as a
    # top-level substrate column, so it needs its own collection pass.
    for club_id, club_name in _collect_club_team_names(build).items():
        if club_id not in team_names or (club_name and not team_names[club_id]):
            team_names[club_id] = club_name
    team_map = _resolve_entities(cur, source, "team", team_names)
    player_map = _resolve_entities(
        cur,
        source,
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
    match_map = _resolve_matches(cur, source, year, build)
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


# Some nested shapes reference a player/team by a bare `id` field instead of
# player_id/team_id (lineup entries, comparable-teams rows) — too ambiguous to
# swap everywhere (an "id" could be anything), so it's only swapped right
# below one of these known parent keys.
_BARE_ID_HINTS = {
    "starting_xi": "player",
    "substitutes": "player",
    "comparable_players": "player",
    "comparable_teams": "team",
}


def enrich_payload(value: Any, maps: IdentityMaps, key_hint: str | None = None) -> Any:
    """Recursively replace every external id in a payload tree with the
    internal id — *in place, under the same field name* (match_id, team_id,
    player_id, home_team_id, away_team_id, club_team_id, winner_id,
    eliminated_id, plus a handful of bare `id` fields disambiguated by
    `_BARE_ID_HINTS`) — plus `match_key` alongside match_id. No external id is
    left in the response body; the field name stays stable so existing
    consumers keying off it (joins, filters, highlighting) keep working
    unchanged, they just get a different id space.
    Mutates `value` in place and returns it for convenience.
    """
    if isinstance(value, dict):
        _swap_with_match_key(value, maps)
        _swap(value, "team_id", maps.team)
        _swap(value, "player_id", maps.player)
        _swap(value, "home_team_id", maps.team)
        _swap(value, "away_team_id", maps.team)
        _swap(value, "club_team_id", maps.team)
        _swap(value, "winner_id", maps.team)
        _swap(value, "eliminated_id", maps.team)
        bare_kind = _BARE_ID_HINTS.get(key_hint or "")
        if bare_kind == "player":
            _swap(value, "id", maps.player)
        elif bare_kind == "team":
            _swap(value, "id", maps.team)
        for child_key, child_value in value.items():
            enrich_payload(child_value, maps, key_hint=child_key)
    elif isinstance(value, list):
        for item in value:
            enrich_payload(item, maps, key_hint=key_hint)
    return value


def _swap_with_match_key(row: dict[str, Any], maps: IdentityMaps) -> None:
    raw = row.get("match_id")
    if raw is None:
        return
    key = maps.match_key.get(str(raw))
    if key:
        row["match_key"] = key
    _swap(row, "match_id", maps.match)


def _swap(row: dict[str, Any], id_field: str, mapping: dict[str, int]) -> None:
    raw = row.get(id_field)
    if raw is None:
        return
    internal_id = mapping.get(str(raw))
    if internal_id is not None:
        row[id_field] = internal_id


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


def _collect_club_team_names(build: Any) -> dict[str, str | None]:
    names: dict[str, str | None] = {}
    for table in ("players_agg", "match_players"):
        for row in build.rows_for(table):
            stats = row.get("stats") or {}
            club_id = stats.get("club_team_id")
            if not club_id:
                continue
            club_name = stats.get("club_name")
            if club_id not in names or (club_name and not names[club_id]):
                names[club_id] = club_name
    return names


def _resolve_entities(cur: Any, source: str, entity_type: str, names: dict[str, str | None]) -> dict[str, int]:
    return {
        external_id: _resolve_or_create_simple(cur, source, entity_type, external_id, name)
        for external_id, name in names.items()
    }


def _resolve_or_create_simple(cur: Any, source: str, entity_type: str, external_id: str, name: str | None) -> int:
    internal_id = _lookup_external(cur, source, entity_type, external_id)
    if internal_id is not None:
        return internal_id
    table = "core.teams" if entity_type == "team" else "core.players"
    cur.execute(f"INSERT INTO {table} (display_name) VALUES (%s) RETURNING id", (name,))
    internal_id = cur.fetchone()[0]
    _link_external(cur, source, entity_type, external_id, internal_id)
    return internal_id


def _resolve_matches(cur: Any, source: str, year: int, build: Any) -> dict[str, int]:
    match_ids = {row.get("match_id") for row in build.matches if row.get("match_id")}
    result: dict[str, int] = {}
    for match_id in match_ids:
        internal_id = _lookup_external(cur, source, "match", match_id)
        if internal_id is None:
            cur.execute("INSERT INTO core.matches (edition_year) VALUES (%s) RETURNING id", (year,))
            internal_id = cur.fetchone()[0]
            _link_external(cur, source, "match", match_id, internal_id)
        result[match_id] = internal_id
    return result


def _lookup_external(cur: Any, source: str, entity_type: str, external_id: str) -> int | None:
    cur.execute(
        "SELECT internal_id FROM core.external_ids "
        "WHERE source = %s AND entity_type = %s AND external_id = %s",
        (source, entity_type, external_id),
    )
    row = cur.fetchone()
    return row[0] if row else None


def _link_external(cur: Any, source: str, entity_type: str, external_id: str, internal_id: int) -> None:
    cur.execute(
        """
        INSERT INTO core.external_ids (entity_type, internal_id, source, external_id)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (source, entity_type, external_id) DO NOTHING
        """,
        (entity_type, internal_id, source, external_id),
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


def _venue_date_candidates(
    schedule: list[tuple[Any, ...]], claimed: set[int], venue: str, local_date: Any
) -> list[int]:
    """Official match numbers at `venue` within +/-1 day of `local_date` (the tolerance absorbs the
    UTC/local calendar-day boundary). When more than one qualifies — two matches at the same stadium
    on consecutive days, e.g. the 2019 semi-finals at Groupama Stadium (2 and 3 July) — the exact
    date breaks the tie instead of leaving both unresolved."""
    near = [
        (number, sched_date)
        for number, sched_date, sched_venue, _stage, _a, _b in schedule
        if number not in claimed
        and sched_date is not None
        and (sched_venue or "").strip().casefold() == venue
        and abs((sched_date - local_date).days) <= 1
    ]
    if len(near) > 1:
        exact = [number for number, sched_date in near if sched_date == local_date]
        if len(exact) == 1:
            return exact
    return [number for number, _sched_date in near]


def _stamp_match_keys(cur: Any, year: int, build: Any, match_map: dict[str, int]) -> dict[str, str]:
    """Join each match's (venue, local date) against core.official_schedule
    — validated as a unique key across the 104 official 2026 matches (see
    specs/018-internal-ids/) — tolerating +/-1 day to absorb the UTC/local
    calendar-day boundary. Only matches with exactly one candidate are
    stamped; ambiguous/unmatched ones fall through to the next strategy
    below instead of a guess.

    Two fallbacks for matches with no venue in bronze (an incomplete
    match_detail bundle):
    1. Stage name alone: "Final"/"Third Place" only happen once in the
       whole tournament, no date/venue needed.
    2. Bracket-slot placeholders ("Group H Winner", "Group J Runner-up")
       resolved against core.matches' own group standings — works for any
       stage as long as both sides are single-group Winner/Runner-up slots
       (not "3rd place", which depends on which 8 of 12 qualify, nor
       "Match N Winner", which needs another match already resolved).

    Already-claimed official_match_numbers (from a prior build, or claimed
    earlier in this same pass) are never reused — a genuine ambiguity stays
    unresolved rather than colliding with core.matches.match_key's UNIQUE
    constraint. This function is edition-agnostic (works the same for any
    `core.official_schedule` rows matching `year`), so it applies unchanged
    to every source (thestatsapi, statsbomb).
    """
    cur.execute(
        "SELECT official_match_number, match_date, venue_name, stage, team_a, team_b "
        "FROM core.official_schedule WHERE edition_year = %s",
        (year,),
    )
    schedule = cur.fetchall()

    cur.execute(
        "SELECT official_match_number FROM core.matches WHERE edition_year = %s AND official_match_number IS NOT NULL",
        (year,),
    )
    claimed = {row[0] for row in cur.fetchall()}

    # A match already resolved in a prior build keeps its match_key untouched —
    # it must NOT re-enter the candidate search below, since its own number is
    # (correctly) already in `claimed`, which would make it find zero
    # candidates for itself and look unresolved.
    cur.execute(
        "SELECT id, match_key FROM core.matches WHERE edition_year = %s AND match_key IS NOT NULL",
        (year,),
    )
    already_resolved = dict(cur.fetchall())

    standings_by_slot = {
        (str(row.get("group_name") or "").strip().upper(), int(row["position"])): row.get("team_name")
        for row in build.standings
        if row.get("group_name") and row.get("position")
    }

    match_key_map: dict[str, str] = {}
    updates: list[tuple[int, str, int]] = []

    def claim(match_id: str, internal_id: int, number: int) -> None:
        match_key = f"{year}-{number}"
        match_key_map[match_id] = match_key
        updates.append((internal_id, match_key, number))
        claimed.add(number)

    unresolved: list[tuple[dict[str, Any], str, int]] = []
    for row in build.matches:
        match_id = row.get("match_id")
        internal_id = match_map.get(match_id)
        if not match_id or internal_id is None:
            continue
        if internal_id in already_resolved:
            match_key_map[match_id] = already_resolved[internal_id]
            continue
        venue = (row.get("venue_name") or "").strip().casefold()
        local_date = _parse_utc_date(row.get("match_date"))
        candidates = (
            _venue_date_candidates(schedule, claimed, venue, local_date)
            if venue and local_date is not None
            else []
        )
        if len(candidates) == 1:
            claim(match_id, internal_id, candidates[0])
        else:
            unresolved.append((row, match_id, internal_id))

    still_unresolved = []
    for row, match_id, internal_id in unresolved:
        stage = (row.get("stage") or "").strip().casefold()
        candidates = [
            number for number, _date, _venue, sched_stage, _a, _b in schedule
            if number not in claimed and stage and (sched_stage or "").strip().casefold() == stage
        ]
        if len(candidates) == 1:
            claim(match_id, internal_id, candidates[0])
        else:
            still_unresolved.append((row, match_id, internal_id))

    for row, match_id, internal_id in still_unresolved:
        home = (row.get("home_team_name") or "").strip().casefold()
        away = (row.get("away_team_name") or "").strip().casefold()
        if not home or not away:
            continue
        candidates = []
        for number, _date, _venue, _stage, team_a, team_b in schedule:
            if number in claimed:
                continue
            resolved_a = _resolve_group_slot(team_a, standings_by_slot)
            resolved_b = _resolve_group_slot(team_b, standings_by_slot)
            if resolved_a is None or resolved_b is None:
                continue
            pair = {resolved_a.strip().casefold(), resolved_b.strip().casefold()}
            if pair == {home, away}:
                candidates.append(number)
        if len(candidates) == 1:
            claim(match_id, internal_id, candidates[0])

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


def _resolve_group_slot(placeholder: Any, standings_by_slot: dict[tuple[str, int], str | None]) -> str | None:
    if not placeholder:
        return None
    match = _GROUP_SLOT_RE.match(str(placeholder).strip())
    if not match:
        return None
    group, kind = match.group(1).upper(), match.group(2)
    position = 1 if kind == "Winner" else 2
    return standings_by_slot.get((group, position))
