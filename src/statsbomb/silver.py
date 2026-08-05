"""Bronze parquet -> silver parquet, per edition. Normalizes StatsBomb's raw
event/lineup shape into flatter tables `src/statsbomb/serving.py` builds the
gold substrate from. Kept as parquet (not Postgres) — this is staging, same
role bronze JSON plays for `thestatsapi`.

Fixes a real bug from the old `build_silver_world_cup.py`: it called
`ast.literal_eval` without ever importing `ast` (would raise `NameError` the
moment a `location`-style column arrived as a string instead of a native
list/array — silently never hit before because it only ever ran against
data where pandas had already deserialized those columns).
"""

from __future__ import annotations

import argparse
import ast
import re
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .config import SEASONS_BY_YEAR, WORLD_CUP_SEASONS

BRONZE_BASE_PATH = Path("data/bronze/statsbomb/world_cup")
SILVER_BASE_PATH = Path("data/silver/world_cup")

# StatsBomb suffixes women's national teams with " Women's" (sometimes
# truncated to just " W" — e.g. "Zambia W", "Cameroon W" — presumably a
# length limit on their side). The men's/women's team is the same national
# side for display purposes (same flag, same country translation), so this
# strips the suffix rather than showing "France Women's" in the UI. A few
# names also differ from how the men's editions (and the frontend's
# `countryMeta` translation dict) spell the same country — normalized here
# so both genders resolve to the same display name/flag.
_WOMENS_SUFFIX_RE = re.compile(r"\s*Women's$|\s+W$")
_TEAM_NAME_ALIASES = {
    "Korea Republic": "South Korea",
    "China PR": "China",
    "Republic of Ireland": "Ireland",
}


def _clean_team_name(value: Any) -> Any:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return value
    name = _WOMENS_SUFFIX_RE.sub("", str(value)).strip()
    return _TEAM_NAME_ALIASES.get(name, name)


def _clean_team_names(series: pd.Series) -> pd.Series:
    return series.apply(_clean_team_name)


def _read_parquet_if_exists(path: Path) -> pd.DataFrame:
    return pd.read_parquet(path) if path.exists() else pd.DataFrame()


def _column_or_none(df: pd.DataFrame, column: str) -> pd.Series:
    return df[column] if column in df.columns else pd.Series([None] * len(df), index=df.index)


def _get_list_value(value: Any, index: int) -> float | None:
    if value is None:
        return None
    if isinstance(value, float) and pd.isna(value):
        return None
    if isinstance(value, str):
        try:
            value = ast.literal_eval(value)
        except (ValueError, SyntaxError):
            return None
    if isinstance(value, (list, tuple, np.ndarray)) and len(value) > index:
        item = value[index]
        return None if item is None else float(item)
    return None


def build_silver_matches(edition_year: int) -> pd.DataFrame:
    matches = _read_parquet_if_exists(BRONZE_BASE_PATH / str(edition_year) / "matches.parquet")
    if matches.empty:
        return pd.DataFrame()

    selected = [
        "match_id", "edition_year", "competition_id", "season_id",
        "match_date", "kick_off", "match_week", "competition_stage",
        "home_team_id", "home_team", "home_team_group",
        "away_team_id", "away_team", "away_team_group",
        "home_score", "away_score", "match_status",
        "stadium", "stadium_country_name", "referee",
    ]
    existing = [c for c in selected if c in matches.columns]
    silver = matches[existing].copy()
    for column in ("home_team", "away_team"):
        if column in silver.columns:
            silver[column] = _clean_team_names(silver[column])

    output_path = SILVER_BASE_PATH / "matches" / f"edition_year={edition_year}.parquet"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    silver.to_parquet(output_path, index=False)
    return silver


def build_silver_lineups(edition_year: int) -> pd.DataFrame:
    lineups = _read_parquet_if_exists(BRONZE_BASE_PATH / str(edition_year) / "lineups.parquet")
    if lineups.empty:
        return pd.DataFrame()
    if "team_name" in lineups.columns:
        lineups = lineups.copy()
        lineups["team_name"] = _clean_team_names(lineups["team_name"])

    output_path = SILVER_BASE_PATH / "lineups" / f"edition_year={edition_year}.parquet"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lineups.to_parquet(output_path, index=False)
    return lineups


def build_silver_events(edition_year: int) -> pd.DataFrame:
    events = _read_parquet_if_exists(BRONZE_BASE_PATH / str(edition_year) / "events.parquet")
    if events.empty:
        return pd.DataFrame()

    silver = pd.DataFrame()
    silver["event_id"] = _column_or_none(events, "id")
    silver["match_id"] = _column_or_none(events, "match_id")
    silver["edition_year"] = edition_year
    silver["event_index"] = _column_or_none(events, "index")
    silver["period"] = _column_or_none(events, "period")
    silver["minute"] = _column_or_none(events, "minute")
    silver["second"] = _column_or_none(events, "second")
    silver["event_type"] = _column_or_none(events, "type")
    silver["team_id"] = _column_or_none(events, "team_id")
    silver["team_name"] = _clean_team_names(_column_or_none(events, "team"))
    silver["player_id"] = _column_or_none(events, "player_id")
    silver["player_name"] = _column_or_none(events, "player")
    silver["position_name"] = _column_or_none(events, "position")
    silver["play_pattern"] = _column_or_none(events, "play_pattern")
    silver["pass_goal_assist"] = _column_or_none(events, "pass_goal_assist")
    silver["pass_shot_assist"] = _column_or_none(events, "pass_shot_assist")
    # `pass_assisted_shot_id` joins a pass_shot_assist pass to the Shot event
    # it set up (its `event_id`) — xA = that shot's own xG, aggregated in
    # serving.py. Confirmed against real 2022 data: the join resolves to a
    # real Shot row with a real shot_statsbomb_xg value.
    silver["pass_assisted_shot_id"] = _column_or_none(events, "pass_assisted_shot_id")
    silver["pass_recipient_id"] = _column_or_none(events, "pass_recipient_id")
    silver["pass_recipient_name"] = _column_or_none(events, "pass_recipient")
    silver["foul_committed_card"] = _column_or_none(events, "foul_committed_card")
    silver["bad_behaviour_card"] = _column_or_none(events, "bad_behaviour_card")
    silver["substitution_replacement_id"] = _column_or_none(events, "substitution_replacement_id")
    silver["x"] = _column_or_none(events, "location").apply(lambda v: _get_list_value(v, 0))
    silver["y"] = _column_or_none(events, "location").apply(lambda v: _get_list_value(v, 1))
    # Everything below feeds the per-90 aggregates in serving.py's build_match_player_rows
    # (passes/duels/dribbles/defensive actions/pressures/goalkeeping) — previously read from
    # bronze and then dropped here, leaving only goals/assists/shots/xg. See
    # specs/020-statsbomb-portable-analytics's parity plan (rating/impact_score/club
    # affiliation, TheStatsAPI-only, were cut instead of ported — see wc-player-identity-links).
    silver["under_pressure"] = _column_or_none(events, "under_pressure")
    silver["counterpress"] = _column_or_none(events, "counterpress")
    silver["duel_type"] = _column_or_none(events, "duel_type")
    silver["duel_outcome"] = _column_or_none(events, "duel_outcome")
    silver["dribble_outcome"] = _column_or_none(events, "dribble_outcome")
    silver["pass_length"] = _column_or_none(events, "pass_length")
    silver["pass_outcome"] = _column_or_none(events, "pass_outcome")
    silver["pass_cross"] = _column_or_none(events, "pass_cross")
    silver["ball_recovery_offensive"] = _column_or_none(events, "ball_recovery_offensive")
    silver["ball_recovery_recovery_failure"] = _column_or_none(events, "ball_recovery_recovery_failure")
    silver["interception_outcome"] = _column_or_none(events, "interception_outcome")
    silver["goalkeeper_type"] = _column_or_none(events, "goalkeeper_type")
    silver["goalkeeper_outcome"] = _column_or_none(events, "goalkeeper_outcome")
    silver["tactics"] = _column_or_none(events, "tactics")
    # Destination coordinates — bronze already has these (statsbombpy's flatten
    # produces them as plain [x, y] list columns, confirmed against real 2022
    # data), just never carried past this rebuild-from-scratch DataFrame.
    # Unlocks progressive passes/carries, a real pass map (not just origin
    # points), and per-player action maps with a real end point instead of
    # falling back to the start location. `carry_end_location` has no analog
    # start-side gap — Carry events already get `x`/`y` above like every
    # other event type — only the destination was missing.
    silver["pass_end_x"] = _column_or_none(events, "pass_end_location").apply(lambda v: _get_list_value(v, 0))
    silver["pass_end_y"] = _column_or_none(events, "pass_end_location").apply(lambda v: _get_list_value(v, 1))
    silver["carry_end_x"] = _column_or_none(events, "carry_end_location").apply(lambda v: _get_list_value(v, 0))
    silver["carry_end_y"] = _column_or_none(events, "carry_end_location").apply(lambda v: _get_list_value(v, 1))

    output_path = SILVER_BASE_PATH / "events" / f"edition_year={edition_year}.parquet"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    silver.to_parquet(output_path, index=False)
    return silver


def build_silver_shots(edition_year: int) -> pd.DataFrame:
    events = _read_parquet_if_exists(BRONZE_BASE_PATH / str(edition_year) / "events.parquet")
    matches = _read_parquet_if_exists(BRONZE_BASE_PATH / str(edition_year) / "matches.parquet")
    frames = _read_parquet_if_exists(BRONZE_BASE_PATH / str(edition_year) / "frames_360.parquet")
    if events.empty or "type" not in events.columns:
        return pd.DataFrame()

    shots = events[events["type"] == "Shot"].copy()
    if shots.empty:
        return pd.DataFrame()

    match_columns = ["match_id", "match_date", "home_team", "away_team", "competition_stage"]
    existing_match_columns = [c for c in match_columns if c in matches.columns]
    match_context = matches[existing_match_columns].drop_duplicates("match_id").copy() if existing_match_columns else pd.DataFrame()
    for column in ("home_team", "away_team"):
        if column in match_context.columns:
            match_context[column] = _clean_team_names(match_context[column])
    silver = shots.merge(match_context, on="match_id", how="left") if not match_context.empty else shots

    silver["shot_id"] = _column_or_none(silver, "id")
    silver["edition_year"] = edition_year
    silver["team_id"] = _column_or_none(silver, "team_id")
    silver["team_name"] = _clean_team_names(_column_or_none(silver, "team"))
    silver["player_id"] = _column_or_none(silver, "player_id")
    silver["player_name"] = _column_or_none(silver, "player")
    silver["x"] = _column_or_none(silver, "location").apply(lambda v: _get_list_value(v, 0))
    silver["y"] = _column_or_none(silver, "location").apply(lambda v: _get_list_value(v, 1))
    silver["statsbomb_xg"] = _column_or_none(silver, "shot_statsbomb_xg")
    silver["shot_outcome"] = _column_or_none(silver, "shot_outcome")
    silver["body_part"] = _column_or_none(silver, "shot_body_part")
    silver["shot_type"] = _column_or_none(silver, "shot_type")
    silver["is_goal"] = silver["shot_outcome"].astype(str).str.lower().eq("goal")
    silver["is_on_target"] = silver["shot_outcome"].astype(str).isin(["Goal", "Saved", "Saved to Post"])
    silver["is_penalty"] = _column_or_none(silver, "shot_type").astype(str).str.lower().eq("penalty")
    silver["has_360"] = not frames.empty
    # `shot_end_location` is [x, y] for a shot that never reaches the goal
    # line (blocked/wayward — index 0 is the pitch x where it stopped, not
    # meaningful for goal-mouth placement) or [x, y, z] once it does (on
    # target, past the line, or a goal — x is ~120, y/z are the goal-mouth
    # placement). Named/split here for a penalty/shot-placement diagram —
    # index 0 (pitch x) is deliberately not carried, only y/z matter for that.
    silver["shot_end_y"] = _column_or_none(silver, "shot_end_location").apply(lambda v: _get_list_value(v, 1))
    silver["shot_end_z"] = _column_or_none(silver, "shot_end_location").apply(lambda v: _get_list_value(v, 2))

    output_path = SILVER_BASE_PATH / "shots" / f"edition_year={edition_year}.parquet"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    silver.to_parquet(output_path, index=False)
    return silver


def build_silver_players(edition_year: int) -> pd.DataFrame:
    lineups = _read_parquet_if_exists(BRONZE_BASE_PATH / str(edition_year) / "lineups.parquet")
    if lineups.empty:
        return pd.DataFrame()

    selected = ["player_id", "player_name", "player_nickname", "team_name", "jersey_number", "country", "positions"]
    existing = [c for c in selected if c in lineups.columns]
    players = lineups[existing].copy()
    if "team_name" in players.columns:
        players["team_name"] = _clean_team_names(players["team_name"])
    players["edition_year"] = edition_year
    if "player_nickname" not in players.columns:
        players["player_nickname"] = None
    players["player_full_name"] = players["player_name"]
    players["player_display_name"] = players["player_nickname"].where(
        players["player_nickname"].notna() & players["player_nickname"].astype(str).str.strip().ne(""),
        players["player_full_name"],
    )
    players = players.drop_duplicates(subset=["edition_year", "player_id", "team_name"])

    output_path = SILVER_BASE_PATH / "players" / f"edition_year={edition_year}.parquet"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    players.to_parquet(output_path, index=False)
    return players


def build_edition(edition_year: int) -> dict[str, int]:
    matches = build_silver_matches(edition_year)
    events = build_silver_events(edition_year)
    shots = build_silver_shots(edition_year)
    lineups = build_silver_lineups(edition_year)
    players = build_silver_players(edition_year)
    counts = {
        "matches": len(matches), "events": len(events), "shots": len(shots),
        "lineups": len(lineups), "players": len(players),
    }
    print(f"[statsbomb.silver] {edition_year}: {counts}")
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build StatsBomb World Cup silver parquet from bronze.")
    parser.add_argument("--year", type=int, default=None, help="Build a single edition. Default: every configured season.")
    args = parser.parse_args(argv)

    if args.year is not None:
        if args.year not in SEASONS_BY_YEAR:
            raise SystemExit(f"No StatsBomb season configured for edition {args.year}")
        build_edition(args.year)
        return 0

    for season in WORLD_CUP_SEASONS:
        build_edition(season.edition_year)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
