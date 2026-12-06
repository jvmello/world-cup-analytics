from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from thestatsapi.serving import (
    GOLD_TABLES,
    GoldServingBuild,
    build_gold_substrate,
    gold_schema_sql,
)
from webapp.data_service import DataService
from webapp.thestatsapi_service import TheStatsApiBronzeService


def _write_json(root: Path, relative: str, payload: dict | list) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _sample_bronze(root: Path) -> Path:
    data_root = root / "data"
    base = data_root / "bronze/thestatsapi/world_cup/2026"
    _write_json(
        data_root,
        "bronze/thestatsapi/world_cup/2026/fixtures/page=1/response.json",
        {
            "data": [
                {
                    "id": "mt_1",
                    "utc_date": "2026-06-11T19:00:00Z",
                    "group_label": "A",
                    "stage_name": "Group Stage",
                    "status": "finished",
                    "matchday": 1,
                    "venue": {"name": "Estadio Azteca", "city": "Mexico City"},
                    "home_team": {"id": "tm_mex", "name": "Mexico"},
                    "away_team": {"id": "tm_rsa", "name": "South Africa"},
                    "score": {"home": 2, "away": 0},
                }
            ]
        },
    )
    _write_json(
        data_root,
        "bronze/thestatsapi/world_cup/2026/standings/response.json",
        {
            "data": [
                {
                    "group_label": "A",
                    "team": {"id": "tm_mex", "name": "Mexico"},
                    "matches_played": 1,
                    "wins": 1,
                    "draws": 0,
                    "losses": 0,
                    "goals_for": 2,
                    "goals_against": 0,
                    "goal_difference": 2,
                    "points": 3,
                    "position": 1,
                },
                {
                    "group_label": "A",
                    "team": {"id": "tm_rsa", "name": "South Africa"},
                    "matches_played": 1,
                    "wins": 0,
                    "draws": 0,
                    "losses": 1,
                    "goals_for": 0,
                    "goals_against": 2,
                    "goal_difference": -2,
                    "points": 0,
                    "position": 2,
                },
            ]
        },
    )
    match_base = base / "matches/match_id=mt_1"
    _write_json(
        data_root,
        "bronze/thestatsapi/world_cup/2026/matches/match_id=mt_1/lineups/response.json",
        {
            "data": {
                "home": {
                    "id": "tm_mex",
                    "name": "Mexico",
                    "formation": "4-3-3",
                    "starting_xi": [{"player_id": "p_1", "player_name": "Raul"}],
                    "substitutes": [],
                },
                "away": {
                    "id": "tm_rsa",
                    "name": "South Africa",
                    "formation": "4-2-3-1",
                    "starting_xi": [{"player_id": "p_2", "player_name": "Mokoena"}],
                    "substitutes": [],
                },
            }
        },
    )
    _write_json(
        data_root,
        "bronze/thestatsapi/world_cup/2026/matches/match_id=mt_1/match_stats/response.json",
        {
            "data": {
                "overview": {
                    "expected_goals": {"all": {"home": 1.7, "away": 0.4}},
                    "total_shots": {"all": {"home": 12, "away": 5}},
                    "shots_on_target": {"all": {"home": 5, "away": 1}},
                },
                "passes": {
                    "accurate_passes": {"all": {"home": 410, "away": 250}},
                    "total_passes": {"all": {"home": 480, "away": 320}},
                },
                "defending": {
                    "ball_recoveries": {"all": {"home": 38, "away": 31}},
                    "tackles": {"all": {"home": 12, "away": 17}},
                },
            }
        },
    )
    _write_json(
        data_root,
        "bronze/thestatsapi/world_cup/2026/matches/match_id=mt_1/player_stats/response.json",
        {
            "data": [
                {
                    "player_id": "p_1",
                    "player_name": "Raul",
                    "team_id": "tm_mex",
                    "position": "F",
                    "started": True,
                    "played": True,
                    "minutes_played": 90,
                    "rating": 8.1,
                    "shooting": {
                        "goals": 1,
                        "total_shots": 4,
                        "shots_on_target": 2,
                        "expected_goals": 0.9,
                        "expected_assists": 0.1,
                    },
                    "passing": {
                        "assists": 0,
                        "key_passes": 2,
                        "total_passes": 21,
                        "accurate_passes": 18,
                    },
                    "defending": {"tackles": 1, "interceptions": 0, "clearances": 0},
                    "duels": {"duel_won": 4, "aerial_won": 1},
                    "general": {"touches": 40},
                },
                {
                    "player_id": "p_2",
                    "player_name": "Mokoena",
                    "team_id": "tm_rsa",
                    "position": "M",
                    "started": True,
                    "played": True,
                    "minutes_played": 90,
                    "rating": 6.5,
                    "shooting": {
                        "goals": 0,
                        "total_shots": 1,
                        "shots_on_target": 0,
                        "expected_goals": 0.1,
                    },
                    "passing": {
                        "assists": 0,
                        "key_passes": 1,
                        "total_passes": 35,
                        "accurate_passes": 28,
                    },
                    "defending": {"tackles": 3, "interceptions": 2, "clearances": 1},
                    "duels": {"duel_won": 5, "aerial_won": 0},
                    "general": {"touches": 52},
                },
            ]
        },
    )
    _write_json(
        data_root,
        "bronze/thestatsapi/world_cup/2026/matches/match_id=mt_1/events/response.json",
        {"data": {"events": [{"sequence": 1, "minute": 15, "type": "goal", "team": {"name": "Mexico"}, "player": {"name": "Raul"}}]}},
    )
    _write_json(
        data_root,
        "bronze/thestatsapi/world_cup/2026/matches/match_id=mt_1/shotmap/response.json",
        {
            "data": [
                {
                    "id": "shot_1",
                    "team_id": "tm_mex",
                    "team_name": "Mexico",
                    "player_id": "p_1",
                    "player_name": "Raul",
                    "minute": 15,
                    "x": 88,
                    "y": 50,
                    "expected_goals": 0.4,
                    "result": "Goal",
                    "body_part": "Right Foot",
                    "situation": "Open Play",
                    "is_goal": True,
                    "is_on_target": True,
                    "is_penalty": False,
                },
            ]
        },
    )
    _write_json(
        data_root,
        "bronze/thestatsapi/world_cup/2026/matches/match_id=mt_1/match_detail/response.json",
        {"data": {"venue": {"name": "Estadio Azteca", "city": "Mexico City"}}},
    )
    _write_json(
        data_root,
        "bronze/thestatsapi/world_cup/2026/matches/match_id=mt_1/match_referee/response.json",
        {"data": {"referee": {"name": "Test Referee"}}},
    )
    assert match_base.exists()
    return data_root


def test_build_gold_substrate_collects_phase_one_tables(tmp_path: Path) -> None:
    data_root = _sample_bronze(tmp_path)

    build = build_gold_substrate(2026, data_root=data_root)

    assert isinstance(build, GoldServingBuild)
    assert build.counts == {
        "matches": 1,
        "match_players": 2,
        "match_shots": 1,
        "match_events": 0,
        "players_agg": 4,
        "teams_agg": 2,
        "standings": 2,
        "edition_summary": 1,
        "api_payloads": 19,
    }
    assert build.matches[0]["match_id"] == "mt_1"
    assert build.matches[0]["venue_name"] == "Estadio Azteca"
    assert build.matches[0]["detail"]["stats_comparison"]
    assert build.match_players[0]["scope"] == "match"
    assert build.match_players[0]["stats"]["player_name"]
    assert build.match_shots[0]["shot_id"] == "shot_1"
    assert {row["scope"] for row in build.players_agg} == {"all", "group_stage"}
    assert build.teams_agg[0]["stats"]["team_name"]
    assert build.edition_summary[0]["summary"]["matches"] == 1
    service = TheStatsApiBronzeService(data_root)
    payloads = {
        (row["endpoint"], row["entity_id"], row["scope"]): row["payload"]
        for row in build.api_payloads
    }
    assert payloads[("overview", "", "")] == service.overview(2026)
    assert payloads[("match_detail", "mt_1", "")] == service.match_detail(2026, "mt_1")
    assert payloads[("team_detail", "tm_mex", "")] == service.team_detail(2026, "tm_mex")
    assert payloads[("player_detail", "p_1", "all")] == service.player_detail(2026, "p_1")
    assert payloads[("player_detail", "p_1", "match:mt_1")] == service.player_detail(
        2026,
        "p_1",
        scope="match",
        match_id="mt_1",
    )


def test_gold_schema_covers_phase_one_tables() -> None:
    sql = gold_schema_sql()

    for table in GOLD_TABLES:
        assert f"CREATE TABLE IF NOT EXISTS gold.{table}" in sql
    assert "CREATE TABLE IF NOT EXISTS gold.api_payloads" in sql
    assert "PRIMARY KEY (edition_year, endpoint, entity_id, scope)" in sql


class FakeGoldPayloads:
    def __init__(self, payloads: dict[tuple[int, str, str, str], dict]) -> None:
        self.payloads = payloads
        self.calls: list[tuple[int, str, str, str]] = []

    def get_payload(
        self,
        year: int,
        endpoint: str,
        *,
        entity_id: str | None = None,
        scope: str | None = None,
    ) -> dict | None:
        key = (year, endpoint, entity_id or "", scope or "")
        self.calls.append(key)
        return self.payloads.get(key)


def test_data_service_serves_gold_payload_when_materialized(tmp_path: Path) -> None:
    data_root = _sample_bronze(tmp_path)
    expected = {"year": 2026, "available": True, "source": "gold-test"}
    repo = FakeGoldPayloads({(2026, "overview", "", ""): expected})
    service = DataService(
        data_root,
        admin_db_path=tmp_path / "admin.db",
        gold_payload_repository=repo,
    )

    assert service.overview(2026) == expected
    assert repo.calls == [(2026, "overview", "", "")]


def test_data_service_cutover_does_not_fall_back_to_bronze_when_gold_payload_is_missing(
    tmp_path: Path,
) -> None:
    data_root = _sample_bronze(tmp_path)
    repo = FakeGoldPayloads({})
    service = DataService(
        data_root,
        admin_db_path=tmp_path / "admin.db",
        gold_payload_repository=repo,
    )

    payload = service.match_detail(2026, "mt_1")

    assert payload["available"] is False
    assert payload["notice"] == "Partida não encontrada no recorte publicado."
    assert repo.calls == [(2026, "match_detail", "mt_1", "")]


def test_data_service_keeps_legacy_bronze_path_for_isolated_test_roots(
    tmp_path: Path,
) -> None:
    data_root = _sample_bronze(tmp_path)
    service = DataService(data_root, admin_db_path=tmp_path / "admin.db")

    assert service.match_detail(2026, "mt_1") == TheStatsApiBronzeService(
        data_root,
        curation_repository=service.curation,
    ).match_detail(2026, "mt_1")


def test_data_service_maps_match_scope_player_detail_to_gold_payload(
    tmp_path: Path,
) -> None:
    data_root = _sample_bronze(tmp_path)
    expected = {"year": 2026, "available": True, "player": {"player_id": "p_1"}}
    repo = FakeGoldPayloads({(2026, "player_detail", "p_1", "match:mt_1"): expected})
    service = DataService(
        data_root,
        admin_db_path=tmp_path / "admin.db",
        gold_payload_repository=repo,
    )

    assert service.player_detail(2026, "p_1", scope="match", match_id="mt_1") == expected


class FakeGoldPayloadsWithIdentity(FakeGoldPayloads):
    """FakeGoldPayloads plus the two methods `other_editions_for_player`
    needs — a separate double from FakeGoldPayloads itself so every other
    test in this file keeps exercising the "old fake without these methods"
    defensive path (other_editions_for_player must return [] there, not
    raise AttributeError)."""

    def __init__(self, payloads: dict, identities: dict[str, int], appearances: dict[int, list[dict]]) -> None:
        super().__init__(payloads)
        self.identities = identities
        self.appearances = appearances

    def identity_for(self, entity_type: str, raw_id: str) -> dict | None:
        internal_id = self.identities.get(raw_id)
        return {"internal_id": internal_id} if internal_id is not None else None

    def other_edition_appearances(self, internal_id: int) -> list[dict]:
        return self.appearances.get(internal_id, [])


def test_other_editions_excludes_the_currently_viewed_entry(tmp_path: Path) -> None:
    # Uses year=2026 like every other gold-payload test in this file:
    # FakeGoldPayloads(WithIdentity) has no has_payloads/substrate_rows, so
    # _gold_cutover_active's getattr(...)-is-None fallback ("assume 2026 has
    # payloads") is what routes this through _gold_payload instead of the
    # substrate-frame path (which would need a real substrate_rows to call).
    data_root = _sample_bronze(tmp_path)
    expected = {"year": 2026, "available": True, "player": {"player_id": "5503"}}
    repo = FakeGoldPayloadsWithIdentity(
        payloads={(2026, "player_detail", "5503", "all"): expected},
        identities={"5503": 3023},
        appearances={
            3023: [
                {"edition_year": 2026, "internal_id": 3023, "player_id": "5503", "team_name": "Argentina"},
                {"edition_year": 2018, "internal_id": 3023, "player_id": "5503", "team_name": "Argentina"},
                {"edition_year": 2022, "internal_id": 32, "player_id": "pl_1", "team_name": "Argentina"},
            ],
        },
    )
    service = DataService(data_root, admin_db_path=tmp_path / "admin.db", gold_payload_repository=repo)

    result = service.player_detail(2026, "5503")

    other_years = sorted(item["edition_year"] for item in result["other_editions"])
    assert other_years == [2018, 2022]
    assert all(not (item["edition_year"] == 2026 and item["player_id"] == "5503") for item in result["other_editions"])


def test_other_editions_is_empty_for_fakes_that_predate_the_feature(tmp_path: Path) -> None:
    # FakeGoldPayloads (the plain one, used throughout this file) has neither
    # identity_for nor other_edition_appearances — the enrichment must no-op,
    # not raise, so every pre-existing test in this file keeps working unchanged.
    data_root = _sample_bronze(tmp_path)
    expected = {"year": 2026, "available": True, "player": {"player_id": "p_1"}}
    repo = FakeGoldPayloads({(2026, "player_detail", "p_1", "all"): expected})
    service = DataService(data_root, admin_db_path=tmp_path / "admin.db", gold_payload_repository=repo)

    result = service.player_detail(2026, "p_1")

    assert result["other_editions"] == []


def test_apply_nickname_to_frame_swaps_display_name_and_keeps_full_name() -> None:
    # Centralized in _gold_substrate_frame (applied to players_agg/match_players
    # as soon as they're read) so every consumer — home page leaders, Perfil,
    # match rosters — shows the nickname consistently, not just the few call
    # sites that used to remember to ask for it after the fact.
    frame = pd.DataFrame([
        {"player_id": "1", "player_name": "Carlos Armando Gruezo Arboleda", "stats": {"player_nickname": "Carlos Gruezo"}},
        {"player_id": "2", "player_name": "Jonathan David", "stats": {}},
    ])
    result = DataService._apply_nickname_to_frame(frame)
    by_id = result.set_index("player_id")
    assert by_id.loc["1", "player_name"] == "Carlos Gruezo"
    assert by_id.loc["1", "full_name"] == "Carlos Armando Gruezo Arboleda"
    assert by_id.loc["2", "player_name"] == "Jonathan David"
    assert by_id.loc["2", "full_name"] is None


def test_apply_nickname_to_frame_is_a_no_op_without_a_stats_column() -> None:
    frame = pd.DataFrame([{"player_id": "1", "player_name": "Jonathan David"}])
    result = DataService._apply_nickname_to_frame(frame)
    assert "full_name" not in result.columns
    assert result.loc[0, "player_name"] == "Jonathan David"


class FakeGoldSubstrate:
    """Minimal `substrate_rows`-only double for editions with a Postgres
    substrate but no `api_payloads` (every StatsBomb edition) — no
    `has_payloads`, so `_gold_cutover_active` naturally stays False for any
    year != 2026 (see its docstring), routing `match_detail` through
    `_generic_match_detail` instead of the gold-payload fast path."""

    def __init__(self, tables: dict[str, list[dict]]) -> None:
        self.tables = tables

    def substrate_rows(self, year: int, table: str) -> list[dict]:
        return self.tables.get(table, [])


def test_generic_match_detail_wires_stats_comparison_and_match_story(tmp_path: Path) -> None:
    # StatsBomb editions never build match_story/stats_comparison/comparison_bars
    # themselves — _generic_match_detail reuses TheStatsAPI's own (already
    # stateless) _match_story/_comparison_bars over a StatsBomb-sourced
    # stats_comparison list, so "História do jogo"/"Visão geral da partida"
    # aren't empty for these editions anymore.
    substrate = FakeGoldSubstrate({
        "matches": [
            {
                "match_id": "m1", "home_team_name": "Argentina", "away_team_name": "Australia",
                "home_score": 1, "away_score": 0, "home_xg": 1.8, "away_xg": 0.3,
                "home_shots": 10, "away_shots": 4, "stage": "Round of 16", "group_name": None,
            },
        ],
        "match_players": [
            {
                "match_id": "m1", "player_id": "p1", "team_id": "1", "team_name": "Argentina",
                "player_name": "Lionel Messi", "position": "Right Center Forward",
                "minutes_played": 90, "goals": 1, "assists": 0, "xg": 0.6, "shots": 3,
                "passes": 30, "accurate_passes": 25, "tackles": 1, "interceptions": 0,
                "recoveries": 3, "impact_score": 62.0,
                "stats": {"impact_category": "Decisivo", "impact_reasons": ["1 gol"]},
            },
            {
                "match_id": "m1", "player_id": "p2", "team_id": "2", "team_name": "Australia",
                "player_name": "Mathew Ryan", "position": "Goalkeeper",
                "minutes_played": 90, "goals": 0, "assists": 0, "xg": 0.0, "shots": 0,
                "passes": 20, "accurate_passes": 15, "tackles": 3, "interceptions": 2,
                "recoveries": 5, "impact_score": 18.0,
                "stats": {"impact_category": "Destaque defensivo", "impact_reasons": ["1 gol sofrido"]},
            },
        ],
        "match_shots": [
            {
                "match_id": "m1", "shot_id": "s1", "team_id": "1", "team_name": "Argentina",
                "player_id": "p1", "player_name": "Lionel Messi", "minute": 34, "xg": 0.6,
                "is_goal": True, "is_on_target": True, "is_penalty": False,
            },
            {
                "match_id": "m1", "shot_id": "s2", "team_id": "2", "team_name": "Australia",
                "player_id": "p3", "player_name": "Craig Goodwin", "minute": 60, "xg": 0.1,
                "is_goal": False, "is_on_target": False, "is_penalty": False,
            },
        ],
    })
    service = DataService(tmp_path, admin_db_path=tmp_path / "admin.db", gold_payload_repository=substrate)

    payload = service.match_detail(2022, "m1")

    assert payload["available"] is True
    assert payload["stats_comparison"], "stats_comparison must not be empty"
    assert payload["comparison_bars"], "comparison_bars must not be empty"
    assert payload["match_story"], "match_story must not be empty"
    by_metric = {row["metric"]: row for row in payload["stats_comparison"]}
    assert by_metric["expected_goals"]["Argentina"] == 1.8
    assert by_metric["passes"]["Argentina"] == 30
    assert by_metric["tackles"]["Australia"] == 3

    players_by_id = {player["player_id"]: player for player in payload["players"]}
    assert players_by_id["p1"]["impact_score"] == 62.0
    assert any("Messi" in line for line in payload["match_story"])


def test_generic_match_detail_keeps_the_penalty_shootout_out_of_match_play(tmp_path: Path) -> None:
    # Regression (UI audit 2026-11-30): StatsBomb tags shootout kicks as period 5.
    # They used to land in shot_map/xg_flow/goals — a 3x3 final showed "12 gols".
    def shot(shot_id: str, team: str, name: str, minute: int, *, goal: bool, period: int, penalty: bool) -> dict:
        return {
            "match_id": "m1", "shot_id": shot_id, "team_name": team, "player_name": name,
            "minute": minute, "xg": 0.78 if penalty else 0.4, "is_goal": goal, "is_on_target": True,
            "is_penalty": penalty, "payload": {"period": period, "shot_end_y": 40.0, "shot_end_z": 1.0},
        }

    substrate = FakeGoldSubstrate({
        "matches": [
            {
                "match_id": "m1", "home_team_name": "Argentina", "away_team_name": "France",
                "home_score": 3, "away_score": 3, "penalty_home_score": 4, "penalty_away_score": 2,
                "winner_name": "Argentina", "decided_by": "penalties", "stage": "Final", "group_name": None,
                "home_xg": 3.2, "away_xg": 2.9, "home_shots": 20, "away_shots": 14,
            },
        ],
        "match_players": [],
        "match_shots": [
            shot("g1", "Argentina", "Lionel Messi", 23, goal=True, period=1, penalty=True),
            shot("g2", "France", "Kylian Mbappé", 80, goal=True, period=2, penalty=True),
            shot("k1", "Argentina", "Lionel Messi", 121, goal=True, period=5, penalty=True),
            shot("k2", "France", "Kylian Mbappé", 121, goal=True, period=5, penalty=True),
        ],
    })
    service = DataService(tmp_path, admin_db_path=tmp_path / "admin.db", gold_payload_repository=substrate)

    payload = service.match_detail(2022, "m1")

    assert [s["shot_id"] for s in payload["shot_map"]] == ["g1", "g2"]
    assert [s["shot_id"] for s in payload["shootout_shots"]] == ["k1", "k2"]
    # clock minutes 23 and 80 are shown the way a match sheet writes them (24', 81'); no 121' shootout "goals"
    assert [g["minute"] for g in payload["match"]["goals"]] == [24, 81]
    assert all(item["match_id"] == "m1" for item in payload["xg_flow"])
    assert len(payload["xg_flow"]) == 2  # the shootout kicks don't feed xG flow
    match = payload["match"]
    assert match["went_to_extra_time"] is True
    assert (match["penalty_home_score"], match["penalty_away_score"]) == (4, 2)
    assert match["winner_name"] == "Argentina" and match["decided_by"] == "penalties"

    summary = service.shots(2022)["summary"]
    assert summary["shots"] == 2 and summary["goals"] == 2  # edition totals exclude the shootout


def test_competition_derives_best_thirds_from_who_reached_the_knockout(tmp_path: Path) -> None:
    # Regression (copy audit 2026-11-30): 2019 let 4 of 6 thirds into the round of 16, but
    # `best_thirds` was always [] and the UI hardcoded "8 melhores" — so Nigeria/China/Brazil/
    # Cameroon showed "Eliminado" although they played the round of 16.
    def standing(group: str, position: int, team: str, points: int, gd: int) -> dict:
        return {
            "team_id": f"{group}{position}", "team_name": team, "group_name": group, "position": position,
            "played": 3, "points": points, "goal_difference": gd, "goals_for": 3,
        }

    def knockout(match_id: str, home: str, away: str) -> dict:
        return {
            "match_id": match_id, "home_team_name": home, "away_team_name": away, "home_score": 1,
            "away_score": 0, "stage": "Round of 16", "group_name": None, "match_date": "2019-06-22",
        }

    substrate = FakeGoldSubstrate({
        "standings": [
            standing("A", 1, "A1", 9, 5), standing("A", 2, "A2", 6, 2), standing("A", 3, "A3", 4, 0), standing("A", 4, "A4", 0, -7),
            standing("B", 1, "B1", 7, 4), standing("B", 2, "B2", 5, 1), standing("B", 3, "B3", 4, -1), standing("B", 4, "B4", 1, -4),
            standing("C", 1, "C1", 9, 6), standing("C", 2, "C2", 4, 0), standing("C", 3, "C3", 3, -2), standing("C", 4, "C4", 1, -4),
        ],
        # A3 and B3 reach the knockout; C3 does not -> 2 of 3 thirds advanced
        "matches": [knockout("k1", "A1", "B3"), knockout("k2", "B1", "A3"), knockout("k3", "C1", "C2")],
    })
    service = DataService(tmp_path, admin_db_path=tmp_path / "admin.db", gold_payload_repository=substrate)

    payload = service.competition(2019)

    assert payload["best_third_slots"] == 2
    thirds = payload["best_thirds"]
    assert [row["team_name"] for row in thirds] == ["A3", "B3", "C3"]  # qualifiers first, by points/GD
    assert [row["status"] for row in thirds] == ["Classificado", "Classificado", "Eliminado"]
    assert [row["rank"] for row in thirds] == [1, 2, 3]


def test_competition_has_no_best_thirds_when_only_group_winners_and_runners_up_advance(tmp_path: Path) -> None:
    substrate = FakeGoldSubstrate({
        "standings": [
            {"team_id": "1", "team_name": "A1", "group_name": "A", "position": 1, "points": 9},
            {"team_id": "3", "team_name": "A3", "group_name": "A", "position": 3, "points": 3},
        ],
        "matches": [
            {
                "match_id": "k1", "home_team_name": "A1", "away_team_name": "Z2", "home_score": 1, "away_score": 0,
                "stage": "Round of 16", "group_name": None, "match_date": "2022-12-03",
            },
        ],
    })
    service = DataService(tmp_path, admin_db_path=tmp_path / "admin.db", gold_payload_repository=substrate)

    payload = service.competition(2022)

    assert payload["best_thirds"] == [] and payload["best_third_slots"] == 0


def test_pg_value_writes_missing_pandas_values_as_null_not_the_string_nan() -> None:
    # Regression (UI audit 2026-11-30): `float('nan')` reached TEXT columns as 'NaN' —
    # "Posição: NaN" for 110-149 players per edition and "Árbitro | NaN" on 16/52 matches in 2019.
    import pandas as pd

    from gold_schema import _pg_value

    assert _pg_value(float("nan"), None) is None
    assert _pg_value(pd.NA, None) is None
    assert _pg_value(pd.NaT, None) is None
    assert _pg_value(0.0, None) == 0.0 and _pg_value("Centroavante", None) == "Centroavante"
    assert _pg_value(None, None) is None


def test_shots_and_events_use_the_same_display_name_as_the_roster(tmp_path: Path) -> None:
    # Regression (copy audit 2026-11-30): the hero/shot map showed "Lionel Andrés Messi Cuccittini" while the
    # roster showed "Lionel Messi" — and the per-player action map (matching events to the roster by name)
    # found nothing for any player with a nickname.
    substrate = FakeGoldSubstrate({
        "matches": [
            {"match_id": "m1", "home_team_name": "Argentina", "away_team_name": "Australia", "home_score": 1,
             "away_score": 0, "stage": "Round of 16", "group_name": None, "decided_by": "regulation"},
        ],
        "match_players": [
            {"match_id": "m1", "player_id": "p1", "team_name": "Argentina", "player_name": "Lionel Andrés Messi Cuccittini",
             "position": "Right Wing", "minutes_played": 90, "goals": 1, "stats": {"player_nickname": "Lionel Messi"}},
            {"match_id": "m1", "player_id": "p2", "team_name": "Australia", "player_name": "Mathew Ryan",
             "position": "Goalkeeper", "minutes_played": 90, "goals": 0, "stats": {}},
        ],
        "match_shots": [
            {"match_id": "m1", "shot_id": "s1", "team_name": "Argentina", "player_id": "p1",
             "player_name": "Lionel Andrés Messi Cuccittini", "minute": 35, "xg": 0.6, "is_goal": True,
             "is_on_target": True, "is_penalty": False, "payload": {"period": 1}},
        ],
        "match_events": [
            {"match_id": "m1", "event_id": "e1", "team_name": "Argentina", "player_id": "p1",
             "player_name": "Lionel Andrés Messi Cuccittini", "event_type": "Pass", "minute": 10, "x": 60, "y": 40,
             "payload": {}},
        ],
    })
    service = DataService(tmp_path, admin_db_path=tmp_path / "admin.db", gold_payload_repository=substrate)

    payload = service.match_detail(2022, "m1")

    roster_names = {player["player_name"] for player in payload["players"]}
    assert "Lionel Messi" in roster_names
    assert payload["shot_map"][0]["player_name"] == "Lionel Messi"
    assert payload["match"]["goals"][0]["player_name"] == "Lionel Messi"
    assert {event["player_name"] for event in payload["action_events"]} == {"Lionel Messi"}


def test_team_rows_from_the_substrate_carry_per_game_rates(tmp_path: Path) -> None:
    # Regression (state audit 2026-11-30): "Produção ofensiva e defensiva" was an empty chart and the team
    # highlights read "— xG criado por jogo" because StatsBomb editions only had totals, not per-game rates.
    substrate = FakeGoldSubstrate({
        "teams_agg": [
            {"team_id": "1", "team_name": "Argentina", "played": 7, "goals_for": 15, "goals_against": 8,
             "xg": 12.6, "xga": 7.0, "shots": 91, "points": 13},
            {"team_id": "2", "team_name": "Bench FC", "played": 0, "goals_for": 0, "goals_against": 0,
             "xg": 0.0, "xga": 0.0, "shots": 0, "points": 0},
        ],
    })
    service = DataService(tmp_path, admin_db_path=tmp_path / "admin.db", gold_payload_repository=substrate)

    frame = service.teams_frame(2022).set_index("team_name")

    assert frame.loc["Argentina", "goals_per_game"] == 2.14
    assert frame.loc["Argentina", "goals_against_per_game"] == 1.14
    assert frame.loc["Argentina", "xg_per_game"] == 1.8
    assert frame.loc["Argentina", "xga_per_game"] == 1.0
    assert frame.loc["Argentina", "shots_per_game"] == 13.0
    assert pd.isna(frame.loc["Bench FC", "xg_per_game"])  # no games -> no rate, never a division by zero


def test_players_payload_ships_filters_for_substrate_editions(tmp_path: Path) -> None:
    # Regression (state audit 2026-11-30): the players page filters (position group / detailed position /
    # team) each had a single dead option because the generic payload sent `filters: {}`.
    substrate = FakeGoldSubstrate({
        "players_agg": [
            {"player_id": "1", "player_name": "Keeper One", "team_name": "Japan", "resolved_position": "Goleiro",
             "games": 3, "minutes_played": 270, "goals": 0, "stats": {}},
            {"player_id": "2", "player_name": "Striker Two", "team_name": "Croatia", "resolved_position": "Centroavante",
             "games": 3, "minutes_played": 250, "goals": 3, "stats": {}},
            {"player_id": "3", "player_name": "Second Striker", "team_name": "Croatia", "resolved_position": "Segundo atacante",
             "games": 3, "minutes_played": 200, "goals": 1, "stats": {}},
        ],
    })
    service = DataService(tmp_path, admin_db_path=tmp_path / "admin.db", gold_payload_repository=substrate)

    payload = service.players(2022)

    assert payload["filters"]["position_groups"] == ["Atacante", "Goleiro"]
    assert payload["filters"]["inferred_positions"] == ["Centroavante", "Goleiro", "Segundo atacante"]
    assert payload["filters"]["teams"] == ["Croatia", "Japan"]
    assert {item["api_position_group"] for item in payload["items"]} == {"Goleiro", "Atacante"}


def test_2026_players_payload_blocks_repeat_only_what_a_ranking_needs() -> None:
    # Regression (performance audit 2026-11-30): `leaders` (7 rankings) and `scatter` repeated every player's
    # full ~100-field row, making /2026/players 73 MB while the SPA reads only `items`.
    from webapp.thestatsapi_service import TheStatsApiBronzeService

    full_row = {
        "player_id": "pl_1", "player_name": "Lionel Messi", "team_name": "Argentina", "goals": 5, "xg": 4.2,
        "minutes_played": 540, "resolved_position": "Atacante",
        "radar": [{"axis": f"a{index}", "value": index} for index in range(40)],
        "player_events": [{"minute": index} for index in range(200)],
        "created_at": "2026-07-01", "slot_label": "RW",
    }

    slim = TheStatsApiBronzeService._slim_player_row(full_row)

    assert slim == {
        "player_id": "pl_1", "player_name": "Lionel Messi", "team_name": "Argentina", "goals": 5, "xg": 4.2,
        "minutes_played": 540, "resolved_position": "Atacante",
    }
    assert "radar" not in slim and "player_events" not in slim


def test_substrate_editions_ship_shot_breakdowns_for_the_donuts(tmp_path: Path) -> None:
    # Phase 4 (2026-12-01): "Perfil das finalizações" (Jogadores) and "Perfil coletivo" (Seleções) draw donuts
    # from `shot_breakdowns`; only the 2026 payload had it, so StatsBomb editions showed neither.
    def shot(shot_id: str, part: str, kind: str, goal: bool, period: int = 1) -> dict:
        return {
            "match_id": "m1", "shot_id": shot_id, "team_name": "Argentina", "player_name": "P", "minute": 10,
            "xg": 0.2, "is_goal": goal, "is_on_target": goal, "is_penalty": kind == "Penalty",
            "body_part": part, "shot_type": kind, "payload": {"period": period},
        }

    substrate = FakeGoldSubstrate({
        "players_agg": [{"player_id": "1", "player_name": "P", "team_name": "Argentina", "games": 1, "minutes_played": 90, "stats": {}}],
        "teams_agg": [{"team_id": "1", "team_name": "Argentina", "played": 1, "goals_for": 2, "xg": 1.0, "shots": 4}],
        "match_shots": [
            shot("a", "Right Foot", "Open Play", True), shot("b", "Right Foot", "Open Play", False),
            shot("c", "Head", "Corner", True), shot("d", "Left Foot", "Penalty", True),
            shot("shootout", "Right Foot", "Penalty", True, period=5),  # not part of the match
        ],
    })
    service = DataService(tmp_path, admin_db_path=tmp_path / "admin.db", gold_payload_repository=substrate)

    breakdowns = service.players(2022)["shot_breakdowns"]
    by_part = {row["label"]: row for row in breakdowns["body_part"]}

    assert by_part["Right Foot"] == {"label": "Right Foot", "shots": 2, "goals": 1}  # the shootout kick is excluded
    assert by_part["Head"]["goals"] == 1 and by_part["Left Foot"]["shots"] == 1
    assert {row["label"] for row in breakdowns["shot_type"]} == {"Open Play", "Corner", "Penalty"}
    assert service.teams(2022)["shot_breakdowns"] == breakdowns


def test_statsbomb_minutes_are_written_like_a_match_sheet() -> None:
    # Regression (UI audit 2026-11-30): StatsBomb's `minute` is the elapsed clock minute, so Messi's 23rd-minute
    # penalty in the 2022 final showed as 22' and first-half stoppage time as "47'" instead of "45+2'".
    from webapp.data_service import statsbomb_minute_parts as parts

    assert parts(22, 1) == (23, None, "23'")
    assert parts(44, 1) == (45, None, "45'")
    assert parts(45, 1) == (45, 1, "45+1'")
    assert parts(47, 1) == (45, 3, "45+3'")
    assert parts(45, 2) == (46, None, "46'")          # the second half restarts the clock at 45:00
    assert parts(89, 2) == (90, None, "90'")
    assert parts(90, 2) == (90, 1, "90+1'")
    assert parts(90, 3) == (91, None, "91'")          # extra time, first half
    assert parts(107, 4) == (108, None, "108'")       # Messi's extra-time goal in the 2022 final
    assert parts(117, 4) == (118, None, "118'")       # Mbappé's penalty in the same match
    assert parts(120, 4) == (120, 1, "120+1'")
    assert parts(121, 5) == (None, None, None)        # the shootout has no minute
    assert parts(None, 1) == (None, None, None)
    assert parts(float("nan"), 1) == (None, None, None)


def test_match_detail_labels_goals_shots_and_actions_with_the_match_sheet_minute(tmp_path: Path) -> None:
    def shot(shot_id: str, minute: int, period: int, goal: bool) -> dict:
        return {
            "match_id": "m1", "shot_id": shot_id, "team_name": "Argentina", "player_name": "Lionel Messi",
            "minute": minute, "xg": 0.78, "is_goal": goal, "is_on_target": True, "is_penalty": False,
            "payload": {"period": period},
        }

    substrate = FakeGoldSubstrate({
        "matches": [
            {"match_id": "m1", "home_team_name": "Argentina", "away_team_name": "France", "home_score": 1,
             "away_score": 0, "stage": "Final", "group_name": None, "decided_by": "regulation"},
        ],
        "match_players": [],
        "match_shots": [shot("g1", 22, 1, True), shot("g2", 47, 1, True), shot("g3", 107, 4, True)],
        "match_events": [
            {"match_id": "m1", "event_id": "e1", "team_name": "Argentina", "player_id": "p1", "player_name": "Lionel Messi",
             "event_type": "Pass", "minute": 45, "period": 2, "x": 60, "y": 40, "payload": {}},
        ],
    })
    service = DataService(tmp_path, admin_db_path=tmp_path / "admin.db", gold_payload_repository=substrate)

    payload = service.match_detail(2022, "m1")

    goals = payload["match"]["goals"]
    assert [(g["minute"], g["extra_time"]) for g in goals] == [(23, None), (45, 3), (108, None)]
    assert [shot["minute_label"] for shot in payload["shot_map"]] == ["23'", "45+3'", "108'"]
    assert [row["minute_label"] for row in payload["xg_flow"]] == ["23'", "45+3'", "108'"]
    assert payload["action_events"][0]["minute_label"] == "46'"


def test_match_story_quotes_goal_minutes_the_way_a_match_sheet_does(tmp_path: Path) -> None:
    substrate = FakeGoldSubstrate({
        "matches": [
            {"match_id": "m1", "home_team_name": "Argentina", "away_team_name": "France", "home_score": 1, "away_score": 0,
             "stage": "Final", "group_name": None, "decided_by": "regulation", "home_xg": 1.2, "away_xg": 0.3,
             "home_shots": 5, "away_shots": 2},
        ],
        "match_players": [],
        "match_shots": [
            {"match_id": "m1", "shot_id": "g1", "team_name": "Argentina", "player_name": "Lionel Messi", "minute": 22,
             "xg": 0.78, "is_goal": True, "is_on_target": True, "is_penalty": True, "payload": {"period": 1}},
        ],
    })
    service = DataService(tmp_path, admin_db_path=tmp_path / "admin.db", gold_payload_repository=substrate)

    story = " ".join(service.match_detail(2022, "m1")["match_story"])

    assert "aos 23'" in story and "aos 22'" not in story
