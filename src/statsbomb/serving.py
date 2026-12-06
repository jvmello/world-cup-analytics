"""Silver parquet -> Postgres `gold`/`core` substrate, one edition at a time.

Mirrors `thestatsapi.serving`'s shape (`GoldServingBuild` with the same
`TABLE_COLUMNS`), but maps StatsBomb's event-level data instead of
TheStatsAPI's already-curated analytics. `rating`/`impact_score` stay NULL
here on purpose — not a data gap, a product decision: rating/impact (and
discrete events/lineups) are kept exclusive to 2026/TheStatsAPI for now,
revisited only if 2026 itself switches to a StatsBomb source later. `xa`
IS populated (StatsBomb parity redesign phase E1) — the xG of the shot a
`pass_shot_assist` pass set up, joined via `pass_assisted_shot_id`; earlier
docstrings in this file called it undeferrable/deferred before this join
was found to actually resolve against real data.
`resolved_position`,
`benchmark_position` (both scopes) and `radar`/`radar_dimensions`
(`players_agg` only, mirroring where TheStatsAPI actually materializes them
too — its own per-match `benchmark_position`/radar stay unset, only the
edition-wide aggregate gets them) ARE populated here: StatsBomb's lineup data
already carries a real position per player (e.g. "Right Center Back"), more
reliable than TheStatsAPI's own statistical inference from coarse G/D/M/F
codes, so `_STATSBOMB_POSITION_TO_ROLE` below just translates StatsBomb's
vocabulary into the same Portuguese role labels `webapp.player_positions`
already knows how to bucket — no per-match position inference needed. Team
radar/benchmarks stay out of scope (needs per-game team aggregates —
`average_possession`, `recoveries_per_game`, etc. — this module's
`teams_agg` builder doesn't compute yet).

`is_starter`/`finished_match` (`match_players` only) ARE populated —
StatsBomb's raw lineup `positions[0].start_reason`/`positions[-1].to`
already say whether a player began/ended the match on the pitch, `None`
when a player has no positions data at all (a real StatsBomb gap for some
players, same edge case `_minutes_from_positions` already tolerates).

No `api_payloads` are generated here (`GoldServingBuild.api_payloads` stays
empty and no factory is passed to `replace_year`) — `DataService`'s dynamic
`_gold_cutover_active` check only activates the pre-computed-JSON fast path
when `gold.api_payloads` actually has rows for an edition, so these editions
naturally fall through to the existing frame-based rendering path (extended
in `webapp/data_service.py` to also read the Postgres substrate this module
writes, alongside the older all-parquet 1958-2018 tables). Replicating the
full 2026 payload system would mean re-deriving the per-match narrative/JSON
machinery TheStatsAPI's curated data was built for — not worth it for a
structural read of open event data.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import pandas as pd

from gold_schema import GoldServingBuild, GoldServingRepository, GOLD_TABLES
from webapp.kit_colors import kits_for
from webapp.player_analytics import build_reference_distribution, calculate_player_radar
from webapp.player_positions import assign_benchmark_cohorts, radar_profile_group
from webapp.thestatsapi_service import number

from .config import SEASONS_BY_YEAR, StatsBombSeason, WORLD_CUP_SEASONS

SILVER_BASE_PATH = Path("data/silver/world_cup")

# StatsBomb's lineup `positions` stints use these 23 canonical labels (plus an
# empty string for players who never got a position stint recorded, e.g. an
# unused substitute) — translated to the same Portuguese role vocabulary
# `webapp.player_positions.FORMATION_SLOTS`/`ROLE_LABELS` already bucket into
# macropositions and benchmark cohorts, so no new classification logic is
# needed downstream, just this one vocabulary translation.
_STATSBOMB_POSITION_TO_ROLE: dict[str, str] = {
    "Goalkeeper": "Goleiro",
    "Center Back": "Zagueiro",
    "Left Center Back": "Zagueiro",
    "Right Center Back": "Zagueiro",
    "Left Back": "Lateral esquerdo",
    "Right Back": "Lateral direito",
    "Left Wing Back": "Ala esquerdo",
    "Right Wing Back": "Ala direito",
    "Center Defensive Midfield": "Volante",
    "Left Defensive Midfield": "Volante",
    "Right Defensive Midfield": "Volante",
    "Center Midfield": "Meio-campista central",
    "Left Center Midfield": "Meio-campista central",
    "Right Center Midfield": "Meio-campista central",
    "Left Midfield": "Meia lateral esquerdo",
    "Right Midfield": "Meia lateral direito",
    "Center Attacking Midfield": "Meia ofensivo",
    "Left Attacking Midfield": "Meia ofensivo",
    "Right Attacking Midfield": "Meia ofensivo",
    "Left Wing": "Ponta esquerda",
    "Right Wing": "Ponta direita",
    "Center Forward": "Centroavante",
    "Left Center Forward": "Segundo atacante",
    "Right Center Forward": "Segundo atacante",
    # Only the 2018 lineups use this label (16 stints: Eriksen, De Bruyne, Gavranovic, Seferovic...); without
    # it those players had no role and fell out of position-based cohorts/labels (shown in English).
    "Secondary Striker": "Segundo atacante",
}


def _statsbomb_role_for(position: Any) -> str | None:
    return _STATSBOMB_POSITION_TO_ROLE.get(str(position or "").strip())


def _with_position_analytics(rows: list[dict[str, Any]], *, compute_radar: bool) -> list[dict[str, Any]]:
    """Shared by match_players (resolved_position only) and players_agg
    (resolved_position + benchmark_position + radar, edition-wide) — see the
    module docstring for why match scope stops short of benchmark/radar."""
    tagged = []
    for row in rows:
        role = _statsbomb_role_for(row.get("position"))
        tagged.append({
            **row,
            "primary_inferred_role": role,
            "role_confidence": "high" if role else None,
            "resolved_position": role,
        })
    if not compute_radar:
        return tagged

    cohort_rows = assign_benchmark_cohorts(tagged)
    # `build_reference_distribution` decides goalkeeper-vs-outfield per row via
    # `macroposition_for(row["position"])`, which only understands TheStatsAPI's
    # coarse G/D/M/F codes — StatsBomb's raw position labels ("Center Back",
    # "Right Wing"...) would silently misclassify almost every outfield role
    # as an attacker there (only "Goalkeeper" happens to match), so the
    # already-resolved Portuguese role stands in for "position" for this one
    # lookup; the row's real "position" (StatsBomb's own label) is untouched
    # everywhere else, including in the rows returned below.
    reference_rows = [
        {**row, "position": row.get("primary_inferred_role") or row.get("position")}
        for row in cohort_rows
    ]
    reference = build_reference_distribution(reference_rows)
    enriched = []
    for row in cohort_rows:
        macroposition = row.get("radar_profile_group") or radar_profile_group(row)
        analytics = calculate_player_radar(
            row,
            reference,
            macroposition,
            reference_key=row.get("benchmark_position"),
        )
        enriched.append({
            **row,
            "radar": analytics.get("radar", []),
            "radar_dimensions": analytics.get("dimensions", {}),
        })
    return enriched


# StatsBomb's 2023 Women's World Cup matches carry `home_team_group`/
# `away_team_group` as null for every row (columns exist, values don't) —
# unlike 2019/2022, which populate them. Sourced from rsssf.org/tablesw/
# wwc2023f.html (fetched and cross-checked against the full 64-match list
# during this build), not memory — real-world group draws aren't derivable
# from the match data itself.
_GROUP_FALLBACK: dict[int, dict[str, str]] = {
    # 2018 (men's, Russia): StatsBomb only fills the group on 6 of 48 group-stage rows. The eight
    # groups below were checked against the data itself — each is exactly one connected component
    # of the group-stage match graph (4 teams, all playing each other), and the few labels StatsBomb
    # does provide (Uruguay A, Brazil E, South Korea F) agree.
    2018: {
        "Russia": "A", "Saudi Arabia": "A", "Egypt": "A", "Uruguay": "A",
        "Portugal": "B", "Spain": "B", "Morocco": "B", "Iran": "B",
        "France": "C", "Australia": "C", "Peru": "C", "Denmark": "C",
        "Argentina": "D", "Iceland": "D", "Croatia": "D", "Nigeria": "D",
        "Brazil": "E", "Switzerland": "E", "Costa Rica": "E", "Serbia": "E",
        "Germany": "F", "Mexico": "F", "Sweden": "F", "South Korea": "F",
        "Belgium": "G", "Panama": "G", "Tunisia": "G", "England": "G",
        "Poland": "H", "Senegal": "H", "Colombia": "H", "Japan": "H",
    },
    2023: {
        "New Zealand": "A", "Norway": "A", "Philippines": "A", "Switzerland": "A",
        "Australia": "B", "Ireland": "B", "Nigeria": "B", "Canada": "B",
        "Spain": "C", "Costa Rica": "C", "Zambia": "C", "Japan": "C",
        "England": "D", "Haiti": "D", "Denmark": "D", "China": "D",
        "United States": "E", "Vietnam": "E", "Netherlands": "E", "Portugal": "E",
        "France": "F", "Jamaica": "F", "Brazil": "F", "Panama": "F",
        "Italy": "G", "Argentina": "G", "South Africa": "G", "Sweden": "G",
        "Germany": "H", "Morocco": "H", "South Korea": "H", "Colombia": "H",
    },
}


def _read_silver(edition_year: int, table: str) -> pd.DataFrame:
    path = SILVER_BASE_PATH / table / f"edition_year={edition_year}.parquet"
    return pd.read_parquet(path) if path.exists() else pd.DataFrame()


def _clean(value: Any) -> Any:
    """`pd.notna` guard for values pulled off a pandas row — plain truthiness is
    wrong here because a missing float column reads back as `float('nan')`,
    which is truthy in Python (only `0.0` is falsy), so `x or y` silently
    keeps the NaN instead of falling through to `y`.
    """
    return value if pd.notna(value) else None


def _accuracy(numerator: Any, denominator: Any) -> float | None:
    """Percentage, `None` when there's no attempt to divide by — same
    pattern `pass_accuracy` already uses inline in `build_players_agg_rows`,
    factored out here since `pressured_pass_accuracy`/`long_pass_accuracy`
    need the identical computation at both match and edition scope."""
    if not denominator:
        return None
    return round(float(numerator or 0) / float(denominator) * 100, 1)


def _group_name(edition_year: int, team_name: Any, raw_group: Any) -> Any:
    raw_group = _clean(raw_group)
    if raw_group:
        return raw_group
    fallback = _GROUP_FALLBACK.get(edition_year)
    if not fallback or not team_name:
        return None
    # Team names arrive already stripped of the " Women's"/" W" suffix by
    # silver.py's `_clean_team_name` by the time they reach here.
    return fallback.get(str(team_name).strip())


def _parse_clock(value: Any) -> float | None:
    if value is None:
        return None
    try:
        minutes, seconds = str(value).split(":")[:2]
        return int(minutes) + int(seconds) / 60
    except (ValueError, AttributeError):
        return None


def _minutes_from_positions(positions: Any, match_end_minute: float) -> tuple[float, str | None]:
    """Minutes on the pitch from a lineup's position stints (`from`/`to` match-clock strings).

    Stints must run forward: in matches that went to a penalty shootout StatsBomb re-lists the
    positions with the clock going BACKWARDS (Messi in the 2022 final: 00:00-112:50, 112:50-66:21,
    then 66:21-open). Summing the open one to the end of the match gave 212 minutes in a single game.
    A stint that ends before it starts, or starts before the previous one ended, is such an artefact:
    it is ignored — but if it was left open ("still on the pitch"), the player did finish the match,
    so the time from the last valid stint's end to the final whistle is credited."""
    if positions is None or len(positions) == 0:
        return 0.0, None
    total = 0.0
    cursor = 0.0  # end of the last valid stint
    first_position = None
    finished_on_pitch = False
    for stint in positions:
        if first_position is None:
            first_position = stint.get("position")
        start = _parse_clock(stint.get("from"))
        end = _parse_clock(stint.get("to"))
        if start is None:
            continue
        in_order = start >= cursor - 1.0  # a position change starts where the previous stint ended
        if end is None:
            if in_order:
                if match_end_minute > start:
                    total += match_end_minute - start
                    cursor = match_end_minute
            else:
                finished_on_pitch = True
            continue
        if end > start and in_order:
            total += end - start
            cursor = end
    if finished_on_pitch and match_end_minute > cursor:
        total += match_end_minute - cursor
    return round(total, 1), first_position


def _is_starter(positions: Any) -> bool | None:
    """Whether the player's first lineup stint began with StatsBomb's own
    `start_reason == "Starting XI"` (vs. e.g. "Substitution - On
    (Tactical)") — same raw field `_minutes_from_positions` already reads
    the first stint's `position` from, just a different key on it. `None`
    (not `False`) when there's no positions data at all — a real StatsBomb
    data gap for some players (confirmed on real 2022 data), same edge
    case `_minutes_from_positions` already returns 0.0/`None` for, not
    something to paper over as "didn't start"."""
    if positions is None or len(positions) == 0:
        return None
    return positions[0].get("start_reason") == "Starting XI"


def _finished_match(positions: Any) -> bool | None:
    """Whether the player's LAST lineup stint has no `to` — StatsBomb marks
    a stint still active at the final whistle this way, so `to is None`
    means they were on the pitch at the end, not subbed/sent off before
    it. Paired with `is_starter`, lets the frontend build a "final XI"
    that swaps a substituted-off starter for whoever replaced them,
    landing on (up to) 11 per team — unlike `is_starter` alone (always the
    original 11, ignoring what happened after) or a raw top-N-by-volume
    cutoff (can include anyone who touched the ball, no size guarantee).
    Same `None`-for-no-positions-data caveat as `_is_starter`."""
    if positions is None or len(positions) == 0:
        return None
    return positions[-1].get("to") is None


# StatsBomb `period` 5 is the penalty shootout. It is NOT part of the match: its
# kicks are not goals/shots/xG, they don't extend the minutes played, and the
# match score (`home_score`/`away_score`) already excludes them. They are kept
# only as `gold.match_shots` rows (flagged by payload.period == 5) so the
# penalty diagram can draw them, and summarised into penalty_*_score/winner.
SHOOTOUT_PERIOD = 5
_EXTRA_TIME_PERIODS = (3, 4)


def _split_shootout(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(match play, shootout) halves of a silver events/shots frame."""
    if frame.empty or "period" not in frame.columns:
        return frame, frame.iloc[0:0]
    in_shootout = pd.to_numeric(frame["period"], errors="coerce").eq(SHOOTOUT_PERIOD)
    return frame[~in_shootout], frame[in_shootout]


def _shootout_goals(shootout_shots: pd.DataFrame) -> dict[tuple[str, str], int]:
    """Goals scored per (match_id, team_id) in the shootout. A team that took
    kicks but scored none still gets an explicit 0, so "a shootout happened"
    is distinguishable from "no shootout" (key absent)."""
    goals: dict[tuple[str, str], int] = {}
    for _, shot in shootout_shots.iterrows():
        key = _team_key(shot.get("match_id"), shot.get("team_id"))
        if key is None:
            continue
        goals[key] = goals.get(key, 0) + (1 if bool(shot.get("is_goal")) else 0)
    return goals


def _extra_time_match_ids(events: pd.DataFrame) -> set[str]:
    """Matches that had extra time (any event in period 3 or 4)."""
    if events.empty or "period" not in events.columns:
        return set()
    period = pd.to_numeric(events["period"], errors="coerce")
    played = events[period.isin(_EXTRA_TIME_PERIODS)]["match_id"].dropna().unique()
    return {str(int(match_id)) for match_id in played}


def _match_end_minutes(events: pd.DataFrame) -> dict[str, float]:
    if events.empty or "minute" not in events.columns:
        return {}
    grouped = events.groupby("match_id")["minute"].max()
    return {str(match_id): float(minute) + 1 for match_id, minute in grouped.items()}


def _match_context(edition_year: int, matches: pd.DataFrame) -> dict[str, dict[str, Any]]:
    context: dict[str, dict[str, Any]] = {}
    for _, row in matches.iterrows():
        match_id = str(row.get("match_id"))
        group_name = _group_name(
            edition_year, row.get("home_team"), row.get("home_team_group")
        ) or _group_name(edition_year, row.get("away_team"), row.get("away_team_group"))
        context[match_id] = {
            "stage": row.get("competition_stage"),
            "group_name": group_name,
            "home_team_id": str(row["home_team_id"]) if pd.notna(row.get("home_team_id")) else None,
            "away_team_id": str(row["away_team_id"]) if pd.notna(row.get("away_team_id")) else None,
            "home_team_name": row.get("home_team"),
            "away_team_name": row.get("away_team"),
        }
    return context


def _team_id_for(context: dict[str, Any], team_name: Any) -> str | None:
    if team_name == context.get("home_team_name"):
        return context.get("home_team_id")
    if team_name == context.get("away_team_name"):
        return context.get("away_team_id")
    return None


def _player_key(match_id: Any, player_id: Any) -> tuple[str, str] | None:
    # `player_id` reads back as float64 from events/shots (some rows have no
    # player, e.g. tactical events — enough NaNs in the column to promote the
    # whole dtype), but as int64 from lineups (always present there). Left
    # unnormalized, `str(player_id)` produces "15623.0" on one side and
    # "15623" on the other — every key lookup would silently miss, zeroing
    # out every per-90 metric for every player.
    if pd.isna(player_id) or pd.isna(match_id):
        return None
    return (str(int(match_id)), str(int(player_id)))


def _team_key(match_id: Any, team_id: Any) -> tuple[str, str] | None:
    # Same dtype-drift reasoning as `_player_key`: `team_id` reads back as
    # float64 from events (tactical/no-team rows promote the column) but is
    # always present as int64 on `matches`' home_team_id/away_team_id — keys
    # built here must normalize the same way so the two sides ever match.
    if pd.isna(team_id) or pd.isna(match_id):
        return None
    return (str(int(match_id)), str(int(team_id)))


def _grouped_team_event_counts(events: pd.DataFrame, mask: "pd.Series[bool]") -> dict[tuple[str, str], int]:
    """Counts of events[mask], one count per (match_id, team_id) — the
    team-level counterpart to `_grouped_event_counts`, used for match-level
    pressing metrics (high turnovers, passes under pressure, PPDA) that
    belong on `gold.matches`' home_*/away_* columns, not on a per-player row."""
    if events.empty:
        return {}
    subset = events[mask]
    if subset.empty:
        return {}
    counts: dict[tuple[str, str], int] = {}
    for _, row in subset.iterrows():
        key = _team_key(row.get("match_id"), row.get("team_id"))
        if key is None:
            continue
        counts[key] = counts.get(key, 0) + 1
    return counts


def _team_pressing_aggregates(events: pd.DataFrame) -> dict[str, dict[tuple[str, str], int]]:
    """Per-(match_id, team_id) counts feeding `gold.matches`' home_*/away_*
    pressing columns. StatsBomb's `location` x is recorded from the acting
    team's own attacking direction (x=120 is always the goal that team is
    attacking, for both halves) — so these fixed thresholds apply uniformly
    to whichever team performed the event, home or away, no period-based
    flip needed (that's only for combined visual pitch rendering, a frontend
    concern).

    - `high_turnovers`: defensive-type event (`Interception`, `Duel`,
      `Block`, `Ball Recovery`) with `x &gt;= 80` — same threshold and event
      set as the reference implementation this mirrors.
    - `passes_under_pressure_total`/`_completed`: `Pass` events with
      `under_pressure` truthy; completed = `pass_outcome` null.
    - `defensive_actions_zone48`: defensive-type event (adds `Pressure` to
      the set above) with `x &gt;= 48` — PPDA's presser-side denominator.
    - `completed_passes_zone72`: completed `Pass` with `x &lt;= 72` — PPDA's
      numerator is the *opponent's* count of this, cross-referenced by
      caller (a team's pressing intensity is measured by how few passes it
      lets the opponent complete in its own defensive two-thirds).
    """
    if events.empty or "event_type" not in events.columns:
        return {}
    event_type = events["event_type"].astype(str)
    x = pd.to_numeric(events.get("x"), errors="coerce")
    high_turnover_types = event_type.isin({"Interception", "Duel", "Block", "Ball Recovery"})
    defensive_zone48_types = event_type.isin({"Interception", "Duel", "Block", "Ball Recovery", "Pressure"})
    is_pass = event_type.eq("Pass")
    under_pressure = events.get("under_pressure", pd.Series(False, index=events.index)).fillna(False).astype(bool)
    pass_completed = events.get("pass_outcome").isna() if "pass_outcome" in events.columns else pd.Series(True, index=events.index)

    return {
        "high_turnovers": _grouped_team_event_counts(events, high_turnover_types & x.ge(80)),
        "passes_under_pressure_total": _grouped_team_event_counts(events, is_pass & under_pressure),
        "passes_under_pressure_completed": _grouped_team_event_counts(events, is_pass & under_pressure & pass_completed),
        "defensive_actions_zone48": _grouped_team_event_counts(events, defensive_zone48_types & x.ge(48)),
        "completed_passes_zone72": _grouped_team_event_counts(events, is_pass & pass_completed & x.le(72)),
    }


def _grouped_event_counts(events: pd.DataFrame, mask: "pd.Series[bool]") -> dict[tuple[str, str], int]:
    """Counts of events[mask], one count per (match_id, player_id) — same key
    shape as goals_by_key/shots_by_key/assists_by_key below, so every per-90
    metric merges into build_match_player_rows the same way."""
    if events.empty:
        return {}
    subset = events[mask]
    if subset.empty:
        return {}
    counts: dict[tuple[str, str], int] = {}
    for _, row in subset.iterrows():
        key = _player_key(row.get("match_id"), row.get("player_id"))
        if key is None:
            continue
        counts[key] = counts.get(key, 0) + 1
    return counts


def _grouped_event_sum(events: pd.DataFrame, mask: "pd.Series[bool]", values: "pd.Series[float]") -> dict[tuple[str, str], float]:
    """Sum of `values[mask]`, one total per (match_id, player_id) — the
    summing counterpart to `_grouped_event_counts`, used for distance-based
    metrics (progressive_distance) rather than simple counts."""
    if events.empty:
        return {}
    subset_mask = mask & values.notna()
    if not subset_mask.any():
        return {}
    sums: dict[tuple[str, str], float] = {}
    for idx in events.index[subset_mask]:
        key = _player_key(events.at[idx, "match_id"], events.at[idx, "player_id"])
        if key is None:
            continue
        sums[key] = sums.get(key, 0.0) + float(values.at[idx])
    return sums


def _progressive_flag(x: "pd.Series[float]", end_x: "pd.Series[float]") -> "pd.Series[bool]":
    """A pass/carry counts as progressive if it gains >=10 pitch units toward
    goal or crosses into the final third — same formula the reference
    Aula_Cbf dashboard uses (`_is_progressive_pass`/`_is_progressive_carry`),
    shared with `build_match_event_rows`."""
    gain = end_x - x
    enters_final_third = x.lt(80) & end_x.ge(80)
    return (gain.ge(10) | enters_final_third).fillna(False)


def _string_contains(series: "pd.Series[Any]", *needles: str) -> "pd.Series[bool]":
    lowered = series.astype(str).str.lower()
    result = pd.Series(False, index=series.index)
    for needle in needles:
        result = result | lowered.str.contains(needle.lower(), na=False)
    return result


def _event_per90_aggregates(events: pd.DataFrame) -> dict[str, dict[tuple[str, str], int]]:
    """Per-(match_id, player_id) counts for every metric build_match_player_rows
    adds beyond goals/assists/shots/xg — passing, duels, dribbles, defensive
    actions, pressing, goalkeeping. Reads the columns silver.py's
    build_silver_events started carrying through for exactly this purpose.

    Best-effort readings of StatsBomb's own event taxonomy, not official stats
    (same "editorial reading" caveat this app already applies to xG/percentiles):
    - `duels_won` matches on `duel_type == "Tackle"` with `duel_outcome`
      containing "won" or "success" (StatsBomb's outcome strings for a won
      tackle vary: "Won", "Success In Play", "Success Out"). Deliberately
      excludes `duel_type == "Aerial Lost"` (StatsBomb's own label for "this
      was an aerial duel", regardless of who actually won it) — confirmed
      empirically against real 2022 data that `duel_outcome` is NEVER
      populated for that duel_type (100% NaN), so an aerial win/loss split
      isn't computable from this field at all; a would-be `aerial_won` metric
      was attempted and dropped for this reason, not deferred by choice.
    - `recoveries` excludes recoveries flagged `ball_recovery_recovery_failure`
      (StatsBomb's own flag for "the recovery attempt failed").
    - `saves` matches `goalkeeper_type` containing "saved".
    - `progressive_passes`/`progressive_carries`/`progressive_distance`
      (phase B/D of the StatsBomb parity redesign): a pass or carry counts as
      progressive if it gains >=10 pitch units toward goal or crosses into
      the final third (`_progressive_flag`) — needs `pass_end_x`/
      `carry_end_x` from silver.py's phase B extraction. `progressive_distance`
      sums the forward gain across both progressive passes and carries
      combined (matches `OUTFIELD_RADAR_CONFIG`'s "Progressão" dimension,
      which expects one combined field, not separate pass/carry totals).
    - `pressured_passes`/`pressured_passes_completed`: `Pass` events with
      `under_pressure` truthy; completed = no `pass_outcome`. Feeds
      `pressured_pass_accuracy` (computed by the caller) and matches
      `player_analytics.VOLUME_DENOMINATORS`'s existing (previously always-
      empty, for every source) `pressured_passes` denominator.
    - `total_long_balls`/`accurate_long_balls`: `Pass` events with
      `pass_length >= 30` (same threshold the reference Aula_Cbf dashboard
      uses for "long pass"); completed = no `pass_outcome`. Named to match
      TheStatsAPI's own existing (but, for StatsBomb, never-before-populated)
      `total_long_balls`/`accurate_long_balls`/`long_pass_accuracy` fields.
    Deferred (not attempted here — too ambiguous or need more silver work to
    do properly): `big_chances_created`, `final_third_pressures`,
    `formation`, `pressures_faced` (would need matching a *different*
    player's Pressure events to whoever had the ball at that moment — no
    reliable timing-proximity join built), `aerial_won` (see above — not
    just deferred, confirmed not derivable). `xa` is NOT computed here — it
    joins `events`/`shots` directly in `build_match_player_rows` (needs the
    assisted shot's own xG, not just an event count/flag), not a fit for
    this function's per-(match,player) counting/summing shape.
    """
    if events.empty or "event_type" not in events.columns:
        return {}
    event_type = events["event_type"].astype(str)

    aggregates: dict[str, dict[tuple[str, str], int]] = {}
    aggregates["passes"] = _grouped_event_counts(events, event_type.eq("Pass"))
    if "pass_outcome" in events.columns:
        aggregates["accurate_passes"] = _grouped_event_counts(
            events, event_type.eq("Pass") & events["pass_outcome"].isna()
        )
    if "pass_shot_assist" in events.columns:
        aggregates["key_passes"] = _grouped_event_counts(
            events, event_type.eq("Pass") & events["pass_shot_assist"].fillna(False).astype(bool)
        )
    if "duel_outcome" in events.columns and "duel_type" in events.columns:
        tackle_mask = event_type.eq("Duel") & events["duel_type"].astype(str).eq("Tackle")
        aggregates["duels_won"] = _grouped_event_counts(
            events, tackle_mask & _string_contains(events["duel_outcome"], "won", "success")
        )
    if "dribble_outcome" in events.columns:
        aggregates["successful_dribbles"] = _grouped_event_counts(
            events, event_type.eq("Dribble") & events["dribble_outcome"].astype(str).eq("Complete")
        )
    aggregates["tackles"] = _grouped_event_counts(events, event_type.eq("Duel") & events.get("duel_type", pd.Series(dtype=object)).astype(str).eq("Tackle"))
    aggregates["interceptions"] = _grouped_event_counts(events, event_type.eq("Interception"))
    aggregates["clearances"] = _grouped_event_counts(events, event_type.eq("Clearance"))
    if "ball_recovery_recovery_failure" in events.columns:
        aggregates["recoveries"] = _grouped_event_counts(
            events,
            event_type.eq("Ball Recovery") & ~events["ball_recovery_recovery_failure"].fillna(False).astype(bool),
        )
    if "goalkeeper_type" in events.columns:
        aggregates["saves"] = _grouped_event_counts(
            events, event_type.eq("Goal Keeper") & _string_contains(events["goalkeeper_type"], "saved")
        )
    if "pass_end_x" in events.columns or "carry_end_x" in events.columns:
        x = pd.to_numeric(events.get("x"), errors="coerce")
        is_pass = event_type.eq("Pass")
        is_carry = event_type.eq("Carry")
        end_x = pd.Series(float("nan"), index=events.index)
        if "pass_end_x" in events.columns:
            end_x = end_x.mask(is_pass, pd.to_numeric(events["pass_end_x"], errors="coerce"))
        if "carry_end_x" in events.columns:
            end_x = end_x.mask(is_carry, pd.to_numeric(events["carry_end_x"], errors="coerce"))
        progressive = (is_pass | is_carry) & _progressive_flag(x, end_x)
        aggregates["progressive_passes"] = _grouped_event_counts(events, progressive & is_pass)
        aggregates["progressive_carries"] = _grouped_event_counts(events, progressive & is_carry)
        aggregates["progressive_distance"] = _grouped_event_sum(events, progressive, (end_x - x).clip(lower=0))
    if "under_pressure" in events.columns and "pass_outcome" in events.columns:
        pressured_pass = event_type.eq("Pass") & events["under_pressure"].fillna(False).astype(bool)
        aggregates["pressured_passes"] = _grouped_event_counts(events, pressured_pass)
        aggregates["pressured_passes_completed"] = _grouped_event_counts(
            events, pressured_pass & events["pass_outcome"].isna()
        )
    if "pass_length" in events.columns and "pass_outcome" in events.columns:
        long_pass = event_type.eq("Pass") & pd.to_numeric(events["pass_length"], errors="coerce").ge(30)
        aggregates["total_long_balls"] = _grouped_event_counts(events, long_pass)
        aggregates["accurate_long_balls"] = _grouped_event_counts(events, long_pass & events["pass_outcome"].isna())
    aggregates["pressures"] = _grouped_event_counts(events, event_type.eq("Pressure"))
    if "counterpress" in events.columns:
        aggregates["counterpressures"] = _grouped_event_counts(
            events, events["counterpress"].fillna(False).astype(bool)
        )
    return aggregates


def build_match_rows(
    edition_year: int,
    matches: pd.DataFrame,
    events: pd.DataFrame,
    shots: pd.DataFrame,
    *,
    shootout_goals: dict[tuple[str, str], int] | None = None,
    extra_time_matches: set[str] | None = None,
) -> list[dict[str, Any]]:
    """`events`/`shots` are the MATCH-PLAY frames (shootout already removed, see
    `_split_shootout`); the shootout only enters through `shootout_goals`."""
    if matches.empty:
        return []
    shootout_goals = shootout_goals or {}
    extra_time_matches = extra_time_matches or set()

    shot_agg = pd.DataFrame()
    if not shots.empty:
        shot_agg = shots.groupby(["match_id", "team_id"]).agg(
            xg=("statsbomb_xg", "sum"),
            shots=("shot_id", "count"),
        ).reset_index()

    def _team_shot_stats(match_id: Any, team_id: Any) -> tuple[float | None, int | None]:
        if shot_agg.empty or team_id is None:
            return None, None
        selected = shot_agg[
            (shot_agg["match_id"] == match_id) & (shot_agg["team_id"].astype(str) == str(team_id))
        ]
        if selected.empty:
            return None, None
        row = selected.iloc[0]
        return number(row.get("xg")), number(row.get("shots"))

    pressing = _team_pressing_aggregates(events)

    def _pressing_count(metric: str, match_id: Any, team_id: Any) -> int:
        key = _team_key(match_id, team_id)
        if key is None:
            return 0
        return pressing.get(metric, {}).get(key, 0)

    rows = []
    for _, match in matches.iterrows():
        match_id = match.get("match_id")
        home_score = number(match.get("home_score"))
        away_score = number(match.get("away_score"))
        winner_name = None
        decided_by = None
        penalty_home_score = None
        penalty_away_score = None
        if home_score is not None and away_score is not None:
            if home_score != away_score:
                winner_name = match.get("home_team") if home_score > away_score else match.get("away_team")
                is_extra_time = pd.notna(match_id) and str(int(match_id)) in extra_time_matches
                decided_by = "extra_time" if is_extra_time else "regulation"
            else:
                # Level after (extra) time: a shootout decides it, if there was one.
                home_pens = shootout_goals.get(_team_key(match_id, match.get("home_team_id")))
                away_pens = shootout_goals.get(_team_key(match_id, match.get("away_team_id")))
                if home_pens is not None or away_pens is not None:
                    penalty_home_score = int(home_pens or 0)
                    penalty_away_score = int(away_pens or 0)
                    if penalty_home_score != penalty_away_score:
                        winner_name = (
                            match.get("home_team") if penalty_home_score > penalty_away_score else match.get("away_team")
                        )
                        decided_by = "penalties"

        home_xg, home_shots = _team_shot_stats(match_id, match.get("home_team_id"))
        away_xg, away_shots = _team_shot_stats(match_id, match.get("away_team_id"))

        home_team_id_raw = match.get("home_team_id")
        away_team_id_raw = match.get("away_team_id")
        home_defensive_zone48 = _pressing_count("defensive_actions_zone48", match_id, home_team_id_raw)
        away_defensive_zone48 = _pressing_count("defensive_actions_zone48", match_id, away_team_id_raw)
        home_completed_zone72 = _pressing_count("completed_passes_zone72", match_id, home_team_id_raw)
        away_completed_zone72 = _pressing_count("completed_passes_zone72", match_id, away_team_id_raw)
        # PPDA (passes allowed per defensive action): a team's own pressing
        # intensity is measured by how few passes it *lets the opponent*
        # complete in its own defensive two-thirds — so home's PPDA divides
        # away's completed-zone72 passes by home's own defensive actions.
        home_ppda = round(away_completed_zone72 / home_defensive_zone48, 2) if home_defensive_zone48 else None
        away_ppda = round(home_completed_zone72 / away_defensive_zone48, 2) if away_defensive_zone48 else None

        group_name = _group_name(
            edition_year, match.get("home_team"), match.get("home_team_group")
        ) or _group_name(edition_year, match.get("away_team"), match.get("away_team_group"))
        kits = kits_for(
            edition_year,
            match.get("competition_stage"),
            group_name,
            match.get("home_team"),
            match.get("away_team"),
        )
        match_date = match.get("match_date")
        kick_off = match.get("kick_off")
        match_datetime = f"{match_date}T{kick_off}" if match_date and kick_off else match_date

        rows.append(
            {
                "edition_year": edition_year,
                "match_id": str(match_id),
                "match_date": match_datetime,
                "stage": match.get("competition_stage"),
                "group_name": group_name,
                "status": "finished",
                "venue_name": match.get("stadium"),
                "venue_city": None,
                "referee": match.get("referee"),
                "home_team_id": str(match["home_team_id"]) if pd.notna(match.get("home_team_id")) else None,
                "home_team_name": match.get("home_team"),
                "away_team_id": str(match["away_team_id"]) if pd.notna(match.get("away_team_id")) else None,
                "away_team_name": match.get("away_team"),
                "home_score": home_score,
                "away_score": away_score,
                "penalty_home_score": penalty_home_score,
                "penalty_away_score": penalty_away_score,
                "winner_name": winner_name,
                "decided_by": decided_by,
                "home_xg": home_xg,
                "away_xg": away_xg,
                "home_shots": home_shots,
                "away_shots": away_shots,
                "home_high_turnovers": _pressing_count("high_turnovers", match_id, home_team_id_raw),
                "away_high_turnovers": _pressing_count("high_turnovers", match_id, away_team_id_raw),
                "home_passes_under_pressure": _pressing_count("passes_under_pressure_total", match_id, home_team_id_raw),
                "away_passes_under_pressure": _pressing_count("passes_under_pressure_total", match_id, away_team_id_raw),
                "home_passes_under_pressure_completed": _pressing_count(
                    "passes_under_pressure_completed", match_id, home_team_id_raw
                ),
                "away_passes_under_pressure_completed": _pressing_count(
                    "passes_under_pressure_completed", match_id, away_team_id_raw
                ),
                "home_ppda": home_ppda,
                "away_ppda": away_ppda,
                "detail": {
                    "home_kit": (kits or {}).get(match.get("home_team")),
                    "away_kit": (kits or {}).get(match.get("away_team")),
                    "stadium_country": match.get("stadium_country_name"),
                    "source": "statsbomb",
                },
            }
        )
    return rows


def build_match_player_rows(
    edition_year: int,
    matches: pd.DataFrame,
    lineups: pd.DataFrame,
    events: pd.DataFrame,
    shots: pd.DataFrame,
) -> list[dict[str, Any]]:
    if lineups.empty:
        return []

    context = _match_context(edition_year, matches)
    match_end = _match_end_minutes(events)

    # `_player_key` (module-level) normalizes match_id/player_id dtype drift
    # between shots/events (float64, NaN-promoted) and lineups (int64) — see
    # its docstring. Without it every key lookup below would silently miss,
    # zeroing out goals/assists/shots/xg and every per-90 metric.
    per90 = _event_per90_aggregates(events)

    goals_by_key: dict[tuple[str, str], int] = {}
    shots_by_key: dict[tuple[str, str], int] = {}
    xg_by_key: dict[tuple[str, str], float] = {}
    if not shots.empty:
        grouped = shots.groupby(["match_id", "player_id"]).agg(
            goals=("is_goal", "sum"),
            shots=("shot_id", "count"),
            xg=("statsbomb_xg", "sum"),
        ).reset_index()
        for _, row in grouped.iterrows():
            key = _player_key(row["match_id"], row["player_id"])
            if key is None:
                continue
            goals_by_key[key] = int(row["goals"])
            shots_by_key[key] = int(row["shots"])
            xg_by_key[key] = float(row["xg"]) if pd.notna(row["xg"]) else 0.0

    assists_by_key: dict[tuple[str, str], int] = {}
    if not events.empty and "pass_goal_assist" in events.columns:
        assist_events = events[events["pass_goal_assist"].fillna(False).astype(bool)]
        for _, row in assist_events.iterrows():
            key = _player_key(row["match_id"], row.get("player_id"))
            if key is None:
                continue
            assists_by_key[key] = assists_by_key.get(key, 0) + 1

    # xA = the xG of the shot a pass_shot_assist pass set up (joined via
    # pass_assisted_shot_id -> shots.shot_id, both StatsBomb's own event
    # "id") — confirmed derivable against real 2022 data, previously
    # documented as impossible/deferred. StatsBomb parity redesign phase E1.
    xa_by_key: dict[tuple[str, str], float] = {}
    if not shots.empty and not events.empty and "pass_assisted_shot_id" in events.columns:
        shot_xg_by_id = shots.set_index("shot_id")["statsbomb_xg"].to_dict()
        assist_shot_events = events[
            events.get("pass_shot_assist", pd.Series(dtype=object)).fillna(False).astype(bool)
            & events["pass_assisted_shot_id"].notna()
        ]
        for _, row in assist_shot_events.iterrows():
            key = _player_key(row["match_id"], row.get("player_id"))
            if key is None:
                continue
            shot_xg = shot_xg_by_id.get(row["pass_assisted_shot_id"])
            if shot_xg is None or pd.isna(shot_xg):
                continue
            xa_by_key[key] = xa_by_key.get(key, 0.0) + float(shot_xg)

    rows = []
    for _, lineup in lineups.iterrows():
        match_id = str(lineup.get("match_id"))
        player_id = lineup.get("player_id")
        if pd.isna(player_id):
            continue
        player_id = str(int(player_id))
        ctx = context.get(match_id, {})
        team_id = _team_id_for(ctx, lineup.get("team_name"))
        end_minute = match_end.get(match_id, 90.0)
        minutes_played, position = _minutes_from_positions(lineup.get("positions"), end_minute)
        key = (match_id, player_id)

        rows.append(
            {
                "edition_year": edition_year,
                "match_id": match_id,
                "player_id": player_id,
                "team_id": team_id,
                "team_name": lineup.get("team_name"),
                "player_name": lineup.get("player_name"),
                "position": position,
                "resolved_position": None,
                "benchmark_position": None,
                "scope": "match",
                "is_starter": _is_starter(lineup.get("positions")),
                "finished_match": _finished_match(lineup.get("positions")),
                "minutes_played": minutes_played,
                "goals": goals_by_key.get(key, 0),
                "assists": assists_by_key.get(key, 0),
                "xg": round(xg_by_key.get(key, 0.0), 3),
                "xa": round(xa_by_key.get(key, 0.0), 3),
                "shots": shots_by_key.get(key, 0),
                "passes": per90.get("passes", {}).get(key, 0),
                "accurate_passes": per90.get("accurate_passes", {}).get(key, 0),
                "key_passes": per90.get("key_passes", {}).get(key, 0),
                "duels_won": per90.get("duels_won", {}).get(key, 0),
                "successful_dribbles": per90.get("successful_dribbles", {}).get(key, 0),
                "tackles": per90.get("tackles", {}).get(key, 0),
                "interceptions": per90.get("interceptions", {}).get(key, 0),
                "clearances": per90.get("clearances", {}).get(key, 0),
                "recoveries": per90.get("recoveries", {}).get(key, 0),
                "saves": per90.get("saves", {}).get(key, 0),
                "pressures": per90.get("pressures", {}).get(key, 0),
                "counterpressures": per90.get("counterpressures", {}).get(key, 0),
                "progressive_passes": per90.get("progressive_passes", {}).get(key, 0),
                "progressive_carries": per90.get("progressive_carries", {}).get(key, 0),
                "progressive_distance": round(per90.get("progressive_distance", {}).get(key, 0.0), 1),
                "pressured_passes": per90.get("pressured_passes", {}).get(key, 0),
                "pressured_passes_completed": per90.get("pressured_passes_completed", {}).get(key, 0),
                "pressured_pass_accuracy": _accuracy(
                    per90.get("pressured_passes_completed", {}).get(key, 0),
                    per90.get("pressured_passes", {}).get(key, 0),
                ),
                "total_long_balls": per90.get("total_long_balls", {}).get(key, 0),
                "accurate_long_balls": per90.get("accurate_long_balls", {}).get(key, 0),
                "long_pass_accuracy": _accuracy(
                    per90.get("accurate_long_balls", {}).get(key, 0),
                    per90.get("total_long_balls", {}).get(key, 0),
                ),
                "rating": None,
                "impact_score": None,
                "stats": {
                    "jersey_number": number(lineup.get("jersey_number")),
                    "player_nickname": lineup.get("player_nickname"),
                },
            }
        )
    return _with_position_analytics(rows, compute_radar=False)


def build_match_shot_rows(edition_year: int, shots: pd.DataFrame) -> list[dict[str, Any]]:
    if shots.empty:
        return []
    rows = []
    for _, shot in shots.iterrows():
        rows.append(
            {
                "edition_year": edition_year,
                "match_id": str(shot.get("match_id")),
                "shot_id": str(shot.get("shot_id")),
                "team_id": str(shot["team_id"]) if pd.notna(shot.get("team_id")) else None,
                "team_name": shot.get("team_name"),
                "player_id": str(int(shot["player_id"])) if pd.notna(shot.get("player_id")) else None,
                "player_name": shot.get("player_name"),
                "minute": number(shot.get("minute")),
                "x": number(shot.get("x")),
                "y": number(shot.get("y")),
                "xg": number(shot.get("statsbomb_xg")),
                "body_part": shot.get("body_part"),
                "shot_type": shot.get("shot_type"),
                "shot_outcome": shot.get("shot_outcome"),
                "is_goal": bool(shot.get("is_goal")),
                "is_on_target": bool(shot.get("is_on_target")),
                "is_penalty": bool(shot.get("is_penalty")),
                # Goal-mouth placement (y/height) — only meaningful for shots
                # that reached the goal line (see silver.py's build_silver_shots
                # docstring); rides in `payload` rather than a new column,
                # same precedent as `has_360`. Feeds the penalty diagram
                # (StatsBomb parity redesign) — `is_penalty` already covers
                # both in-game and shootout kicks, StatsBomb tags both as
                # shot_type=="Penalty".
                "payload": {
                    "has_360": bool(shot.get("has_360")),
                    "shot_end_y": number(shot.get("shot_end_y")),
                    "shot_end_z": number(shot.get("shot_end_z")),
                    # Half (1/2/3=extra time/4-5=penalty shootout) — rides
                    # unprocessed through silver as a raw StatsBomb passthrough
                    # column, added here (not a new top-level column, same
                    # precedent as shot_end_y/z) so "Visão geral" can split
                    # shot-derived stats (xG, shots, shots on target) by
                    # period (StatsBomb parity redesign, phase E3).
                    "period": number(shot.get("period")),
                },
            }
        )
    return rows


# "Own Goal Against" is not an action: it rides along only so the match hero can list own goals next to the
# score (webapp strips it from the action feed). Shots already have gold.match_shots, but an own goal is no shot.
_MATCH_EVENT_TYPES = (
    "Pass", "Carry", "Pressure", "Ball Recovery", "Duel", "Interception", "Block", "Clearance", "Own Goal Against",
)


def build_match_event_rows(edition_year: int, events: pd.DataFrame) -> list[dict[str, Any]]:
    """One row per "interesting" event (pass/carry/pressure/duel/
    interception/recovery/block/clearance) — the event-level granularity
    gold.match_players/players_agg (per-match/per-edition aggregates) don't
    carry, needed for a real pass map, per-player action map, and the
    momentum chart's pressing/progression series (StatsBomb parity redesign,
    phase C). Shots already have their own gold.match_shots table, not
    duplicated here.

    `completed` means something different per event_type — `pass_outcome`
    null for a Pass, a won Duel/Interception (`_string_contains` on the
    outcome text, same "won"/"success" match as `_event_per90_aggregates`),
    a Ball Recovery that didn't fail, or simple event presence for
    Carry/Block/Clearance (StatsBomb doesn't tag those with any outcome at
    all) — same best-effort "editorial reading" already applied to every
    other StatsBomb-derived metric in this pipeline. `progressive` (Pass/
    Carry only) mirrors the reference Aula_Cbf dashboard's own formula:
    gains >=10 pitch units toward goal, or carries the ball into the final
    third.
    """
    if events.empty or "event_type" not in events.columns:
        return []
    subset = events[events["event_type"].isin(_MATCH_EVENT_TYPES)].copy()
    if subset.empty:
        return []

    subset["x"] = pd.to_numeric(subset.get("x"), errors="coerce")
    subset["y"] = pd.to_numeric(subset.get("y"), errors="coerce")
    is_pass = subset["event_type"].eq("Pass")
    is_carry = subset["event_type"].eq("Carry")

    end_x = pd.Series(float("nan"), index=subset.index)
    end_y = pd.Series(float("nan"), index=subset.index)
    if "pass_end_x" in subset.columns:
        end_x = end_x.mask(is_pass, pd.to_numeric(subset["pass_end_x"], errors="coerce"))
        end_y = end_y.mask(is_pass, pd.to_numeric(subset["pass_end_y"], errors="coerce"))
    if "carry_end_x" in subset.columns:
        end_x = end_x.mask(is_carry, pd.to_numeric(subset["carry_end_x"], errors="coerce"))
        end_y = end_y.mask(is_carry, pd.to_numeric(subset["carry_end_y"], errors="coerce"))
    subset["end_x"] = end_x
    subset["end_y"] = end_y

    completed = pd.Series(float("nan"), index=subset.index, dtype=object)
    if "pass_outcome" in subset.columns:
        completed = completed.mask(is_pass, subset["pass_outcome"].isna())
    completed = completed.mask(is_carry, True)
    is_duel = subset["event_type"].eq("Duel")
    if "duel_outcome" in subset.columns:
        completed = completed.mask(is_duel, _string_contains(subset["duel_outcome"], "won", "success"))
    is_interception = subset["event_type"].eq("Interception")
    if "interception_outcome" in subset.columns:
        completed = completed.mask(is_interception, _string_contains(subset["interception_outcome"], "won", "success"))
    is_recovery = subset["event_type"].eq("Ball Recovery")
    if "ball_recovery_recovery_failure" in subset.columns:
        completed = completed.mask(is_recovery, ~subset["ball_recovery_recovery_failure"].fillna(False).astype(bool))
    is_block_or_clearance = subset["event_type"].isin({"Block", "Clearance"})
    completed = completed.mask(is_block_or_clearance, True)
    subset["completed"] = completed

    subset["progressive"] = (_progressive_flag(subset["x"], subset["end_x"]) & (is_pass | is_carry)).fillna(False)

    subset["recipient_name"] = (
        subset["pass_recipient_name"].where(is_pass, None) if "pass_recipient_name" in subset.columns else None
    )
    subset["counterpress"] = (
        subset["counterpress"].fillna(False).astype(bool) if "counterpress" in subset.columns else False
    )

    subset = subset.dropna(subset=["match_id", "event_id"])
    if subset.empty:
        return []
    subset["edition_year"] = edition_year
    subset["match_id"] = subset["match_id"].apply(lambda v: str(int(v)) if pd.notna(v) else None)
    subset["event_id"] = subset["event_id"].astype(str)
    subset["team_id"] = subset["team_id"].apply(lambda v: str(int(v)) if pd.notna(v) else None)
    subset["player_id"] = subset["player_id"].apply(lambda v: str(int(v)) if pd.notna(v) else None)
    # `under_pressure` (Pass only) and `duel_type` ride in `payload` rather
    # than new top-level columns (same precedent as `match_shots.payload`'s
    # `shot_end_y`/`shot_end_z`) — needed so `webapp/data_service.py` can
    # recompute period-filtered "passes under pressure"/"tackles" live from
    # this table (StatsBomb parity redesign, phase E3); every other
    # period-filterable pressing metric only needs event_type/x/completed,
    # already top-level columns here.
    post_is_pass = subset["event_type"].eq("Pass").to_numpy()
    post_is_duel = subset["event_type"].eq("Duel").to_numpy()
    under_pressure_values = (
        subset["under_pressure"].fillna(False).astype(bool).to_numpy()
        if "under_pressure" in subset.columns
        else pd.Series(False, index=subset.index).to_numpy()
    )
    duel_type_values = (
        subset["duel_type"].to_numpy()
        if "duel_type" in subset.columns
        else pd.Series(None, index=subset.index, dtype=object).to_numpy()
    )
    subset["payload"] = [
        (
            {"under_pressure": bool(pressure)}
            if is_p
            else ({"duel_type": duel} if is_d and pd.notna(duel) else {})
        )
        for is_p, is_d, pressure, duel in zip(post_is_pass, post_is_duel, under_pressure_values, duel_type_values)
    ]
    if "period" not in subset.columns:
        subset["period"] = None

    columns = [
        "edition_year", "match_id", "event_id", "event_type", "team_id", "team_name",
        "player_id", "player_name", "period", "minute", "x", "y", "end_x", "end_y",
        "completed", "progressive", "counterpress", "recipient_name", "payload",
    ]
    output = subset[columns].astype(object)
    output = output.where(pd.notnull(output), None)
    return output.to_dict("records")


def build_players_agg_rows(
    edition_year: int,
    match_player_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not match_player_rows:
        return []
    frame = pd.DataFrame(match_player_rows)
    # Squad members who never took the pitch (unused substitutes) are in the lineup with 0 minutes;
    # aggregated as-is they showed up as "4 jogos, 0 min, 0 gols" with a full-looking profile and
    # polluted the player lists/filters. A player with no minutes in the edition is not a player row.
    frame = frame[pd.to_numeric(frame["minutes_played"], errors="coerce").fillna(0) > 0]
    if frame.empty:
        return []
    # StatsBomb's lineup data carries a common/nickname (e.g. "Carlos Gruezo")
    # alongside the full legal name (e.g. "Carlos Armando Gruezo Arboleda") —
    # captured per-match in `stats.player_nickname` (see build_match_player_rows
    # below). Flattened here so it survives the groupby into the season-level
    # aggregate; DataService decides whether/when to prefer it for display.
    frame["player_nickname"] = frame["stats"].apply(
        lambda value: (value or {}).get("player_nickname")
    )
    per90_metrics = (
        "passes", "accurate_passes", "key_passes", "duels_won",
        "successful_dribbles", "tackles", "interceptions", "clearances",
        "recoveries", "saves", "pressures", "counterpressures",
        "progressive_passes", "progressive_carries", "progressive_distance",
        "pressured_passes", "pressured_passes_completed", "total_long_balls", "accurate_long_balls",
    )
    grouped = frame.groupby("player_id", as_index=False).agg(
        player_name=("player_name", "first"),
        player_nickname=("player_nickname", "first"),
        team_id=("team_id", "first"),
        team_name=("team_name", "first"),
        position=("position", "first"),
        games=("match_id", "nunique"),
        minutes_played=("minutes_played", "sum"),
        goals=("goals", "sum"),
        assists=("assists", "sum"),
        xg=("xg", "sum"),
        shots=("shots", "sum"),
        **{metric: (metric, "sum") for metric in (*per90_metrics, "xa") if metric in frame.columns},
    )
    rows = []
    for _, row in grouped.iterrows():
        accurate_passes = number(row.get("accurate_passes"))
        passes = number(row.get("passes"))
        rows.append(
            {
                "edition_year": edition_year,
                "scope": "all",
                "player_id": row["player_id"],
                "player_name": row.get("player_name"),
                "team_id": row.get("team_id"),
                "team_name": row.get("team_name"),
                "position": row.get("position"),
                "resolved_position": None,
                "benchmark_position": None,
                "games": int(row.get("games") or 0),
                "minutes_played": number(row.get("minutes_played")),
                "goals": number(row.get("goals")),
                "assists": number(row.get("assists")),
                "xg": number(row.get("xg")),
                "xa": round(number(row.get("xa")) or 0.0, 3),
                "shots": number(row.get("shots")),
                "passes": passes,
                "accurate_passes": accurate_passes,
                "pass_accuracy": (
                    round(accurate_passes / passes * 100, 1) if accurate_passes is not None and passes else None
                ),
                "key_passes": number(row.get("key_passes")),
                "duels_won": number(row.get("duels_won")),
                "successful_dribbles": number(row.get("successful_dribbles")),
                "tackles": number(row.get("tackles")),
                "interceptions": number(row.get("interceptions")),
                "clearances": number(row.get("clearances")),
                "recoveries": number(row.get("recoveries")),
                "saves": number(row.get("saves")),
                "pressures": number(row.get("pressures")),
                "counterpressures": number(row.get("counterpressures")),
                "progressive_passes": number(row.get("progressive_passes")),
                "progressive_carries": number(row.get("progressive_carries")),
                "progressive_distance": round(number(row.get("progressive_distance")) or 0.0, 1),
                "pressured_passes": number(row.get("pressured_passes")),
                "pressured_pass_accuracy": _accuracy(row.get("pressured_passes_completed"), row.get("pressured_passes")),
                "total_long_balls": number(row.get("total_long_balls")),
                "accurate_long_balls": number(row.get("accurate_long_balls")),
                "long_pass_accuracy": _accuracy(row.get("accurate_long_balls"), row.get("total_long_balls")),
                "rating": None,
                "impact_score": None,
                "radar": [],
                "radar_dimensions": {},
                "benchmarks": {},
                # TABLE_COLUMNS/_insert_rows only persist declared columns — a bare
                # top-level "player_nickname" key would be silently dropped on
                # insert, so it rides inside stats (the one JSONB column that
                # actually survives), same place build_match_player_rows puts it.
                "stats": (
                    {"player_nickname": row.get("player_nickname")}
                    if row.get("player_nickname")
                    else {}
                ),
            }
        )
    return _with_position_analytics(rows, compute_radar=True)


def _aggregate_team_rows(edition_year: int, match_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not match_rows:
        return []
    stats: dict[str, dict[str, Any]] = {}

    def _touch(team_id: str, team_name: str) -> dict[str, Any]:
        return stats.setdefault(
            team_id,
            {
                "team_id": team_id,
                "team_name": team_name,
                "group_name": None,
                "played": 0,
                "wins": 0,
                "draws": 0,
                "losses": 0,
                "points": 0,
                "goals_for": 0,
                "goals_against": 0,
                "xg": 0.0,
                "xga": 0.0,
                "shots": 0,
            },
        )

    for match in match_rows:
        home_id, away_id = match.get("home_team_id"), match.get("away_team_id")
        home_score, away_score = match.get("home_score"), match.get("away_score")
        if home_id is None or away_id is None or home_score is None or away_score is None:
            continue
        home = _touch(home_id, match.get("home_team_name"))
        away = _touch(away_id, match.get("away_team_name"))
        # Only a Group Stage match guarantees both sides share a group — a knockout
        # fixture's `group_name` (when set at all) reflects just the home side's
        # historical group, and blindly applying it to both teams would overwrite a
        # team's real group with its knockout opponent's whenever that match is
        # processed before the team's own group-stage fixtures (row order isn't
        # chronological — see the 2023 Norway/England-landed-in-Group-C bug this fixed).
        if match.get("stage") == "Group Stage" and match.get("group_name"):
            home["group_name"] = match["group_name"]
            away["group_name"] = match["group_name"]
        home["played"] += 1
        away["played"] += 1
        home["goals_for"] += home_score
        home["goals_against"] += away_score
        away["goals_for"] += away_score
        away["goals_against"] += home_score
        home["xg"] += match.get("home_xg") or 0.0
        home["xga"] += match.get("away_xg") or 0.0
        away["xg"] += match.get("away_xg") or 0.0
        away["xga"] += match.get("home_xg") or 0.0
        home["shots"] += match.get("home_shots") or 0
        away["shots"] += match.get("away_shots") or 0
        if home_score > away_score:
            home["wins"] += 1
            away["losses"] += 1
            home["points"] += 3
        elif away_score > home_score:
            away["wins"] += 1
            home["losses"] += 1
            away["points"] += 3
        else:
            home["draws"] += 1
            away["draws"] += 1
            home["points"] += 1
            away["points"] += 1

    rows = []
    for team_id, team in stats.items():
        goal_difference = team["goals_for"] - team["goals_against"]
        rows.append(
            {
                "edition_year": edition_year,
                "team_id": team_id,
                "team_name": team["team_name"],
                "group_name": team["group_name"],
                "played": team["played"],
                "wins": team["wins"],
                "draws": team["draws"],
                "losses": team["losses"],
                "points": team["points"],
                "goals_for": team["goals_for"],
                "goals_against": team["goals_against"],
                "goal_difference": goal_difference,
                "xg": round(team["xg"], 3),
                "xga": round(team["xga"], 3),
                "xg_difference": round(team["xg"] - team["xga"], 3),
                "shots": team["shots"],
                "stats": {},
            }
        )
    return rows


def build_teams_agg_rows(edition_year: int, match_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return _aggregate_team_rows(edition_year, match_rows)


def build_standings_rows(edition_year: int, match_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # Group standings must reflect only the group-stage round-robin (played=3 in a
    # 4-team group) — aggregating every match (as `teams_agg`/build_teams_agg_rows
    # does, by design, for whole-campaign team stats) leaked knockout wins/points
    # into the table, e.g. a finalist showing 7 "played" and 14 points in its group.
    group_stage_rows = [match for match in match_rows if match.get("stage") == "Group Stage"]
    group_teams_agg_rows = _aggregate_team_rows(edition_year, group_stage_rows)

    by_group: dict[str, list[dict[str, Any]]] = {}
    for team in group_teams_agg_rows:
        group_name = team.get("group_name")
        if not group_name:
            continue
        by_group.setdefault(str(group_name), []).append(team)

    rows = []
    for group_name, teams in by_group.items():
        ordered = sorted(
            teams,
            key=lambda t: (t["points"], t["goal_difference"], t["goals_for"]),
            reverse=True,
        )
        for position, team in enumerate(ordered, start=1):
            rows.append(
                {
                    "edition_year": edition_year,
                    "group_name": group_name,
                    "position": position,
                    "team_id": team["team_id"],
                    "team_name": team["team_name"],
                    "played": team["played"],
                    "wins": team["wins"],
                    "draws": team["draws"],
                    "losses": team["losses"],
                    "points": team["points"],
                    "goals_for": team["goals_for"],
                    "goals_against": team["goals_against"],
                    "goal_difference": team["goal_difference"],
                    "classification_status": None,
                    "row": team,
                }
            )
    return rows


def build_edition_summary_row(
    edition_year: int,
    match_rows: list[dict[str, Any]],
    match_player_rows: list[dict[str, Any]],
    match_shot_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not match_rows:
        return []
    season = SEASONS_BY_YEAR[edition_year]
    goals = sum((m.get("home_score") or 0) + (m.get("away_score") or 0) for m in match_rows)
    xg = sum((m.get("home_xg") or 0.0) + (m.get("away_xg") or 0.0) for m in match_rows)
    teams = {m.get("home_team_id") for m in match_rows} | {m.get("away_team_id") for m in match_rows}
    players = {row.get("player_id") for row in match_player_rows}
    # Shootout kicks (period 5) are stored as match_shots rows but are not shots of the match.
    play_shots = sum(1 for row in match_shot_rows if (row.get("payload") or {}).get("period") != SHOOTOUT_PERIOD)
    return [
        {
            "edition_year": edition_year,
            "matches": len(match_rows),
            "finished": len(match_rows),
            "teams": len(teams - {None}),
            "players": len(players - {None}),
            "goals": int(goals),
            "shots": play_shots,
            "xg": round(xg, 3),
            "summary": {
                "source": "statsbomb",
                "competition_label": season.competition_label,
                "gender": season.gender,
                "competition_id": season.competition_id,
                "season_id": season.season_id,
            },
        }
    ]


def build_gold_substrate(edition_year: int) -> GoldServingBuild:
    matches = _read_silver(edition_year, "matches")
    lineups = _read_silver(edition_year, "lineups")
    events_all = _read_silver(edition_year, "events")
    shots_all = _read_silver(edition_year, "shots")

    # The penalty shootout (period 5) is not match play: left in, its kicks became
    # goals/shots/xG (Messi 9 goals in 2022 instead of 7), its events stretched
    # "minutes played" past the end of extra time, and the match showed as a draw
    # with no winner. Everything below runs on match play only; the shootout is
    # summarised into penalty_*_score/winner and its kicks survive solely as
    # `match_shots` rows (payload.period == 5) for the penalty diagram.
    events, _ = _split_shootout(events_all)
    shots, shootout_shots = _split_shootout(shots_all)

    match_rows = build_match_rows(
        edition_year,
        matches,
        events,
        shots,
        shootout_goals=_shootout_goals(shootout_shots),
        extra_time_matches=_extra_time_match_ids(events),
    )
    match_player_rows = build_match_player_rows(edition_year, matches, lineups, events, shots)
    match_shot_rows = build_match_shot_rows(edition_year, shots_all)
    match_event_rows = build_match_event_rows(edition_year, events)
    teams_agg_rows = build_teams_agg_rows(edition_year, match_rows)

    return GoldServingBuild(
        year=edition_year,
        matches=match_rows,
        match_players=match_player_rows,
        match_shots=match_shot_rows,
        match_events=match_event_rows,
        players_agg=build_players_agg_rows(edition_year, match_player_rows),
        teams_agg=teams_agg_rows,
        standings=build_standings_rows(edition_year, match_rows),
        edition_summary=build_edition_summary_row(edition_year, match_rows, match_player_rows, match_shot_rows),
        api_payloads=[],
    )


def rebuild_gold_serving(edition_year: int, *, database_url: str | None = None) -> dict[str, int]:
    build = build_gold_substrate(edition_year)
    return GoldServingRepository(database_url).replace_year(build, source="statsbomb")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build StatsBomb World Cup gold serving in Postgres.")
    parser.add_argument("--year", type=int, default=None, help="Build a single edition. Default: every configured season.")
    args = parser.parse_args(argv)

    years = [args.year] if args.year is not None else [season.edition_year for season in WORLD_CUP_SEASONS]
    for year in years:
        if year not in SEASONS_BY_YEAR:
            raise SystemExit(f"No StatsBomb season configured for edition {year}")
        counts = rebuild_gold_serving(year)
        print(f"[statsbomb.serving] {year}: {counts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
