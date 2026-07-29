"""Data-availability report (bronze/silver parquet, all configured seasons)
plus a Postgres gold/core consistency check (only the editions actually
built into `gold.*` — currently 2019/2022/2023, see `serving.py`).

Replaces `validate_world_cup_data.py`/`validate.py` (identical duplicates —
removed alongside the rest of the old loose-script pipeline).
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from gold_schema import database_url_from_env

from .config import WORLD_CUP_SEASONS

BRONZE_BASE_PATH = Path("data/bronze/statsbomb/world_cup")
SILVER_BASE_PATH = Path("data/silver/world_cup")


def _read_parquet_if_exists(path: Path) -> pd.DataFrame:
    return pd.read_parquet(path) if path.exists() else pd.DataFrame()


def build_data_availability_report() -> pd.DataFrame:
    rows = []
    for season in WORLD_CUP_SEASONS:
        edition_year = season.edition_year
        matches = _read_parquet_if_exists(BRONZE_BASE_PATH / str(edition_year) / "matches.parquet")
        events = _read_parquet_if_exists(BRONZE_BASE_PATH / str(edition_year) / "events.parquet")
        lineups = _read_parquet_if_exists(BRONZE_BASE_PATH / str(edition_year) / "lineups.parquet")
        frames = _read_parquet_if_exists(BRONZE_BASE_PATH / str(edition_year) / "frames_360.parquet")
        shots = events[events["type"] == "Shot"].copy() if not events.empty and "type" in events.columns else pd.DataFrame()

        rows.append(
            {
                "edition_year": edition_year,
                "competition_label": season.competition_label,
                "matches": len(matches),
                "events": len(events),
                "lineups": len(lineups),
                "shots": len(shots),
                "has_match_data": not matches.empty,
                "has_event_data": not events.empty,
                "has_lineups": not lineups.empty,
                "has_shots": not shots.empty,
                "has_xg": (
                    "shot_statsbomb_xg" in shots.columns and shots["shot_statsbomb_xg"].notna().any()
                ) if not shots.empty else False,
                "has_360": not frames.empty,
            }
        )

    report = pd.DataFrame(rows)
    output_path = SILVER_BASE_PATH / "metadata" / "world_cup_data_availability.parquet"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    report.to_parquet(output_path, index=False)
    return report


def gold_consistency_report(database_url: str | None = None) -> pd.DataFrame:
    """Same checks used to validate the `internal-ids` migration: row counts
    per edition, orphan match_players/match_shots (referencing a match_id
    absent from gold.matches), and duplicate match_key across core.matches.
    """
    import psycopg2

    with psycopg2.connect(database_url or database_url_from_env()) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT DISTINCT edition_year FROM gold.edition_summary ORDER BY edition_year")
            years = [row[0] for row in cur.fetchall()]

            rows = []
            for year in years:
                cur.execute("SELECT count(*) FROM gold.matches WHERE edition_year = %s", (year,))
                matches = cur.fetchone()[0]
                cur.execute("SELECT count(*) FROM gold.match_players WHERE edition_year = %s", (year,))
                match_players = cur.fetchone()[0]
                cur.execute("SELECT count(*) FROM gold.match_shots WHERE edition_year = %s", (year,))
                match_shots = cur.fetchone()[0]
                cur.execute("SELECT count(*) FROM gold.teams_agg WHERE edition_year = %s", (year,))
                teams = cur.fetchone()[0]
                cur.execute(
                    """
                    SELECT count(*) FROM gold.match_players mp
                    LEFT JOIN gold.matches gm ON gm.edition_year = mp.edition_year AND gm.match_id = mp.match_id
                    WHERE mp.edition_year = %s AND gm.match_id IS NULL
                    """,
                    (year,),
                )
                orphan_match_players = cur.fetchone()[0]
                cur.execute(
                    """
                    SELECT count(*) FROM gold.match_shots ms
                    LEFT JOIN gold.matches gm ON gm.edition_year = ms.edition_year AND gm.match_id = ms.match_id
                    WHERE ms.edition_year = %s AND gm.match_id IS NULL
                    """,
                    (year,),
                )
                orphan_match_shots = cur.fetchone()[0]
                cur.execute(
                    "SELECT count(*) FROM core.matches WHERE edition_year = %s AND match_key IS NULL",
                    (year,),
                )
                without_match_key = cur.fetchone()[0]
                cur.execute(
                    """
                    SELECT match_key, count(*) FROM core.matches
                    WHERE edition_year = %s AND match_key IS NOT NULL
                    GROUP BY match_key HAVING count(*) > 1
                    """,
                    (year,),
                )
                duplicate_match_keys = cur.fetchall()

                rows.append(
                    {
                        "edition_year": year,
                        "matches": matches,
                        "match_players": match_players,
                        "match_shots": match_shots,
                        "teams": teams,
                        "orphan_match_players": orphan_match_players,
                        "orphan_match_shots": orphan_match_shots,
                        "without_match_key": without_match_key,
                        "duplicate_match_keys": len(duplicate_match_keys),
                        "ok": (
                            orphan_match_players == 0
                            and orphan_match_shots == 0
                            and len(duplicate_match_keys) == 0
                        ),
                    }
                )

    return pd.DataFrame(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate StatsBomb bronze/silver coverage and Postgres gold consistency.")
    parser.parse_args(argv)

    print("\nStatsBomb bronze/silver availability")
    print(build_data_availability_report().to_string(index=False))

    print("\nPostgres gold/core consistency (every edition materialized into gold.*)")
    report = gold_consistency_report()
    if report.empty:
        print("(no editions built into gold yet)")
    else:
        print(report.to_string(index=False))
        if not report["ok"].all():
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
