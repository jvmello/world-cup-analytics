"""Bronze extraction: StatsBomb open data -> parquet on disk.

Public, free, no API key — safe to (re-)run anytime. Bronze is the rollback
point: nothing downstream ever mutates these files, so a bad silver/gold
build can always be redone from what's already on disk without hitting
StatsBomb again.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd
from statsbombpy import sb

from .config import SEASONS_BY_YEAR, StatsBombSeason, WORLD_CUP_SEASONS

BRONZE_BASE_PATH = Path("data/bronze/statsbomb/world_cup")


def _write_parquet(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)


def extract_matches(season: StatsBombSeason) -> pd.DataFrame:
    print(f"[statsbomb.extract] matches for {season.edition_year}")
    matches = sb.matches(competition_id=season.competition_id, season_id=season.season_id)
    matches["edition_year"] = season.edition_year
    matches["competition_id"] = season.competition_id
    matches["season_id"] = season.season_id
    _write_parquet(matches, BRONZE_BASE_PATH / str(season.edition_year) / "matches.parquet")
    return matches


def extract_events(season: StatsBombSeason, matches: pd.DataFrame) -> pd.DataFrame:
    all_events = []
    for match_id in matches["match_id"].dropna().unique().tolist():
        try:
            events = sb.events(match_id=match_id)
            events["match_id"] = match_id
            events["edition_year"] = season.edition_year
            all_events.append(events)
        except Exception as error:
            print(f"[statsbomb.extract] error events match_id={match_id}: {error}")
    if not all_events:
        return pd.DataFrame()
    events_df = pd.concat(all_events, ignore_index=True)
    _write_parquet(events_df, BRONZE_BASE_PATH / str(season.edition_year) / "events.parquet")
    return events_df


def extract_lineups(season: StatsBombSeason, matches: pd.DataFrame) -> pd.DataFrame:
    all_lineups = []
    for match_id in matches["match_id"].dropna().unique().tolist():
        try:
            lineups_by_team = sb.lineups(match_id=match_id)
            for team_name, lineup_df in lineups_by_team.items():
                lineup_df = lineup_df.copy()
                lineup_df["match_id"] = match_id
                lineup_df["edition_year"] = season.edition_year
                lineup_df["team_name"] = team_name
                all_lineups.append(lineup_df)
        except Exception as error:
            print(f"[statsbomb.extract] error lineups match_id={match_id}: {error}")
    if not all_lineups:
        return pd.DataFrame()
    lineups_df = pd.concat(all_lineups, ignore_index=True)
    _write_parquet(lineups_df, BRONZE_BASE_PATH / str(season.edition_year) / "lineups.parquet")
    return lineups_df


def extract_360_frames_if_available(season: StatsBombSeason, matches: pd.DataFrame) -> pd.DataFrame:
    all_frames = []
    for match_id in matches["match_id"].dropna().unique().tolist():
        try:
            frames = sb.frames(match_id=match_id)
            frames["match_id"] = match_id
            frames["edition_year"] = season.edition_year
            all_frames.append(frames)
        except Exception as error:
            print(f"[statsbomb.extract] no 360 frames match_id={match_id}: {error}")
    if not all_frames:
        return pd.DataFrame()
    frames_df = pd.concat(all_frames, ignore_index=True)
    _write_parquet(frames_df, BRONZE_BASE_PATH / str(season.edition_year) / "frames_360.parquet")
    return frames_df


def extract_season(season: StatsBombSeason) -> None:
    matches = extract_matches(season)
    events = extract_events(season, matches)
    lineups = extract_lineups(season, matches)
    frames = extract_360_frames_if_available(season, matches)
    print(
        f"[statsbomb.extract] {season.edition_year} done: "
        f"matches={len(matches)}, events={len(events)}, "
        f"lineups={len(lineups)}, frames_360={len(frames)}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Extract StatsBomb World Cup open data to bronze parquet.")
    parser.add_argument(
        "--year", type=int, default=None,
        help="Extract a single edition (e.g. 2019). Default: every season in WORLD_CUP_SEASONS.",
    )
    args = parser.parse_args(argv)

    if args.year is not None:
        season = SEASONS_BY_YEAR.get(args.year)
        if season is None:
            raise SystemExit(f"No StatsBomb season configured for edition {args.year}")
        extract_season(season)
        return 0

    for season in WORLD_CUP_SEASONS:
        extract_season(season)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
