"""Penalty shootout (StatsBomb period 5) must not be counted as match play.

Real bug found by the 2026-11-30 UI audit: on the 2022 final (3-3) the shootout
kicks were counted as goals/shots/xG (Messi 9 goals instead of 7, "12 gols" in
a 3x3), stretched minutes played past extra time, and the match had no winner.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from statsbomb import serving

HOME, AWAY = 1, 2


def _match(match_id: int, home_score: int, away_score: int, stage: str = "Quarter-finals") -> dict:
    return {
        "match_id": match_id, "edition_year": 2023, "match_date": f"2023-08-{match_id:02d}",
        "kick_off": "10:00:00.000", "competition_stage": stage, "home_team_id": HOME,
        "home_team": "Home FC", "home_team_group": None, "away_team_id": AWAY, "away_team": "Away FC",
        "away_team_group": None, "home_score": home_score, "away_score": away_score,
        "stadium": "Arena", "stadium_country_name": "Nowhere", "referee": None,
    }


def _shot(match_id: int, shot_id: str, team_id: int, player_id: float, period: int, *, goal: bool, xg: float, minute: int) -> dict:
    return {
        "match_id": match_id, "shot_id": shot_id, "edition_year": 2023, "team_id": team_id,
        "team_name": "Home FC" if team_id == HOME else "Away FC", "player_id": player_id,
        "player_name": f"P{int(player_id)}", "x": 108.0, "y": 40.0, "statsbomb_xg": xg,
        "shot_outcome": "Goal" if goal else "Saved", "body_part": "Right Foot",
        "shot_type": "Penalty" if period == 5 else "Open Play", "is_goal": goal,
        "is_on_target": True, "is_penalty": period == 5, "has_360": False,
        "minute": minute, "period": period,
    }


@pytest.fixture
def silver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(serving, "SILVER_BASE_PATH", tmp_path)
    matches = pd.DataFrame(
        [
            _match(1, 1, 1),   # level after extra time -> shootout 4-3 to Home
            _match(2, 2, 1),   # decided in extra time
            _match(3, 1, 0),   # decided in regulation
        ]
    )
    lineups = pd.DataFrame(
        [
            {
                "match_id": 1, "edition_year": 2023, "team_name": "Home FC", "player_id": 100,
                "player_name": "Striker", "player_nickname": None, "jersey_number": 9, "country": "X",
                # still on the pitch at the end ("to" is None) -> minutes = last match-play minute
                "positions": [{"position": "Center Forward", "from": "00:00", "to": None, "from_period": 1, "to_period": 4}],
            }
        ]
    )
    events = pd.DataFrame(
        [
            {"match_id": 1, "period": 1, "minute": 10, "pass_goal_assist": False, "player_id": 100.0},
            {"match_id": 1, "period": 4, "minute": 119, "pass_goal_assist": False, "player_id": 100.0},
            # shootout events keep the clock running past extra time — must NOT extend minutes played
            {"match_id": 1, "period": 5, "minute": 127, "pass_goal_assist": False, "player_id": 100.0},
            {"match_id": 2, "period": 3, "minute": 95, "pass_goal_assist": False, "player_id": float("nan")},
            {"match_id": 3, "period": 2, "minute": 80, "pass_goal_assist": False, "player_id": float("nan")},
        ]
    )
    shots = pd.DataFrame(
        [
            _shot(1, "play-goal", HOME, 100.0, 1, goal=True, xg=0.5, minute=30),
            # shootout: Home scores 4, Away scores 3 (+1 saved)
            *[_shot(1, f"h{i}", HOME, 100.0 if i == 0 else 101.0, 5, goal=True, xg=0.78, minute=120 + i) for i in range(4)],
            *[_shot(1, f"a{i}", AWAY, 200.0, 5, goal=True, xg=0.78, minute=121 + i) for i in range(3)],
            _shot(1, "a-miss", AWAY, 200.0, 5, goal=False, xg=0.78, minute=125),
            _shot(2, "et-goal", HOME, 100.0, 3, goal=True, xg=0.2, minute=95),
        ]
    )
    for name, frame in (("matches", matches), ("lineups", lineups), ("events", events), ("shots", shots)):
        path = tmp_path / name / "edition_year=2023.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(path, index=False)
    return tmp_path


def test_shootout_decides_the_match_without_changing_the_score(silver: Path) -> None:
    build = serving.build_gold_substrate(2023)
    match = next(row for row in build.matches if row["match_id"] == "1")

    assert (match["home_score"], match["away_score"]) == (1, 1)  # score stays the match-play score
    assert (match["penalty_home_score"], match["penalty_away_score"]) == (4, 3)
    assert match["decided_by"] == "penalties"
    assert match["winner_name"] == "Home FC"


def test_extra_time_and_regulation_are_told_apart(silver: Path) -> None:
    build = serving.build_gold_substrate(2023)
    by_id = {row["match_id"]: row for row in build.matches}

    assert by_id["2"]["decided_by"] == "extra_time" and by_id["2"]["winner_name"] == "Home FC"
    assert by_id["3"]["decided_by"] == "regulation"
    assert by_id["3"]["penalty_home_score"] is None and by_id["3"]["penalty_away_score"] is None


def test_shootout_kicks_are_not_shots_goals_or_xg(silver: Path) -> None:
    build = serving.build_gold_substrate(2023)
    match = next(row for row in build.matches if row["match_id"] == "1")

    # only the in-play shot counts for the match's xG/shots
    assert match["home_shots"] == 1 and match["home_xg"] == pytest.approx(0.5)
    assert match["away_shots"] is None or match["away_shots"] == 0

    striker = next(row for row in build.match_players if row["player_id"] == "100" and row["match_id"] == "1")
    assert striker["goals"] == 1  # not 2: his shootout kick is not a goal
    assert striker["shots"] == 1

    # the edition's own totals ignore the shootout too: 1 + 1 play shots, not 10 more kicks
    assert build.edition_summary[0]["shots"] == 2


def test_shootout_kicks_survive_only_as_flagged_match_shots(silver: Path) -> None:
    build = serving.build_gold_substrate(2023)
    kicks = [row for row in build.match_shots if (row["payload"] or {}).get("period") == 5]

    assert len(kicks) == 8  # 4 + 3 + 1 saved
    assert all(row["is_penalty"] for row in kicks)
    assert len(build.match_shots) == 10  # + 1 play shot + 1 extra-time shot


def test_shootout_does_not_stretch_minutes_played(silver: Path) -> None:
    build = serving.build_gold_substrate(2023)
    striker = next(row for row in build.match_players if row["player_id"] == "100" and row["match_id"] == "1")

    # last match-play event is minute 119 (+1) = 120, not the shootout's 127 (+1)
    assert striker["minutes_played"] == pytest.approx(120.0)


def _stint(start: str, end: str | None) -> dict:
    return {"position": "Right Wing", "from": start, "to": end}


def test_minutes_ignore_the_backwards_clock_stints_statsbomb_writes_for_shootout_matches() -> None:
    # Messi in the 2022 final: 00:00-112:50, then 112:50-66:21 and an open stint from 66:21.
    # The open stint used to be summed to the final whistle: 212 minutes in one match.
    messi = [_stint("00:00", "112:50"), _stint("112:50", "66:21"), _stint("66:21", None)]
    minutes, _ = serving._minutes_from_positions(messi, 120.0)

    assert minutes == pytest.approx(120.0, abs=0.1)  # finished the match: 112:50 + the rest up to 120


def test_minutes_for_ordinary_lineups_are_unchanged() -> None:
    full = [_stint("00:00", None)]
    assert serving._minutes_from_positions(full, 97.0)[0] == pytest.approx(97.0)
    # came on at 60'
    assert serving._minutes_from_positions([_stint("60:00", None)], 96.0)[0] == pytest.approx(36.0)
    # substituted off at 70'
    assert serving._minutes_from_positions([_stint("00:00", "70:00")], 96.0)[0] == pytest.approx(70.0)
    # position change at 45' keeps counting (stint ends where the next begins)
    changed = [_stint("00:00", "45:00"), _stint("45:00", None)]
    assert serving._minutes_from_positions(changed, 95.0)[0] == pytest.approx(95.0)
    # backwards clock but NOT left open: the player was taken off — nothing extra is credited
    off = [_stint("00:00", "80:00"), _stint("80:00", "30:00")]
    assert serving._minutes_from_positions(off, 120.0)[0] == pytest.approx(80.0)
    assert serving._minutes_from_positions(None, 90.0) == (0.0, None)
