from __future__ import annotations

import argparse
import copy
from pathlib import Path
from typing import Any, Iterable

import identity
from gold_schema import (
    GOLD_TABLES,
    GoldServingBuild,
    GoldServingRepository,
    gold_schema_sql,
)
from .config import WORLD_CUP_2026_EDITION
from webapp.kit_colors import kits_for
from webapp.thestatsapi_service import TheStatsApiBronzeService, json_safe, number



def build_gold_substrate(
    year: int = WORLD_CUP_2026_EDITION,
    *,
    data_root: Path | str = Path("data"),
    service: TheStatsApiBronzeService | None = None,
    include_api_payloads: bool = True,
) -> GoldServingBuild:
    service = service or TheStatsApiBronzeService(data_root)
    details = service._all_match_details(year)
    details_by_id = {
        str(detail["match"].get("match_id")): detail
        for detail in details
        if detail.get("match", {}).get("match_id")
    }
    fixtures = service.fixtures(year)
    matches = _match_rows(service, year, fixtures, details_by_id)
    standings_by_group = service.standings_by_group(year)
    standings = _standing_rows(year, standings_by_group)
    teams = service._curate_teams(service.team_rows(year, standings_by_group, details))
    players_agg = _player_scope_rows(service, year, details)
    summary = service.competition_summary(matches, players_agg, teams)
    substrate = {
        "matches": matches,
        "match_players": _match_player_rows(year, details),
        "match_shots": _match_shot_rows(year, details),
        "players_agg": players_agg,
        "teams_agg": _team_rows(year, teams),
        "standings": standings,
        "edition_summary": [_edition_summary_row(year, summary)],
    }
    return GoldServingBuild(
        year=year,
        api_payloads=_api_payload_rows(
            service,
            year,
            details=details,
            teams=teams,
            players_agg=players_agg,
            substrate=substrate,
            # --dry-run never touches Postgres, so there is no identity resolution —
            # payloads come back without internal_id/match_key in this mode.
            maps=identity.IdentityMaps(),
        ) if include_api_payloads else [],
        **substrate,
    )


def rebuild_gold_serving(
    year: int = WORLD_CUP_2026_EDITION,
    *,
    data_root: Path | str = Path("data"),
    database_url: str | None = None,
) -> GoldServingBuild:
    service = TheStatsApiBronzeService(data_root)
    build = build_gold_substrate(
        year,
        data_root=data_root,
        service=service,
        include_api_payloads=False,
    )
    counts = GoldServingRepository(database_url).replace_year(
        build,
        source="thestatsapi",
        api_payload_rows_factory=lambda maps: _api_payload_rows_from_bronze(service, year, maps),
    )
    # replace_year frees the substrate lists as it stages them, so the reported counts
    # come from what was actually inserted.
    return GoldServingBuild(
        year=build.year,
        **{table: [{} for _ in range(counts.get(table, 0))] for table in GOLD_TABLES},
    )


def _match_rows(
    service: TheStatsApiBronzeService,
    year: int,
    fixtures: list[dict[str, Any]],
    details_by_id: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    rows = []
    seen: set[str] = set()
    for fixture in sorted(fixtures, key=lambda item: str(item.get("utc_date") or "")):
        summary = service._match_summary(fixture, {})
        match_id = str(summary.get("match_id"))
        detail = details_by_id.get(match_id)
        if detail:
            summary.update(service._match_derived(detail))
        rows.append(_match_row(year, summary, detail))
        seen.add(match_id)
    for match_id, detail in sorted(details_by_id.items()):
        if match_id in seen:
            continue
        rows.append(_match_row(year, detail["match"], detail))
    return rows


def _match_row(
    year: int,
    match: dict[str, Any],
    detail: dict[str, Any] | None,
) -> dict[str, Any]:
    metrics = {
        str(row.get("metric")): row
        for row in (detail or {}).get("stats_comparison", [])
    }
    home = match.get("home_team")
    away = match.get("away_team")
    xg = metrics.get("expected_goals") or {}
    shots = metrics.get("total_shots") or {}
    return {
        "edition_year": year,
        "match_id": str(match.get("match_id")),
        "match_date": match.get("match_date"),
        "stage": match.get("stage"),
        "group_name": match.get("group_name"),
        "status": match.get("status"),
        "venue_name": match.get("venue") or match.get("stadium"),
        "venue_city": match.get("venue_city"),
        "referee": match.get("referee") or match.get("main_referee"),
        "home_team_id": match.get("home_team_id"),
        "home_team_name": home,
        "away_team_id": match.get("away_team_id"),
        "away_team_name": away,
        "home_score": number(match.get("home_score")),
        "away_score": number(match.get("away_score")),
        "penalty_home_score": number(match.get("penalty_home_score")),
        "penalty_away_score": number(match.get("penalty_away_score")),
        "winner_name": match.get("winner_name"),
        "decided_by": match.get("decided_by"),
        "home_xg": number(xg.get(home)),
        "away_xg": number(xg.get(away)),
        "home_shots": number(shots.get(home)),
        "away_shots": number(shots.get(away)),
        "detail": {
            "summary": (detail or {}).get("summary"),
            "stats_comparison": (detail or {}).get("stats_comparison", []),
            "comparison_bars": (detail or {}).get("comparison_bars", []),
            "match_story": (detail or {}).get("match_story", []),
            "lineups": (detail or {}).get("lineups", {}),
            "events": (detail or {}).get("events", []),
            "team_summary": (detail or {}).get("team_summary", []),
            "xg_flow": (detail or {}).get("xg_flow", []),
        },
    }


def _match_player_rows(year: int, details: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for detail in details:
        match_id = str(detail["match"].get("match_id"))
        for index, player in enumerate(detail.get("players", []), start=1):
            player_id = str(player.get("player_id") or f"{match_id}:player:{index}")
            rows.append(
                {
                    "edition_year": year,
                    "match_id": match_id,
                    "player_id": player_id,
                    "team_id": player.get("team_id"),
                    "team_name": player.get("team_name"),
                    "player_name": player.get("player_name"),
                    "position": player.get("position"),
                    "resolved_position": player.get("resolved_position"),
                    "benchmark_position": player.get("benchmark_position"),
                    "scope": "match",
                    "minutes_played": number(player.get("minutes_played")),
                    "goals": number(player.get("goals")),
                    "assists": number(player.get("assists")),
                    "xg": number(player.get("xg")),
                    "xa": number(player.get("xa")),
                    "shots": number(player.get("shots")),
                    "rating": number(player.get("rating")),
                    "impact_score": number(player.get("impact_score")),
                    "stats": player,
                }
            )
    return rows


def _match_shot_rows(year: int, details: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for detail in details:
        match_id = str(detail["match"].get("match_id"))
        for index, shot in enumerate(detail.get("shot_map", []), start=1):
            rows.append(
                {
                    "edition_year": year,
                    "match_id": match_id,
                    "shot_id": str(shot.get("shot_id") or f"{match_id}:shot:{index}"),
                    "team_id": shot.get("team_id"),
                    "team_name": shot.get("team_name"),
                    "player_id": shot.get("player_id"),
                    "player_name": shot.get("player_name"),
                    "minute": number(shot.get("minute")),
                    "x": number(shot.get("x")),
                    "y": number(shot.get("y")),
                    "xg": number(shot.get("xg")),
                    "body_part": shot.get("body_part"),
                    "shot_type": shot.get("shot_type"),
                    "shot_outcome": shot.get("shot_outcome"),
                    "is_goal": shot.get("is_goal"),
                    "is_on_target": shot.get("is_on_target"),
                    "is_penalty": shot.get("is_penalty"),
                    "payload": shot,
                }
            )
    return rows


def _player_scope_rows(
    service: TheStatsApiBronzeService,
    year: int,
    details: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    rows = []
    scopes = {
        "all": details,
        "group_stage": [detail for detail in details if _is_group_match(detail["match"])],
        "knockout": [detail for detail in details if not _is_group_match(detail["match"])],
    }
    for scope, scoped_details in scopes.items():
        if not scoped_details:
            continue
        players = service._aggregate_player_analytics(
            service._aggregate_players(scoped_details, year)
        )
        rows.extend(_player_rows(year, scope, players))
    return rows


def _player_rows(year: int, scope: str, players: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for player in players:
        player_id = player.get("player_id")
        if not player_id:
            continue
        rows.append(
            {
                "edition_year": year,
                "scope": scope,
                "player_id": str(player_id),
                "player_name": player.get("player_name"),
                "team_id": player.get("team_id"),
                "team_name": player.get("team_name"),
                "position": player.get("position"),
                "resolved_position": player.get("resolved_position"),
                "benchmark_position": player.get("benchmark_position"),
                "games": number(player.get("games")),
                "minutes_played": number(player.get("minutes_played")),
                "goals": number(player.get("goals")),
                "assists": number(player.get("assists")),
                "xg": number(player.get("xg")),
                "xa": number(player.get("xa")),
                "shots": number(player.get("shots")),
                "rating": number(player.get("rating")),
                "impact_score": number(player.get("impact_score") or player.get("profile_score")),
                "radar": player.get("radar") or [],
                "radar_dimensions": player.get("radar_dimensions") or {},
                "benchmarks": player.get("benchmarks") or {},
                "stats": player,
            }
        )
    return rows


def _team_rows(year: int, teams: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for team in teams:
        team_id = team.get("team_id")
        if not team_id:
            continue
        rows.append(
            {
                "edition_year": year,
                "team_id": str(team_id),
                "team_name": team.get("team_name"),
                "group_name": team.get("group_name"),
                "played": number(team.get("played")),
                "wins": number(team.get("wins")),
                "draws": number(team.get("draws")),
                "losses": number(team.get("losses")),
                "points": number(team.get("points")),
                "goals_for": number(team.get("goals_for")),
                "goals_against": number(team.get("goals_against")),
                "goal_difference": number(team.get("goal_difference")),
                "xg": number(team.get("xg")),
                "xga": number(team.get("xga")),
                "xg_difference": number(team.get("xg_difference")),
                "shots": number(team.get("shots")),
                "stats": team,
            }
        )
    return rows


def _standing_rows(
    year: int,
    standings_by_group: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    rows = []
    for group_name, group_rows in standings_by_group.items():
        for index, row in enumerate(group_rows, start=1):
            position = number(row.get("position")) or index
            team_id = row.get("team_id") or f"{group_name}:{position}:{row.get('team_name')}"
            rows.append(
                {
                    "edition_year": year,
                    "group_name": str(group_name),
                    "position": int(position),
                    "team_id": str(team_id),
                    "team_name": row.get("team_name"),
                    "played": number(row.get("played")),
                    "wins": number(row.get("wins")),
                    "draws": number(row.get("draws")),
                    "losses": number(row.get("losses")),
                    "points": number(row.get("points")),
                    "goals_for": number(row.get("goals_for")),
                    "goals_against": number(row.get("goals_against")),
                    "goal_difference": number(row.get("goal_difference")),
                    "classification_status": row.get("classification_status"),
                    "row": row,
                }
            )
    return rows


def _edition_summary_row(year: int, summary: dict[str, Any]) -> dict[str, Any]:
    return {
        "edition_year": year,
        "matches": number(summary.get("matches")),
        "finished": number(summary.get("finished")),
        "teams": number(summary.get("teams")),
        "players": number(summary.get("players")),
        "goals": number(summary.get("goals")),
        "shots": number(summary.get("shots")),
        "xg": number(summary.get("xg")),
        "summary": summary,
    }


def _api_payload_rows(
    service: TheStatsApiBronzeService,
    year: int,
    *,
    details: list[dict[str, Any]],
    teams: list[dict[str, Any]],
    players_agg: list[dict[str, Any]],
    substrate: dict[str, list[dict[str, Any]]],
    maps: identity.IdentityMaps,
) -> list[dict[str, Any]]:
    return list(
        _iter_api_payload_rows(
            service,
            year,
            details=details,
            teams=teams,
            players_agg=players_agg,
            substrate=substrate,
            maps=maps,
        )
    )


def _api_payload_rows_from_bronze(
    service: TheStatsApiBronzeService,
    year: int,
    maps: identity.IdentityMaps,
) -> Iterable[dict[str, Any]]:
    def add(
        endpoint: str,
        payload: dict[str, Any],
        *,
        entity_id: Any = "",
        scope: str = "",
    ) -> dict[str, Any]:
        return {
            "edition_year": year,
            "endpoint": endpoint,
            "entity_id": str(entity_id or ""),
            "scope": scope,
            # deepcopy first: `payload` often shares nested dicts (match/team/player
            # objects from `details`/`teams`/etc.) with other payloads still to be
            # built later in this same generator — enrich_payload mutates ids in
            # place, and without the copy that mutation would leak into those
            # shared objects, corrupting business logic downstream that still
            # expects raw ids (e.g. match-scoped player_detail matching by raw
            # player_id against a `details` entry already swapped to internal ids).
            "payload": json_safe(identity.enrich_payload(copy.deepcopy(payload), maps)),
        }

    yield add("overview", service.overview(year))
    yield add("competition", service.competition(year))
    yield add("matches", service.matches(year))
    yield add("teams", service.teams(year))
    yield add("players", service.players(year))
    yield add("profiles", service.profiles(year))
    yield add("shots", service.shots(year))
    yield add("thestatsapi_match", service.opening_match(year))
    data_service = _legacy_data_service(service.data_root)
    yield add("official_metrics", data_service.official_metrics(year))
    yield add("availability", data_service.availability(year))

    details = service._all_match_details(year)
    standings_by_group = service.standings_by_group(year)
    teams = service._curate_teams(service.team_rows(year, standings_by_group, details))
    players_agg = _player_scope_rows(service, year, details)
    substrate = {
        "match_players": _match_player_rows(year, details),
    }
    yield from _iter_api_payload_rows(
        service,
        year,
        details=details,
        teams=teams,
        players_agg=players_agg,
        substrate=substrate,
        maps=maps,
        include_collection_payloads=False,
    )


def _iter_api_payload_rows(
    service: TheStatsApiBronzeService,
    year: int,
    *,
    details: list[dict[str, Any]],
    teams: list[dict[str, Any]],
    players_agg: list[dict[str, Any]],
    substrate: dict[str, list[dict[str, Any]]],
    maps: identity.IdentityMaps,
    include_collection_payloads: bool = True,
) -> Iterable[dict[str, Any]]:

    def add(
        endpoint: str,
        payload: dict[str, Any],
        *,
        entity_id: Any = "",
        scope: str = "",
    ) -> dict[str, Any]:
        return {
            "edition_year": year,
            "endpoint": endpoint,
            "entity_id": str(entity_id or ""),
            "scope": scope,
            # deepcopy first: `payload` often shares nested dicts (match/team/player
            # objects from `details`/`teams`/etc.) with other payloads still to be
            # built later in this same generator — enrich_payload mutates ids in
            # place, and without the copy that mutation would leak into those
            # shared objects, corrupting business logic downstream that still
            # expects raw ids (e.g. match-scoped player_detail matching by raw
            # player_id against a `details` entry already swapped to internal ids).
            "payload": json_safe(identity.enrich_payload(copy.deepcopy(payload), maps)),
        }

    if include_collection_payloads:
        yield add("overview", service.overview(year))
        yield add("competition", service.competition(year))
        yield add("matches", service.matches(year))
        yield add("teams", service.teams(year))
        yield add("players", service.players(year))
        yield add("profiles", service.profiles(year))
        yield add("shots", service.shots(year))
        yield add("thestatsapi_match", service.opening_match(year))
        data_service = _legacy_data_service(service.data_root)
        yield add("official_metrics", data_service.official_metrics(year))
        yield add("availability", data_service.availability(year))

    bundled_match_ids = set()
    for detail in details:
        match_id = detail.get("match", {}).get("match_id")
        if match_id:
            bundled_match_ids.add(match_id)
            yield add("match_detail", detail, entity_id=match_id)

    # Scheduled fixtures with no bundle yet still get a match_detail row — a lightweight
    # pre-match comparison instead of the endpoint being silently missing from gold.
    teams_by_id = {str(team.get("team_id")): team for team in teams if team.get("team_id")}
    # knockout_state()/_knockout_resolved_matches() need the flattened fixture shape
    # (home_team as a plain string), not the raw provider shape service.fixtures(year)
    # returns (home_team as a nested {id, name} dict) — flatten once, reuse both below.
    flattened_fixtures = [service._match_summary(fixture, {}) for fixture in service.fixtures(year)]
    knockout_resolved = service._knockout_resolved_matches(flattened_fixtures)
    for match in flattened_fixtures:
        match_id = match.get("match_id")
        if not match_id or match_id in bundled_match_ids:
            continue
        resolved = knockout_resolved.get(match_id)
        if resolved:
            match = {**match, **resolved}
            # Kits were computed against the still-unresolved fixture (placeholder team
            # names, or third_place's missing stage) — recompute now that home_team/
            # away_team/stage reflect the real matchup.
            kits = kits_for(year, match.get("stage"), match.get("group_name"), match.get("home_team"), match.get("away_team"))
            match["home_kit"] = (kits or {}).get(match.get("home_team"))
            match["away_kit"] = (kits or {}).get(match.get("away_team"))
        prognosis = service._build_fixture_prognosis(
            year, match, teams_by_id.get(match.get("home_team_id")), teams_by_id.get(match.get("away_team_id"))
        )
        if prognosis:
            yield add("match_detail", prognosis, entity_id=match_id)

    team_ids = sorted({str(team.get("team_id")) for team in teams if team.get("team_id")})
    for team_id in team_ids:
        yield add(
            "team_detail",
            service._team_detail_from_details(year, team_id, details),
            entity_id=team_id,
        )

    scope_details = {
        "all": details,
        "group_stage": [detail for detail in details if _is_group_match(detail["match"])],
        "knockout": [detail for detail in details if not _is_group_match(detail["match"])],
    }
    scoped_players_cache: dict[str, list[dict[str, Any]]] = {
        scope: service._aggregate_player_analytics(
            service._aggregate_players(scoped_details, year)
        )
        for scope, scoped_details in scope_details.items()
        if scoped_details
    }
    player_ids_by_scope: dict[str, set[str]] = {
        scope: {
            str(row.get("player_id"))
            for row in scoped_players
            if row.get("player_id")
        }
        for scope, scoped_players in scoped_players_cache.items()
    }
    for scope, player_ids in sorted(player_ids_by_scope.items()):
        for player_id in sorted(player_ids):
            yield add(
                "player_detail",
                service._player_detail_from_details(
                    year,
                    player_id,
                    details,
                    scope=scope,
                    scoped_players=scoped_players_cache[scope],
                ),
                entity_id=player_id,
                scope=scope,
            )

    match_scope_cache: dict[str, list[dict[str, Any]]] = {}
    detail_by_match_id = {
        str(detail["match"].get("match_id")): detail
        for detail in details
        if detail.get("match", {}).get("match_id")
    }
    for row in substrate["match_players"]:
        player_id = row.get("player_id")
        match_id = row.get("match_id")
        if not player_id or not match_id:
            continue
        match_id = str(match_id)
        if match_id not in match_scope_cache:
            match_detail = detail_by_match_id.get(match_id)
            match_scope_cache[match_id] = service._aggregate_player_analytics(
                service._aggregate_players([match_detail] if match_detail else [], year)
            )
        yield add(
            "player_detail",
            service._player_detail_from_details(
                year,
                str(player_id),
                [detail_by_match_id[match_id]] if match_id in detail_by_match_id else details,
                scope="match",
                match_id=match_id,
                scoped_players=match_scope_cache[match_id],
            ),
            entity_id=player_id,
            scope=f"match:{match_id}",
        )


class _NoGoldPayloads:
    def get_payload(
        self,
        year: int,
        endpoint: str,
        *,
        entity_id: str | None = None,
        scope: str | None = None,
    ) -> None:
        return None


def _legacy_data_service(data_root: Path) -> Any:
    from webapp.data_service import DataService

    return DataService(data_root, gold_payload_repository=_NoGoldPayloads())


def _is_group_match(match: dict[str, Any]) -> bool:
    return bool(match.get("group_name")) or "group" in str(match.get("stage") or "").casefold()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build TheStatsAPI World Cup 2026 serving gold substrate from local Bronze."
    )
    parser.add_argument("--year", type=int, default=WORLD_CUP_2026_EDITION)
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument("--database-url", default=None)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only read Bronze and print row counts; do not write PostgreSQL.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    build = (
        build_gold_substrate(args.year, data_root=args.data_root)
        if args.dry_run
        else rebuild_gold_serving(
            args.year,
            data_root=args.data_root,
            database_url=args.database_url,
        )
    )
    action = "validated" if args.dry_run else "materialized"
    counts = ", ".join(f"{table}={count}" for table, count in build.counts.items())
    print(f"TheStatsAPI serving gold {action} for {args.year}: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
