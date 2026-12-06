from __future__ import annotations

import csv
from pathlib import Path

import pandas as pd
import pytest

from statsbomb.config import (
    MEN_WORLD_CUP,
    SEASONS_BY_YEAR,
    WOMEN_WORLD_CUP,
    WORLD_CUP_SEASONS,
)
from statsbomb import serving, silver


def test_config_seasons_expose_gender() -> None:
    assert SEASONS_BY_YEAR[2019].gender == "women"
    assert SEASONS_BY_YEAR[2023].gender == "women"
    assert SEASONS_BY_YEAR[2022].gender == "men"
    assert SEASONS_BY_YEAR[2018].gender == "men"


def test_clean_team_name_strips_womens_suffix_and_normalizes_aliases() -> None:
    assert silver._clean_team_name("France Women's") == "France"
    assert silver._clean_team_name("Zambia W") == "Zambia"
    assert silver._clean_team_name("Korea Republic") == "South Korea"
    assert silver._clean_team_name("China PR") == "China"
    assert silver._clean_team_name("Republic of Ireland") == "Ireland"
    assert silver._clean_team_name("Brazil") == "Brazil"
    assert silver._clean_team_name(None) is None
    assert pd.isna(silver._clean_team_name(float("nan")))


def test_config_covers_2019_2022_2023_with_correct_competition() -> None:
    # Regression for the scope bug this feature is actually about: 2019/2023
    # are the Women's World Cup (competition_id=72), not the Men's (43) —
    # confusing the two would pull the wrong StatsBomb season entirely.
    assert SEASONS_BY_YEAR[2022].competition_id == MEN_WORLD_CUP
    assert SEASONS_BY_YEAR[2022].season_id == 106
    assert SEASONS_BY_YEAR[2022].competition_label == "Copa do Mundo"
    assert SEASONS_BY_YEAR[2019].competition_id == WOMEN_WORLD_CUP
    assert SEASONS_BY_YEAR[2019].season_id == 30
    assert SEASONS_BY_YEAR[2019].competition_label == "Copa do Mundo Feminina"
    assert SEASONS_BY_YEAR[2023].competition_id == WOMEN_WORLD_CUP
    assert SEASONS_BY_YEAR[2023].season_id == 107
    assert SEASONS_BY_YEAR[2023].competition_label == "Copa do Mundo Feminina"
    # The 7 pre-existing men's editions (1958-2018) keep working unchanged.
    old_editions = {2018, 1990, 1986, 1974, 1970, 1962, 1958}
    assert old_editions <= set(SEASONS_BY_YEAR)
    for year in old_editions:
        assert SEASONS_BY_YEAR[year].competition_id == MEN_WORLD_CUP
    assert len(WORLD_CUP_SEASONS) == len(SEASONS_BY_YEAR)


def test_silver_get_list_value_handles_stringified_location_without_ast_error() -> None:
    # Real bug in the old build_silver_world_cup.py: it called ast.literal_eval
    # without importing `ast` — a NameError the moment a `location`-style column
    # arrived as a string instead of an already-deserialized list. Confirms the
    # rewritten silver.py both imports `ast` and parses stringified locations.
    assert silver._get_list_value("[108.3, 40.1]", 0) == 108.3
    assert silver._get_list_value("[108.3, 40.1]", 1) == 40.1
    assert silver._get_list_value([108.3, 40.1], 0) == 108.3
    assert silver._get_list_value(None, 0) is None
    assert silver._get_list_value(float("nan"), 0) is None
    assert silver._get_list_value("not a list", 0) is None


def test_silver_build_shots_from_stringified_bronze_location(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(silver, "BRONZE_BASE_PATH", tmp_path / "bronze")
    monkeypatch.setattr(silver, "SILVER_BASE_PATH", tmp_path / "silver")

    events = pd.DataFrame(
        [
            {
                "id": "ev1", "match_id": "1", "type": "Shot", "team_id": 10, "team": "Brazil",
                "player_id": 100, "player": "Neymar", "location": "[108.3, 40.1]",
                "shot_statsbomb_xg": 0.3, "shot_outcome": "Goal", "shot_body_part": "Right Foot",
                "shot_type": "Open Play", "minute": 12, "second": 5,
            }
        ]
    )
    matches = pd.DataFrame(
        [{"match_id": "1", "match_date": "2019-06-07", "home_team": "Brazil", "away_team": "Jamaica", "competition_stage": "Group Stage"}]
    )
    (tmp_path / "bronze/2019").mkdir(parents=True)
    events.to_parquet(tmp_path / "bronze/2019/events.parquet", index=False)
    matches.to_parquet(tmp_path / "bronze/2019/matches.parquet", index=False)

    shots = silver.build_silver_shots(2019)

    assert len(shots) == 1
    row = shots.iloc[0]
    assert row["x"] == 108.3
    assert row["y"] == 40.1
    assert bool(row["is_goal"]) is True


def test_silver_events_keeps_fields_needed_for_per90_aggregates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Regression: build_silver_events used to drop these bronze columns entirely
    # (only goals/assists/shots/xg survived to gold) — they feed the pass/duel/
    # dribble/defensive/pressure/goalkeeping aggregates in serving.py's
    # build_match_player_rows (see wc-player-identity-links / the StatsBomb
    # analytics-parity plan).
    monkeypatch.setattr(silver, "BRONZE_BASE_PATH", tmp_path / "bronze")
    monkeypatch.setattr(silver, "SILVER_BASE_PATH", tmp_path / "silver")

    events = pd.DataFrame(
        [
            {
                "id": "ev1", "match_id": "1", "type": "Pass", "team_id": 10, "team": "Brazil",
                "player_id": 100, "player": "Neymar", "location": "[60.0, 40.0]",
                "minute": 12, "second": 5,
                "under_pressure": True, "counterpress": False,
                "duel_type": "Tackle", "duel_outcome": "Won",
                "dribble_outcome": "Complete",
                "pass_length": 22.4, "pass_outcome": None, "pass_cross": True,
                "ball_recovery_offensive": True, "ball_recovery_recovery_failure": False,
                "interception_outcome": "Won",
                "goalkeeper_type": "Shot Saved", "goalkeeper_outcome": "Success",
                "tactics": {"formation": "4-3-3"},
            }
        ]
    )
    (tmp_path / "bronze/2022").mkdir(parents=True)
    events.to_parquet(tmp_path / "bronze/2022/events.parquet", index=False)

    result = silver.build_silver_events(2022)

    row = result.iloc[0]
    assert bool(row["under_pressure"]) is True
    assert row["duel_type"] == "Tackle"
    assert row["duel_outcome"] == "Won"
    assert row["dribble_outcome"] == "Complete"
    assert row["pass_length"] == 22.4
    assert bool(row["pass_cross"]) is True
    assert bool(row["ball_recovery_offensive"]) is True
    assert bool(row["ball_recovery_recovery_failure"]) is False
    assert row["interception_outcome"] == "Won"
    assert row["goalkeeper_type"] == "Shot Saved"
    assert row["goalkeeper_outcome"] == "Success"
    assert row["tactics"] == {"formation": "4-3-3"}


def test_silver_events_keeps_pass_and_carry_destinations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Regression: build_silver_events used to drop pass/carry end-locations
    # and the pass recipient's name entirely — bronze already has them
    # (statsbombpy's flatten produces plain [x, y] list columns, confirmed
    # against real 2022 data), but build_silver_events rebuilds the frame
    # column-by-column, so anything not explicitly pulled here is silently
    # lost. These feed progressive-pass/carry detection, a real pass map,
    # and per-player action maps with a real end point (StatsBomb parity
    # redesign, phase B).
    monkeypatch.setattr(silver, "BRONZE_BASE_PATH", tmp_path / "bronze")
    monkeypatch.setattr(silver, "SILVER_BASE_PATH", tmp_path / "silver")

    events = pd.DataFrame(
        [
            {
                "id": "ev1", "match_id": "1", "type": "Pass", "team_id": 10, "team": "Brazil",
                "player_id": 100, "player": "Neymar", "location": "[60.0, 40.0]",
                "minute": 12, "second": 5,
                "pass_end_location": "[80.0, 35.0]", "pass_recipient": "Vinícius Júnior",
                "pass_shot_assist": True, "pass_assisted_shot_id": "shot-1",
            },
            {
                "id": "ev2", "match_id": "1", "type": "Carry", "team_id": 10, "team": "Brazil",
                "player_id": 100, "player": "Neymar", "location": "[60.0, 40.0]",
                "minute": 13, "second": 0,
                "carry_end_location": "[70.0, 42.0]",
            },
        ]
    )
    (tmp_path / "bronze/2022").mkdir(parents=True)
    events.to_parquet(tmp_path / "bronze/2022/events.parquet", index=False)

    result = silver.build_silver_events(2022)

    pass_row = result.iloc[0]
    assert pass_row["pass_end_x"] == 80.0
    assert pass_row["pass_end_y"] == 35.0
    assert pass_row["pass_recipient_name"] == "Vinícius Júnior"
    assert pass_row["pass_assisted_shot_id"] == "shot-1"

    carry_row = result.iloc[1]
    assert carry_row["carry_end_x"] == 70.0
    assert carry_row["carry_end_y"] == 42.0


def test_silver_shots_splits_shot_end_location_into_goal_mouth_coordinates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Regression: shot_end_location rode along unprocessed as a raw bronze
    # passthrough column — never split into named y/z fields a penalty/shot-
    # placement diagram can consume directly (StatsBomb parity redesign,
    # phase B). Real StatsBomb shape: [x, y] when the shot never reaches the
    # goal line (blocked/wayward), [x, y, z] once it does (on target/goal) —
    # only y (goal-mouth left-right) and z (height) matter for placement.
    monkeypatch.setattr(silver, "BRONZE_BASE_PATH", tmp_path / "bronze")
    monkeypatch.setattr(silver, "SILVER_BASE_PATH", tmp_path / "silver")

    events = pd.DataFrame(
        [
            {
                "id": "s1", "match_id": "1", "type": "Shot", "team_id": 10, "team": "Brazil",
                "player_id": 100, "player": "Neymar", "location": "[110.0, 38.0]",
                "minute": 30, "second": 0,
                "shot_statsbomb_xg": 0.4, "shot_outcome": "Goal",
                "shot_body_part": "Right Foot", "shot_type": "Open Play",
                "shot_end_location": "[120.0, 43.3, 1.4]",
            },
            {
                "id": "s2", "match_id": "1", "type": "Shot", "team_id": 10, "team": "Brazil",
                "player_id": 100, "player": "Neymar", "location": "[95.0, 38.0]",
                "minute": 60, "second": 0,
                "shot_statsbomb_xg": 0.05, "shot_outcome": "Blocked",
                "shot_body_part": "Left Foot", "shot_type": "Open Play",
                "shot_end_location": "[104.1, 39.4]",
            },
        ]
    )
    matches = pd.DataFrame([{"match_id": "1", "home_team": "Brazil", "away_team": "Croatia"}])
    (tmp_path / "bronze/2022").mkdir(parents=True)
    events.to_parquet(tmp_path / "bronze/2022/events.parquet", index=False)
    matches.to_parquet(tmp_path / "bronze/2022/matches.parquet", index=False)

    result = silver.build_silver_shots(2022)

    goal_row = result[result["shot_id"] == "s1"].iloc[0]
    assert goal_row["shot_end_y"] == 43.3
    assert goal_row["shot_end_z"] == 1.4

    blocked_row = result[result["shot_id"] == "s2"].iloc[0]
    assert blocked_row["shot_end_y"] == 39.4
    # A 2-element shot_end_location has no z — `_get_list_value` returns
    # None, but a mixed None/float64 column promotes None to NaN (same
    # gotcha `_clean`/`_player_key` already guard against elsewhere).
    assert pd.isna(blocked_row["shot_end_z"])


def _sample_silver(tmp_path: Path) -> None:
    # match_id is an int column throughout (matching real bronze/silver data,
    # not a string) — that's load-bearing for the regression below: mixing
    # it with float64 columns (player_id, xg) in the same DataFrame is what
    # makes `DataFrame.iterrows()` silently upcast it to `22943.0`.
    matches = pd.DataFrame(
        [
            {
                "match_id": 1, "edition_year": 2023, "match_date": "2023-07-20", "kick_off": "10:00:00.000",
                "competition_stage": "Group Stage", "home_team_id": 1, "home_team": "New Zealand Women's",
                "home_team_group": None, "away_team_id": 2, "away_team": "Norway Women's",
                "away_team_group": None, "home_score": 1, "away_score": 0, "stadium": "Eden Park",
                "stadium_country_name": "New Zealand", "referee": None,
            },
            {
                "match_id": 2, "edition_year": 2023, "match_date": "2023-08-11", "kick_off": "20:00:00.000",
                "competition_stage": "Quarter-finals", "home_team_id": 1, "home_team": "New Zealand Women's",
                "home_team_group": None, "away_team_id": 3, "away_team": "Spain Women's",
                "away_team_group": None, "home_score": 0, "away_score": 2, "stadium": "Eden Park",
                "stadium_country_name": "New Zealand", "referee": None,
            },
        ]
    )
    lineups = pd.DataFrame(
        [
            {
                "match_id": 1, "edition_year": 2023, "team_name": "New Zealand Women's", "player_id": 100,
                "player_name": "Player A", "player_nickname": float("nan"), "jersey_number": 9, "country": "New Zealand",
                "positions": [{"position": "Center Forward", "from": "00:00", "to": "90:00", "from_period": 1, "to_period": 2}],
            }
        ]
    )
    events = pd.DataFrame(
        [
            {"match_id": 1, "minute": 90, "pass_goal_assist": False, "player_id": float("nan")},
            {"match_id": 1, "minute": 25, "pass_goal_assist": True, "player_id": 100.0},
        ]
    )
    shots = pd.DataFrame(
        [
            # Real bronze data has `player_id` as float64 in shots/events (some
            # rows have no player, promoting the column) but int64 in lineups —
            # this second row (no player, own goal/blocked-by-nobody style)
            # forces pandas to infer float64 here too, exercising the real bug.
            {
                "match_id": 1, "shot_id": "s1", "edition_year": 2023, "team_id": 1, "team_name": "New Zealand Women's",
                "player_id": 100.0, "player_name": "Player A", "x": 100.0, "y": 40.0, "statsbomb_xg": 0.5,
                "shot_outcome": "Goal", "body_part": "Head", "shot_type": "Open Play", "is_goal": True,
                "is_on_target": True, "is_penalty": False, "has_360": False, "minute": 30,
            },
            {
                "match_id": 1, "shot_id": "s2", "edition_year": 2023, "team_id": 1, "team_name": "New Zealand Women's",
                "player_id": float("nan"), "player_name": None, "x": 50.0, "y": 40.0, "statsbomb_xg": 0.1,
                "shot_outcome": "Off T", "body_part": "Head", "shot_type": "Open Play", "is_goal": False,
                "is_on_target": False, "is_penalty": False, "has_360": False, "minute": 60,
            },
        ]
    )

    for name, frame in (("matches", matches), ("lineups", lineups), ("events", events), ("shots", shots)):
        path = tmp_path / name / "edition_year=2023.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(path, index=False)


def test_build_gold_substrate_shapes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(serving, "SILVER_BASE_PATH", tmp_path)
    _sample_silver(tmp_path)

    build = serving.build_gold_substrate(2023)

    assert len(build.matches) == 2
    assert len(build.match_players) == 1
    assert len(build.match_shots) == 2
    assert len(build.players_agg) == 1
    assert len(build.teams_agg) == 3
    assert build.api_payloads == []
    assert build.edition_summary[0]["summary"]["competition_label"] == "Copa do Mundo Feminina"
    assert build.edition_summary[0]["summary"]["gender"] == "women"

    match_row = next(row for row in build.matches if row["match_id"] == "1")
    assert match_row["winner_name"] == "New Zealand Women's"
    assert match_row["status"] == "finished"

    # Regression: shots/events read `player_id` back as float64 (some rows
    # have no player, promoting the whole column) while lineups read it as
    # int64 — an unnormalized `str(player_id)` join ("100.0" vs "100") would
    # silently zero out every player's goals/assists/shots/xg.
    player_row = build.match_players[0]
    assert player_row["goals"] == 1
    assert player_row["shots"] == 1
    assert player_row["xg"] == 0.5
    assert player_row["assists"] == 1

    # _sample_silver's events fixture has no "type" column at all, so
    # event_type is None for every row and none of them qualify as an
    # "interesting" event — see test_build_match_event_rows_* below for the
    # actual per-event-type coverage.
    assert build.match_events == []


def test_build_match_event_rows_classifies_pass_carry_and_defensive_events() -> None:
    events = pd.DataFrame(
        [
            # Progressive pass: gain of 25 pitch units, completed (no outcome).
            {
                "event_id": "e1", "match_id": "1", "event_type": "Pass", "team_id": 10,
                "team_name": "Brazil", "player_id": 100, "player_name": "Neymar",
                "minute": 12, "x": 40.0, "y": 30.0, "pass_end_x": 65.0, "pass_end_y": 35.0,
                "pass_outcome": None, "pass_recipient_name": "Vinícius Júnior",
            },
            # Short, non-progressive, incomplete pass.
            {
                "event_id": "e2", "match_id": "1", "event_type": "Pass", "team_id": 10,
                "team_name": "Brazil", "player_id": 100, "player_name": "Neymar",
                "minute": 20, "x": 40.0, "y": 30.0, "pass_end_x": 42.0, "pass_end_y": 31.0,
                "pass_outcome": "Incomplete", "pass_recipient_name": None,
            },
            # Carry into the final third (x < 80 <= end_x) — always "completed".
            {
                "event_id": "e3", "match_id": "1", "event_type": "Carry", "team_id": 10,
                "team_name": "Brazil", "player_id": 100, "player_name": "Neymar",
                "minute": 25, "x": 75.0, "y": 30.0, "carry_end_x": 82.0, "carry_end_y": 32.0,
            },
            # Won tackle.
            {
                "event_id": "e4", "match_id": "1", "event_type": "Duel", "team_id": 20,
                "team_name": "Croatia", "player_id": 200, "player_name": "Modrić",
                "minute": 30, "x": 60.0, "y": 40.0, "duel_type": "Tackle", "duel_outcome": "Won",
            },
            # Failed recovery.
            {
                "event_id": "e5", "match_id": "1", "event_type": "Ball Recovery", "team_id": 20,
                "team_name": "Croatia", "player_id": 200, "player_name": "Modrić",
                "minute": 35, "x": 55.0, "y": 40.0, "ball_recovery_recovery_failure": True,
            },
            # Clearance — no outcome concept, always "completed".
            {
                "event_id": "e6", "match_id": "1", "event_type": "Clearance", "team_id": 20,
                "team_name": "Croatia", "player_id": 200, "player_name": "Modrić",
                "minute": 40, "x": 10.0, "y": 40.0,
            },
        ]
    )

    rows = serving.build_match_event_rows(2022, events)
    by_id = {row["event_id"]: row for row in rows}

    assert by_id["e1"]["progressive"] is True
    assert by_id["e1"]["completed"] is True
    assert by_id["e1"]["end_x"] == 65.0
    assert by_id["e1"]["recipient_name"] == "Vinícius Júnior"

    assert by_id["e2"]["progressive"] is False
    assert by_id["e2"]["completed"] is False

    assert by_id["e3"]["progressive"] is True
    assert by_id["e3"]["completed"] is True
    assert by_id["e3"]["end_x"] == 82.0

    assert by_id["e4"]["completed"] is True
    assert by_id["e5"]["completed"] is False
    assert by_id["e6"]["completed"] is True


def test_build_match_event_rows_keeps_own_goals_so_the_hero_can_list_them() -> None:
    """"Own Goal Against" não é um chute; sem ele no gold, 30 jogos mostravam placar diferente da lista de gols."""
    events = pd.DataFrame([
        {"event_id": "og1", "match_id": "1", "event_type": "Own Goal Against", "team_id": 20, "team_name": "Croatia",
         "player_id": 200, "player_name": "Mandžukić", "period": 1, "minute": 18},
        {"event_id": "og2", "match_id": "1", "event_type": "Own Goal For", "team_id": 10, "team_name": "France",
         "period": 1, "minute": 18},
    ])
    rows = serving.build_match_event_rows(2018, events)
    assert [row["event_id"] for row in rows] == ["og1"]  # only the player-bearing record
    assert rows[0]["player_name"] == "Mandžukić"
    assert rows[0]["team_name"] == "Croatia"


def test_build_match_player_rows_computes_xa_from_assisted_shot_xg() -> None:
    # xA = the xG of the shot a pass_shot_assist pass set up, joined via
    # pass_assisted_shot_id -> shots.shot_id (StatsBomb parity redesign,
    # phase E1) — previously documented as deferred/impossible, confirmed
    # derivable against real 2022 data.
    matches = pd.DataFrame([{
        "match_id": 1, "home_team_id": 10, "home_team": "Brazil",
        "away_team_id": 20, "away_team": "Croatia", "home_score": 1, "away_score": 0,
        "competition_stage": "Group Stage", "home_team_group": "A", "away_team_group": "A",
    }])
    lineups = pd.DataFrame([
        {"match_id": 1, "team_name": "Brazil", "player_id": 100, "player_name": "Neymar", "positions": [{"position": "Center Forward", "from": "00:00", "to": "90:00"}]},
        {"match_id": 1, "team_name": "Brazil", "player_id": 101, "player_name": "Vinícius Júnior", "positions": [{"position": "Left Wing", "from": "00:00", "to": "90:00"}]},
    ])
    events = pd.DataFrame([
        {
            "match_id": 1, "player_id": 101, "team_id": 10, "team_name": "Brazil", "event_type": "Pass",
            "minute": 40, "pass_shot_assist": True, "pass_assisted_shot_id": "s1",
        },
    ])
    shots = pd.DataFrame([
        {
            "match_id": 1, "shot_id": "s1", "player_id": 100, "team_id": 10, "team_name": "Brazil",
            "statsbomb_xg": 0.42, "is_goal": True,
        },
    ])

    rows = serving.build_match_player_rows(2023, matches, lineups, events, shots)
    by_id = {row["player_id"]: row for row in rows}

    assert by_id["101"]["xa"] == 0.42
    assert by_id["100"]["xa"] == 0.0


def test_event_per90_aggregates_computes_progressive_pressured_and_long_ball_metrics() -> None:
    # Regression for phase D of the StatsBomb parity redesign: these three
    # families of metrics feed webapp.player_analytics's "Progressão"/"Passe"/
    # "Passe longo" radar dimensions, which were completely empty (0%
    # coverage) for every source — including 2026 — before this.
    events = pd.DataFrame(
        [
            # Progressive pass (gain 25, completed).
            {
                "match_id": "1", "player_id": 100, "event_type": "Pass",
                "x": 40.0, "pass_end_x": 65.0, "pass_outcome": None,
                "under_pressure": False, "pass_length": 25.0,
            },
            # Non-progressive, pressured, completed pass.
            {
                "match_id": "1", "player_id": 100, "event_type": "Pass",
                "x": 40.0, "pass_end_x": 42.0, "pass_outcome": None,
                "under_pressure": True, "pass_length": 2.0,
            },
            # Pressured, incomplete pass.
            {
                "match_id": "1", "player_id": 100, "event_type": "Pass",
                "x": 40.0, "pass_end_x": 41.0, "pass_outcome": "Incomplete",
                "under_pressure": True, "pass_length": 1.0,
            },
            # Long ball, completed.
            {
                "match_id": "1", "player_id": 100, "event_type": "Pass",
                "x": 20.0, "pass_end_x": 55.0, "pass_outcome": None,
                "under_pressure": False, "pass_length": 35.0,
            },
            # Progressive carry into the final third (x < 80 <= end_x).
            {
                "match_id": "1", "player_id": 100, "event_type": "Carry",
                "x": 75.0, "carry_end_x": 84.0,
                "pass_outcome": None, "under_pressure": False, "pass_length": None,
            },
        ]
    )

    aggregates = serving._event_per90_aggregates(events)
    key = ("1", "100")

    # Two progressive passes: gain-25 (first row) and the gain-35 long ball
    # (fourth row) both clear the >=10 threshold — progressive and "long
    # ball" aren't mutually exclusive categories.
    assert aggregates["progressive_passes"].get(key) == 2
    assert aggregates["progressive_carries"].get(key) == 1
    assert aggregates["progressive_distance"].get(key) == 25.0 + 35.0 + 9.0
    assert aggregates["pressured_passes"].get(key) == 2
    assert aggregates["pressured_passes_completed"].get(key) == 1
    assert aggregates["total_long_balls"].get(key) == 1
    assert aggregates["accurate_long_balls"].get(key) == 1


def test_match_player_impact_score_stays_unset_for_statsbomb(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # rating/impact (and discrete events/lineups) are a deliberate 2026/
    # TheStatsAPI-exclusive concept, not a StatsBomb data gap — revisited
    # only if 2026 itself switches to a StatsBomb source later (see the
    # module docstring). Regression guard: a prior iteration of this pipeline
    # briefly computed a rating-free impact_score for StatsBomb too; this
    # pins the reverted, current behavior.
    monkeypatch.setattr(serving, "SILVER_BASE_PATH", tmp_path)
    _sample_silver(tmp_path)

    build = serving.build_gold_substrate(2023)

    player_row = build.match_players[0]
    assert player_row["impact_score"] is None
    assert "impact_category" not in player_row["stats"]
    assert build.players_agg[0]["impact_score"] is None


def test_group_name_survives_nan_raw_group_without_becoming_literal_nan() -> None:
    # pd.NA/float('nan') is truthy in Python — `x or y` silently keeps the NaN
    # instead of falling through to the fallback, which used to serialize as
    # the literal string "nan" in gold.standings.group_name.
    # Team names arrive already stripped of " Women's" by silver.py's
    # _clean_team_name by the time they reach _group_name.
    assert serving._group_name(2023, "New Zealand", float("nan")) == "A"
    assert serving._clean(float("nan")) is None
    assert serving._clean("A") == "A"


def test_teams_agg_group_not_corrupted_by_knockout_match_processed_first() -> None:
    # Regression for the real bug found while building the 2023 standings:
    # a knockout match's group_name (derived from just the home side) must
    # not overwrite the away side's true group when that knockout match is
    # iterated before the team's own Group Stage fixtures.
    match_rows = [
        {
            "home_team_id": "1", "home_team_name": "Japan Women's", "away_team_id": "2",
            "away_team_name": "Norway Women's", "home_score": 3, "away_score": 1,
            "stage": "Round 2", "group_name": "C", "home_xg": 1.0, "away_xg": 1.0,
            "home_shots": 5, "away_shots": 5,
        },
        {
            "home_team_id": "2", "home_team_name": "Norway Women's", "away_team_id": "3",
            "away_team_name": "Philippines Women's", "home_score": 6, "away_score": 0,
            "stage": "Group Stage", "group_name": "A", "home_xg": 2.0, "away_xg": 0.1,
            "home_shots": 8, "away_shots": 2,
        },
    ]
    teams = {row["team_id"]: row for row in serving.build_teams_agg_rows(2023, match_rows)}
    assert teams["2"]["group_name"] == "A"


def test_players_agg_carries_nickname_through_in_stats_json() -> None:
    # gold.players_agg has no dedicated player_nickname column — TABLE_COLUMNS/
    # _insert_rows in gold_schema.py only persist declared columns, so a bare
    # top-level key would silently vanish on insert. Regression: the nickname
    # must ride inside `stats` (the one JSONB column that survives), same
    # place build_match_player_rows already puts it.
    match_player_rows = [
        {
            "match_id": "1", "player_id": "12583", "team_id": "3565", "team_name": "Ecuador",
            "player_name": "Carlos Armando Gruezo Arboleda", "position": "Center Defensive Midfield",
            "minutes_played": 45.0, "goals": 0, "assists": 0, "xg": 0.0, "shots": 0,
            "stats": {"jersey_number": 8, "player_nickname": "Carlos Gruezo"},
        },
    ]
    rows = serving.build_players_agg_rows(2022, match_player_rows)
    assert rows[0]["stats"] == {"player_nickname": "Carlos Gruezo"}
    assert rows[0]["player_name"] == "Carlos Armando Gruezo Arboleda"


def test_players_agg_stats_stays_empty_without_a_nickname() -> None:
    match_player_rows = [
        {
            "match_id": "1", "player_id": "1", "team_id": "1", "team_name": "Canada",
            "player_name": "Jonathan David", "position": "Center Forward",
            "minutes_played": 90.0, "goals": 1, "assists": 0, "xg": 0.5, "shots": 2,
            "stats": {"jersey_number": 20, "player_nickname": None},
        },
    ]
    rows = serving.build_players_agg_rows(2022, match_player_rows)
    assert rows[0]["stats"] == {}


def test_standings_only_count_group_stage_matches() -> None:
    # Regression: build_standings_rows used to receive the whole-tournament
    # teams_agg rows directly, so a finalist's group table row showed every
    # knockout win/point mixed in (e.g. "played": 7, "points": 14 in a 4-team
    # group that can only ever produce played=3). Standings must be built from
    # group-stage matches only, independent of the whole-campaign teams_agg.
    match_rows = [
        {
            "home_team_id": "1", "home_team_name": "Argentina", "away_team_id": "2",
            "away_team_name": "Mexico", "home_score": 2, "away_score": 0,
            "stage": "Group Stage", "group_name": "C", "home_xg": 1.0, "away_xg": 0.2,
            "home_shots": 8, "away_shots": 3,
        },
        {
            "home_team_id": "1", "home_team_name": "Argentina", "away_team_id": "3",
            "away_team_name": "Poland", "home_score": 2, "away_score": 0,
            "stage": "Group Stage", "group_name": "C", "home_xg": 1.2, "away_xg": 0.3,
            "home_shots": 9, "away_shots": 4,
        },
        {
            "home_team_id": "4", "home_team_name": "Saudi Arabia", "away_team_id": "1",
            "away_team_name": "Argentina", "home_score": 2, "away_score": 1,
            "stage": "Group Stage", "group_name": "C", "home_xg": 1.5, "away_xg": 1.0,
            "home_shots": 6, "away_shots": 7,
        },
        {
            "home_team_id": "1", "home_team_name": "Argentina", "away_team_id": "5",
            "away_team_name": "Australia", "home_score": 2, "away_score": 1,
            "stage": "Round of 16", "group_name": "C", "home_xg": 1.8, "away_xg": 0.5,
            "home_shots": 12, "away_shots": 5,
        },
    ]
    standings = {row["team_id"]: row for row in serving.build_standings_rows(2023, match_rows)}
    assert standings["1"]["played"] == 3
    assert standings["1"]["points"] == 6


def test_official_schedule_csvs_are_well_formed() -> None:
    expected_counts = {2018: 64, 2019: 52, 2022: 64, 2023: 64}
    for year, count in expected_counts.items():
        path = Path(f"docs/world_cup_{year}_official_schedule.csv")
        assert path.exists(), f"missing {path}"
        with path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        assert len(rows) == count
        for row in rows:
            assert int(row["year"]) == year
            assert row["team_a"]
            assert row["team_b"]
            assert row["date"]
        numbers = sorted(int(row["match_number"]) for row in rows)
        assert numbers == list(range(1, count + 1))


def test_players_agg_drops_squad_members_who_never_played() -> None:
    # Regression (UI audit 2026-11-30): unused substitutes sit in the lineup with 0 minutes and
    # showed up as "4 jogos, 0 min, 0 gols" with a full-looking profile and in every player list.
    def row(player_id: str, name: str, match_id: str, minutes: float) -> dict:
        return {
            "match_id": match_id, "player_id": player_id, "team_id": "1", "team_name": "Japan",
            "player_name": name, "position": "Goalkeeper", "minutes_played": minutes,
            "goals": 0, "assists": 0, "xg": 0.0, "shots": 0, "stats": {},
        }

    rows = serving.build_players_agg_rows(
        2022,
        [
            row("1", "Starter", "10", 90.0), row("1", "Starter", "11", 90.0),
            row("2", "Bench Warmer", "10", 0.0), row("2", "Bench Warmer", "11", 0.0),
            row("3", "Late Sub", "10", 0.0), row("3", "Late Sub", "11", 12.0),
        ],
    )

    by_name = {r["player_name"]: r for r in rows}
    assert set(by_name) == {"Starter", "Late Sub"}  # the unused sub is gone
    # "games" counts matches actually played: on the bench for match 10, 12 minutes in match 11 -> 1 game
    assert by_name["Late Sub"]["games"] == 1 and by_name["Late Sub"]["minutes_played"] == 12.0
    assert by_name["Starter"]["games"] == 2
    assert serving.build_players_agg_rows(2022, [row("2", "Bench Warmer", "10", 0.0)]) == []


def test_every_statsbomb_position_in_the_ingested_editions_has_a_role() -> None:
    # Regression (copy audit 2026-11-30): "Secondary Striker" (2018 only) had no entry, so Eriksen,
    # De Bruyne, Gavranovic and Seferovic had no role and showed the raw English label.
    assert serving._statsbomb_role_for("Secondary Striker") == "Segundo atacante"
    assert serving._statsbomb_role_for("Right Center Back") == "Zagueiro"
    assert serving._statsbomb_role_for("") is None
    for position in ("Center Forward", "Left Center Forward", "Right Center Forward", "Secondary Striker"):
        assert serving._statsbomb_role_for(position) in {"Centroavante", "Segundo atacante"}
