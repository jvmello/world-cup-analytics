from __future__ import annotations

import math
import os
from collections.abc import Iterable
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from .catalog import DEFAULT_EDITION, edition_catalog
from .curation_repository import CurationRepository
from .editions import homologated_set
from .gold_payloads import GoldPayloadRepository
from .player_analytics import (
    GOALKEEPER_RADAR_CONFIG,
    OUTFIELD_RADAR_CONFIG,
    build_reference_distribution,
    calculate_player_radar,
)
from .player_positions import position_group_for_role, radar_profile_group
from .thestatsapi_service import TheStatsApiBronzeService, number


EXPECTED_MATCHES = {
    1958: 35,
    1962: 32,
    1970: 32,
    1974: 38,
    1986: 52,
    1990: 52,
    2018: 64,
    2019: 52,
    2022: 64,
    2023: 64,
    2026: 104,
}

KNOWN_CHAMPIONS = {
    1958: "Brazil",
    1962: "Brazil",
    1970: "Brazil",
    1974: "West Germany",
    1986: "Argentina",
    1990: "West Germany",
    2018: "France",
    2019: "United States",
    2022: "Argentina",
    2023: "Spain",
}

# Same timezone TheStatsAPI's own service uses for "local_date" — the
# frontend's calendar grouping/filters key off this field for every edition.
HOME_TIMEZONE = ZoneInfo("America/Sao_Paulo")


def json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, np.ndarray)):
        return [json_safe(item) for item in value]
    if value is None or value is pd.NA:
        return None
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


# StatsBomb's `minute` is the ELAPSED clock minute (the floor of the match clock), so a goal at 22:35 is
# stored as minute 22 — while match sheets and broadcasters show the minute IN PROGRESS (23'). Stoppage
# time is shown as "45+2'" / "90+3'". Per-period limits of the regular clock (period 1..4):
_PERIOD_END_MINUTES = {1: 45, 2: 90, 3: 105, 4: 120}


def statsbomb_minute_parts(minute: Any, period: Any) -> tuple[int | None, int | None, str | None]:
    """(base minute, stoppage minutes, label) the way a match sheet writes it: `45+2'` instead of `47'`.

    `minute` 22 in period 1 -> (23, None, "23'");  `minute` 45 in period 1 -> (45, 1, "45+1'");
    `minute` 45 in period 2 (second half kicks off at 45:00) -> (46, None, "46'");  `minute` 90 in period 2
    -> (90, 1, "90+1'"). The penalty shootout (period 5) has no minute: (None, None, None)."""
    try:
        elapsed = int(float(minute))
    except (TypeError, ValueError):
        return None, None, None
    try:
        period_number = int(float(period))
    except (TypeError, ValueError):
        period_number = None
    if period_number == 5:
        return None, None, None
    shown = elapsed + 1
    limit = _PERIOD_END_MINUTES.get(period_number)
    if limit is None or shown <= limit:
        return shown, None, f"{shown}'"
    stoppage = shown - limit
    return limit, stoppage, f"{limit}+{stoppage}'"


def _minute_label_column(frame: pd.DataFrame) -> pd.Series:
    if "minute" not in frame.columns:
        return pd.Series([None] * len(frame), index=frame.index, dtype=object)
    periods = frame["period"] if "period" in frame.columns else pd.Series([None] * len(frame), index=frame.index)
    return pd.Series(
        [statsbomb_minute_parts(minute, period)[2] for minute, period in zip(frame["minute"], periods)],
        index=frame.index,
        dtype=object,
    )


class DataService:
    def __init__(
        self,
        data_root: Path | str = Path("data"),
        *,
        curation_repository: CurationRepository | None = None,
        admin_db_path: Path | str | None = None,
        gold_payload_repository: Any | None = None,
        homologated_editions: Iterable[int] | None = None,
    ) -> None:
        self.data_root = Path(data_root)
        # Only homologated editions are public (webapp/editions.py); `None` = the
        # real manifest. Tests fabricating off-manifest years pass their own set.
        self.homologated = homologated_set(homologated_editions)
        database_path = admin_db_path or os.getenv("ADMIN_DATABASE_PATH") or self.data_root / "admin/world_cup_admin.db"
        self.curation = curation_repository or CurationRepository(database_path)
        self.thestatsapi = TheStatsApiBronzeService(
            data_root,
            curation_repository=self.curation,
        )
        normalized_data_root = str(self.data_root)
        self.gold_enabled = gold_payload_repository is not None or normalized_data_root in {"data", "/app/data"}
        self.gold_payloads = gold_payload_repository or GoldPayloadRepository()
        self._gold_cutover_cache: dict[int, bool] = {}

    def catalog(self) -> dict[str, Any]:
        return edition_catalog(
            self.data_root,
            gold_payload_repository=self.gold_payloads if self.gold_enabled else None,
            homologated=self.homologated,
        )

    def years(self) -> list[int]:
        return [item["year"] for item in self.catalog()["editions"]]

    def edition(self, year: int) -> dict[str, Any] | None:
        return next(
            (
                item
                for item in self.catalog()["editions"]
                if item["year"] == year
            ),
            None,
        )

    def _has_thestatsapi(self, year: int) -> bool:
        return year == 2026 and self.thestatsapi.available(year)

    def _gold_cutover_active(self, year: int) -> bool:
        """True only when `gold.api_payloads` actually has rows for `year` —
        checked dynamically (not hardcoded to 2026) so any edition that gets
        a full payload build picks up the fast path automatically. StatsBomb
        editions have a Postgres substrate (`gold.matches`/etc, read via
        `_gold_substrate_frame`) but deliberately no `api_payloads` (see
        `src/statsbomb/serving.py`), so this stays False for them and they
        render through the older frame-based path instead.

        `getattr(..., "has_payloads", None)` keeps old fakes that only
        implement `get_payload` (see `FakeGoldPayloads` in
        tests/test_gold_serving.py) working unchanged, same idiom as
        `raw_gold_payload`'s `get_payload_text` lookup below.
        """
        if not self.gold_enabled:
            return False
        checker = getattr(self.gold_payloads, "has_payloads", None)
        if checker is None:
            return year == 2026
        if year not in self._gold_cutover_cache:
            self._gold_cutover_cache[year] = bool(checker(year))
        return self._gold_cutover_cache[year]

    def _gold_payload(
        self,
        year: int,
        endpoint: str,
        *,
        entity_id: str | None = None,
        scope: str | None = None,
    ) -> dict[str, Any] | None:
        if year != 2026:
            return None
        if not self.gold_enabled:
            return None
        return self.gold_payloads.get_payload(
            year,
            endpoint,
            entity_id=entity_id,
            scope=scope,
        )

    def raw_gold_payload(
        self,
        year: int,
        endpoint: str,
        *,
        entity_id: str | None = None,
        scope: str | None = None,
    ) -> str | None:
        if not self._gold_cutover_active(year):
            return None
        getter = getattr(self.gold_payloads, "get_payload_text", None)
        if getter is None:
            return None
        return getter(year, endpoint, entity_id=entity_id, scope=scope)

    def _gold_or_unavailable(
        self,
        year: int,
        endpoint: str,
        *,
        entity_id: str | None = None,
        scope: str | None = None,
        notice: str = "Dados da edição ainda não foram publicados.",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = self._gold_payload(
            year,
            endpoint,
            entity_id=entity_id,
            scope=scope,
        )
        if payload is not None:
            return payload
        return {
            "year": year,
            "available": False,
            "notice": notice,
            **(extra or {}),
        }

    def _substrate_rows(self, year: int, table: str, match_id: str | None) -> list[dict[str, Any]] | None:
        """`gold_payloads.substrate_rows`, narrowed to one match in SQL when the repository supports it
        (test doubles that only implement `(year, table)` get the full table — callers filter by match
        id afterwards anyway)."""
        if match_id is not None:
            try:
                return self.gold_payloads.substrate_rows(year, table, match_id=str(match_id))
            except TypeError:
                pass
        return self.gold_payloads.substrate_rows(year, table)

    def _gold_substrate_frame(self, year: int, table: str, match_id: str | None = None) -> pd.DataFrame:
        """`gold.<table>` rows for `year`, read through the same Postgres
        pool as the 2026 payload fast-path — used by editions that have a
        Postgres substrate but no pre-computed `gold.api_payloads` (every
        StatsBomb edition; see `src/statsbomb/serving.py`'s module docstring
        for why it stops short of building payloads too). Empty frame if
        Postgres has nothing for this (year, table), same as a missing
        parquet file — callers already treat that as "try the next source".

        Gated on `self.gold_enabled`, same as `_gold_cutover_active` — an
        isolated test data_root (tmp_path fixtures) must never see the real
        Postgres instance's data bleed through."""
        if not self.gold_enabled:
            return pd.DataFrame()
        rows = self._substrate_rows(year, table, match_id)
        frame = pd.DataFrame(rows or [])
        # Applied here (not per call site) so every consumer of these two
        # tables gets it for free — home rankings (players_frame ->
        # overview()), Perfil, match detail's roster, etc. Previously this was
        # applied ad hoc after `_records()` at three call sites and missed
        # players_frame() entirely (goal/xG/assist leaders on the home page
        # still showed the full legal name).
        if table in ("players_agg", "match_players") and not frame.empty:
            frame = self._apply_nickname_to_frame(frame)
        # match_shots / match_events carry only the legal name, so the hero's goal list, the shot map and
        # the action maps spelled "Lionel Andrés Messi Cuccittini" while the rosters said "Lionel Messi" —
        # and `event.player_name === player.player_name` (the per-player action map) never matched for any
        # player with a nickname. Same display name everywhere, joined by player_id.
        if table in ("match_shots", "match_events") and not frame.empty:
            frame = self._apply_nickname_by_player_id(year, frame)
        return frame

    def _apply_nickname_by_player_id(self, year: int, frame: pd.DataFrame) -> pd.DataFrame:
        if "player_id" not in frame.columns or "player_name" not in frame.columns:
            return frame
        roster = pd.DataFrame(self.gold_payloads.substrate_rows(year, "match_players") or [])
        if roster.empty or not {"stats", "player_id"}.issubset(roster.columns):
            return frame
        nicknames = roster["stats"].apply(
            lambda value: value.get("player_nickname") if isinstance(value, dict) else None
        )
        known = nicknames.notna()
        if not known.any():
            return frame
        names = dict(zip(roster.loc[known, "player_id"].astype(str), nicknames[known]))
        frame = frame.copy()
        mapped = frame["player_id"].astype(str).map(names)
        frame["player_name"] = mapped.where(mapped.notna(), frame["player_name"])
        return frame

    @staticmethod
    def _apply_nickname_to_frame(frame: pd.DataFrame) -> pd.DataFrame:
        if "stats" not in frame.columns or "player_name" not in frame.columns:
            return frame
        frame = frame.copy()
        nicknames = frame["stats"].apply(
            lambda value: value.get("player_nickname") if isinstance(value, dict) else None
        )
        swap = nicknames.notna() & (nicknames != frame["player_name"])
        frame["full_name"] = None
        frame.loc[swap, "full_name"] = frame.loc[swap, "player_name"]
        frame.loc[swap, "player_name"] = nicknames[swap]
        return frame

    @staticmethod
    def _rename_gold_matches(frame: pd.DataFrame) -> pd.DataFrame:
        if frame.empty:
            return frame
        return frame.rename(
            columns={
                "home_team_name": "home_team",
                "away_team_name": "away_team",
                "stage": "competition_stage",
                "venue_name": "stadium",
            }
        )

    @staticmethod
    def _rename_gold_teams(frame: pd.DataFrame) -> pd.DataFrame:
        if frame.empty:
            return frame
        # Alias, not rename: `teams()`/`players()` (legacy, shared with the
        # 1958-2018 all-parquet editions) expect "goals"; the overview's
        # `leaders.teams` ranking (2026's own precomputed payload shape,
        # which this generic path now also feeds for other editions) expects
        # "goals_for". Postgres's own column is "goals_for" — keep both
        # names live rather than picking one and breaking the other reader.
        frame = frame.copy()
        if "goals_for" in frame.columns and "goals" not in frame.columns:
            frame["goals"] = frame["goals_for"]
        # Per-game rates. The 2026 payload ships them precomputed; this substrate only has totals, so the
        # teams page (attack/defence production chart, "Melhor ataque"/"Defesa mais sólida" highlights)
        # had nothing to read and printed "— xG criado por jogo" with an empty chart (audit 2026-11-30).
        if "played" in frame.columns:
            played = pd.to_numeric(frame["played"], errors="coerce").where(lambda value: value > 0)
            for total, per_game in (
                ("goals_for", "goals_per_game"),
                ("goals_against", "goals_against_per_game"),
                ("xg", "xg_per_game"),
                ("xga", "xga_per_game"),
                ("shots", "shots_per_game"),
            ):
                if total in frame.columns and per_game not in frame.columns:
                    frame[per_game] = (pd.to_numeric(frame[total], errors="coerce") / played).round(2)
        return frame

    def _edition_shot_breakdowns(self, year: int) -> dict[str, list[dict[str, Any]]]:
        """Goals/shots per body part and per shot type over the whole edition (match play only — the shootout is
        not part of it), in the same shape the 2026 payload ships (`[{label, shots, goals}]`). Feeds the
        "Perfil das finalizações" (Jogadores) and "Perfil coletivo" (Seleções) donuts for StatsBomb editions."""
        frame, _shootout = self._split_shootout_shots(self._gold_shots_frame(year))
        if frame.empty:
            return {}
        result: dict[str, list[dict[str, Any]]] = {}
        goals = frame["is_goal"].fillna(False).astype(bool) if "is_goal" in frame.columns else pd.Series(False, index=frame.index)
        for column in ("body_part", "shot_type"):
            if column not in frame.columns:
                continue
            labels = frame[column].fillna("Não informado").astype(str)
            totals = labels.value_counts()
            result[column] = [
                {"label": label, "shots": int(total), "goals": int(goals[labels == label].sum())}
                for label, total in totals.items()
            ]
        return result

    @staticmethod
    def _split_shootout_shots(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        """(match play, penalty shootout) halves of a shots frame — the shootout is
        StatsBomb `period` 5 (see src/statsbomb/serving.py::SHOOTOUT_PERIOD)."""
        if frame.empty or "period" not in frame.columns:
            return frame, frame.iloc[0:0]
        in_shootout = pd.to_numeric(frame["period"], errors="coerce").eq(5)
        return frame[~in_shootout], frame[in_shootout]

    def _gold_shots_frame(self, year: int) -> pd.DataFrame:
        """`gold.match_shots` doesn't carry match-level context (date, stage,
        opponent, score) — the legacy shot-map rendering path expects those
        columns inline (the old all-parquet pipeline pre-joined them at
        build time), so join them in here instead of duplicating them into
        every shot row at write time."""
        shots = self._gold_substrate_frame(year, "match_shots")
        if shots.empty:
            return shots
        shots = shots.rename(columns={"xg": "statsbomb_xg"})
        # Goal-mouth placement rides inside `payload` (see
        # src/statsbomb/serving.py::build_match_shot_rows) — flattened here
        # so every consumer gets plain top-level fields, same precedent as
        # `_apply_nickname_to_frame`'s player_nickname handling.
        if "payload" in shots.columns:
            shots = shots.copy()
            shots["shot_end_y"] = shots["payload"].apply(lambda v: (v or {}).get("shot_end_y") if isinstance(v, dict) else None)
            shots["shot_end_z"] = shots["payload"].apply(lambda v: (v or {}).get("shot_end_z") if isinstance(v, dict) else None)
            shots["period"] = shots["payload"].apply(lambda v: (v or {}).get("period") if isinstance(v, dict) else None)
        matches = self._rename_gold_matches(self._gold_substrate_frame(year, "matches"))
        if matches.empty:
            return shots
        context = matches[
            [c for c in ("match_id", "match_date", "competition_stage", "home_team", "away_team", "home_score", "away_score") if c in matches.columns]
        ]
        return shots.merge(context, on="match_id", how="left")

    def _read_parquet(self, relative: str) -> pd.DataFrame:
        path = self.data_root / relative
        if not path.exists():
            return pd.DataFrame()
        try:
            return pd.read_parquet(path)
        except (OSError, ValueError):
            return pd.DataFrame()

    def _read_csv(self, year: int, filename: str) -> pd.DataFrame:
        path = (
            self.data_root
            / "silver/fifa_pdf/world_cup"
            / str(year)
            / filename
        )
        if not path.exists():
            return pd.DataFrame()
        try:
            return pd.read_csv(path)
        except (OSError, pd.errors.EmptyDataError, pd.errors.ParserError):
            return pd.DataFrame()

    @staticmethod
    def _records(frame: pd.DataFrame) -> list[dict[str, Any]]:
        return json_safe(frame.to_dict(orient="records"))


    @staticmethod
    def _for_year(frame: pd.DataFrame, year: int) -> pd.DataFrame:
        if frame.empty:
            return frame
        column = "edition_year" if "edition_year" in frame.columns else "edition"
        if column not in frame.columns:
            return frame.iloc[0:0]
        return frame[pd.to_numeric(frame[column], errors="coerce").eq(year)].copy()

    def matches_frame(self, year: int) -> pd.DataFrame:
        fifa = self._read_csv(year, "match_summary.csv")
        if not fifa.empty:
            return self._stamp_defined_slots(self._for_year(fifa, year))
        gold = self._rename_gold_matches(self._gold_substrate_frame(year, "matches"))
        if not gold.empty:
            return self._stamp_defined_slots(gold)
        matches = self._read_parquet(
            "gold/world_cup/gold_match_summary/gold_match_summary.parquet"
        )
        return self._stamp_defined_slots(self._for_year(matches, year))

    @staticmethod
    def _stamp_defined_slots(frame: pd.DataFrame) -> pd.DataFrame:
        # Mirrors thestatsapi_service's home_defined/away_defined: the frontend
        # treats an undefined slot as a bracket placeholder ("Winner of Group A")
        # and hides its flag/link accordingly. Historical StatsBomb/generic
        # editions never have placeholder slots — every match already has both
        # teams named — so without this the frontend's missing fields default
        # to falsy and every match renders as if it were undefined.
        if "home_team" in frame.columns and "home_defined" not in frame.columns:
            frame["home_defined"] = frame["home_team"].notna() & (frame["home_team"].astype(str) != "")
        if "away_team" in frame.columns and "away_defined" not in frame.columns:
            frame["away_defined"] = frame["away_team"].notna() & (frame["away_team"].astype(str) != "")
        return frame

    def teams_frame(self, year: int) -> pd.DataFrame:
        gold = self._rename_gold_teams(self._gold_substrate_frame(year, "teams_agg"))
        if not gold.empty:
            return gold
        frame = self._for_year(
            self._read_parquet(
                "gold/world_cup/gold_team_shot_summary/"
                "gold_team_shot_summary.parquet"
            ),
            year,
        )
        if frame.empty and year == 2026:
            metrics = self._read_csv(year, "team_key_statistics.csv")
            if not metrics.empty and {
                "team_name",
                "metric_name",
                "value",
            }.issubset(metrics.columns):
                frame = (
                    metrics.pivot_table(
                        index="team_name",
                        columns="metric_name",
                        values="value",
                        aggfunc="sum",
                    )
                    .reset_index()
                    .rename_axis(None, axis=1)
                )
        return frame

    def players_frame(self, year: int) -> pd.DataFrame:
        frame = self._gold_substrate_frame(year, "players_agg")
        if not frame.empty:
            return frame
        frame = self._for_year(
            self._read_parquet(
                "gold/world_cup/gold_player_offensive_summary/"
                "gold_player_offensive_summary.parquet"
            ),
            year,
        )
        if frame.empty and year == 2026:
            metrics = self._read_csv(year, "player_metrics.csv")
            if not metrics.empty and {
                "team_name",
                "player_name",
                "metric_name",
                "value",
            }.issubset(metrics.columns):
                frame = (
                    metrics.pivot_table(
                        index=["team_name", "player_name"],
                        columns="metric_name",
                        values="value",
                        aggfunc="sum",
                    )
                    .reset_index()
                    .rename_axis(None, axis=1)
                )
        return frame

    @staticmethod
    def _rank(
        frame: pd.DataFrame,
        metric: str,
        *,
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        if frame.empty or metric not in frame.columns:
            return []
        ranked = frame.copy()
        ranked[metric] = pd.to_numeric(ranked[metric], errors="coerce")
        ranked = ranked.dropna(subset=[metric]).sort_values(
            metric, ascending=False
        )
        return DataService._records(ranked.head(limit))

    def coverage(self, year: int, match_count: int | None = None) -> dict[str, Any]:
        edition = self.edition(year) or {}
        actual = len(self.matches_frame(year)) if match_count is None else match_count
        availability = self._for_year(
            self._read_parquet(
                "silver/world_cup/metadata/"
                "world_cup_data_availability.parquet"
            ),
            year,
        )
        if not availability.empty and "matches" in availability.columns:
            reported = pd.to_numeric(
                availability.iloc[0]["matches"], errors="coerce"
            )
            if pd.notna(reported):
                actual = int(reported)
        expected = EXPECTED_MATCHES.get(year)
        partial = expected is None or actual < expected
        return {
            "source": edition.get("source"),
            "level": edition.get("coverage_level"),
            "partial": partial,
            "label": (
                "Cobertura histórica/avançada parcial"
                if partial
                else "Cobertura materializada completa"
            ),
        }

    # Bracket rounds in play order — StatsBomb's `competition_stage` values
    # (first element) match these exactly; the id is a stable key (mirrors
    # TheStatsAPI's own slugs), the third element is the pt-BR display name
    # (StatsBomb's raw English names were leaking into the UI unstranslated).
    _KNOCKOUT_ROUND_ORDER = (
        ("Round of 32", "round_of_32", "Fase de 32"),
        ("Round of 16", "round_of_16", "Oitavas de final"),
        ("Quarter-finals", "quarter_final", "Quartas de final"),
        ("Semi-finals", "semi_final", "Semifinal"),
        ("3rd Place Final", "third_place", "Disputa de 3º lugar"),
        ("Final", "final", "Final"),
    )

    def _knockout_rounds(self, matches: pd.DataFrame) -> list[dict[str, Any]]:
        stage_column = next(
            (c for c in ("competition_stage", "stage") if c in matches.columns),
            None,
        )
        if not stage_column or matches.empty:
            return []
        rounds = []
        for stage_name, stage_id, stage_label in self._KNOCKOUT_ROUND_ORDER:
            stage_matches = matches[matches[stage_column].astype(str).eq(stage_name)]
            if stage_matches.empty:
                continue
            round_matches = []
            for _, match in stage_matches.iterrows():
                home_score, away_score = match.get("home_score"), match.get("away_score")
                winner_name = match.get("winner_name")
                if not winner_name and pd.notna(home_score) and pd.notna(away_score) and home_score != away_score:
                    winner_name = match.get("home_team") if home_score > away_score else match.get("away_team")
                match_key = match.get("match_key")
                round_matches.append(
                    {
                        "match_id": match.get("match_id"),
                        # public id: without it the Home bracket linked to /2022/matches/<raw provider id>
                        "match_key": match_key if match_key is not None and pd.notna(match_key) else None,
                        "stage": stage_name,
                        "stage_label": stage_label,
                        "home": {"defined": True, "team_name": match.get("home_team")},
                        "away": {"defined": True, "team_name": match.get("away_team")},
                        "home_score": home_score,
                        "away_score": away_score,
                        "penalty_home_score": match.get("penalty_home_score"),
                        "penalty_away_score": match.get("penalty_away_score"),
                        "decided_by": match.get("decided_by"),
                        "status": "finished" if pd.notna(home_score) and pd.notna(away_score) else "scheduled",
                        "winner_name": winner_name,
                        "match_date": match.get("match_date"),
                        "kickoff_at": match.get("match_date"),
                    }
                )
            rounds.append({"id": stage_id, "name": stage_label, "matches": round_matches})
        return rounds

    def _advancing_best_thirds(
        self, groups: pd.DataFrame, fixtures: pd.DataFrame, stage_column: str | None
    ) -> list[dict[str, Any]]:
        """Third-placed teams of a finished group stage, qualifiers first, when the format lets some
        thirds through (2019: 4 of 6 reached the round of 16). Derived from the data — a third that
        appears in a knockout fixture advanced — so no slot count is hardcoded. Formats where only
        the top two advance (2018/2022/2023) get an empty list, as before."""
        needed = {"group_name", "position", "team_name"}
        if groups.empty or fixtures.empty or stage_column is None or not needed.issubset(groups.columns):
            return []
        thirds = groups[pd.to_numeric(groups["position"], errors="coerce").eq(3)].copy()
        knockout = fixtures[~fixtures[stage_column].astype(str).eq("Group Stage")]
        if thirds.empty or knockout.empty:
            return []
        reached = set(knockout.get("home_team", pd.Series(dtype=object)).dropna()) | set(
            knockout.get("away_team", pd.Series(dtype=object)).dropna()
        )
        thirds["advanced"] = thirds["team_name"].isin(reached)
        if not thirds["advanced"].any():
            return []
        for column in ("points", "goal_difference", "goals_for"):
            thirds[column] = pd.to_numeric(thirds.get(column), errors="coerce").fillna(0)
        thirds = thirds.sort_values(
            ["advanced", "points", "goal_difference", "goals_for"], ascending=False, kind="stable"
        )
        rows = self._records(thirds.drop(columns=["advanced"]))
        advanced = thirds["advanced"].tolist()
        for rank, (row, did_advance) in enumerate(zip(rows, advanced), start=1):
            row["rank"] = rank
            row["status"] = "Classificado" if did_advance else "Eliminado"
        return rows

    def _knockout_summary(self, matches: pd.DataFrame) -> dict[str, Any]:
        rounds = self._knockout_rounds(matches)
        return {"rounds": rounds} if rounds else {}

    def _competition_knockout(self, matches: pd.DataFrame) -> dict[str, Any]:
        rounds = self._knockout_rounds(matches)
        if not rounds:
            return {}
        return {
            "rounds": rounds,
            "started": True,
            "group_stage_complete": True,
            "notice": "Copa encerrada — todas as fases do mata-mata já têm resultado.",
        }

    def overview(self, year: int) -> dict[str, Any]:
        if self._gold_cutover_active(year):
            return self._gold_or_unavailable(year, "overview")
        if self._has_thestatsapi(year):
            payload = self._gold_payload(year, "overview")
            if payload is not None:
                return payload
            return self.thestatsapi.overview(year)
        matches = self.matches_frame(year)
        team_metrics = self.teams_frame(year)
        player_metrics = self.players_frame(year)
        teams = set()
        for column in ("home_team", "away_team"):
            if column in matches.columns:
                teams.update(str(value) for value in matches[column].dropna())
        goals = None
        if {"home_score", "away_score"}.issubset(matches.columns):
            scores = matches[["home_score", "away_score"]].apply(
                pd.to_numeric, errors="coerce"
            )
            goals = (
                int(scores.sum(axis=1, min_count=2).sum())
                if not scores.empty and scores.notna().all(axis=1).any()
                else None
            )
        finished = (
            int(matches[["home_score", "away_score"]].notna().all(axis=1).sum())
            if {"home_score", "away_score"}.issubset(matches.columns)
            else len(matches)
        )
        clean_sheets = None
        if {"home_score", "away_score"}.issubset(matches.columns):
            scores = matches[["home_score", "away_score"]].apply(pd.to_numeric, errors="coerce")
            played = scores.notna().all(axis=1)
            if played.any():
                clean_sheets = int((scores.loc[played, "away_score"] == 0).sum()) + int(
                    (scores.loc[played, "home_score"] == 0).sum()
                )
        shots_total = self._numeric_total(team_metrics, "shots")
        shot_conversion = (
            round(goals / shots_total * 100, 1)
            if goals is not None and shots_total
            else None
        )
        return json_safe(
            {
                "year": year,
                "coverage": self.coverage(year, len(matches)),
                "knockout_summary": self._knockout_summary(matches),
                "leaders": {
                    "players": {
                        "goals": self._rank(player_metrics, "goals"),
                        "xg": self._rank(player_metrics, "xg"),
                        "assists": self._rank(player_metrics, "assists"),
                    },
                    "teams": {
                        "xg": self._rank(team_metrics, "xg"),
                        "xg_difference": self._rank(team_metrics, "xg_difference"),
                        "goals_for": self._rank(team_metrics, "goals_for"),
                        "xga": self._rank(team_metrics, "xga"),
                    },
                },
                "summary": {
                    "finished": finished,
                    "shots": shots_total,
                    "xg": self._numeric_total(team_metrics, "xg"),
                    "xg_per_match": (
                        round(self._numeric_total(team_metrics, "xg") / len(matches), 2)
                        if self._numeric_total(team_metrics, "xg") is not None and len(matches)
                        else None
                    ),
                    "shot_conversion": shot_conversion,
                    "clean_sheets": clean_sheets,
                    "players": (
                        int(player_metrics["player_name"].nunique())
                        if "player_name" in player_metrics.columns
                        else (len(player_metrics) or None)
                    ),
                    "matches": len(matches),
                    "goals": goals,
                    "teams": len(teams),
                    "champion": self._champion(year, matches),
                    "goals_per_match": (
                        round(goals / len(matches), 2)
                        if goals is not None and len(matches)
                        else None
                    ),
                },
                "highlights": {
                    "top_team": (
                        self._rank(
                            team_metrics,
                            "xg"
                            if "xg" in team_metrics.columns
                            else "attempts_at_goal",
                            limit=1,
                        )
                        or [None]
                    )[0],
                    "top_player": (
                        self._rank(
                            player_metrics,
                            "goals"
                            if "goals" in player_metrics.columns
                            else "attempts_at_goal",
                            limit=1,
                        )
                        or [None]
                    )[0],
                    "team_ranking": self._rank(
                        team_metrics,
                        "xg"
                        if "xg" in team_metrics.columns
                        else "attempts_at_goal",
                        limit=8,
                    ),
                    "player_ranking": self._rank(
                        player_metrics,
                        "goals"
                        if "goals" in player_metrics.columns
                        else "attempts_at_goal",
                        limit=8,
                    ),
                },
                "available": not matches.empty,
                "notice": None if not matches.empty else "Dados da edição ausentes.",
            }
        )

    def _champion(self, year: int, matches: pd.DataFrame) -> str | None:
        if year in KNOWN_CHAMPIONS:
            return KNOWN_CHAMPIONS[year]
        if matches.empty or "competition_stage" not in matches.columns:
            return None
        finals = matches[matches["competition_stage"].astype(str).eq("Final")]
        if finals.empty:
            return None
        final = finals.iloc[-1]
        home, away = final.get("home_score"), final.get("away_score")
        if pd.isna(home) or pd.isna(away) or home == away:
            return None
        return str(final["home_team"] if home > away else final["away_team"])

    def competition(self, year: int) -> dict[str, Any]:
        if self._gold_cutover_active(year):
            return self._gold_or_unavailable(
                year,
                "competition",
                extra={"groups": [], "best_thirds": [], "knockout": {"rounds": []}},
            )
        if self._has_thestatsapi(year):
            payload = self._gold_payload(year, "competition")
            if payload is not None:
                return payload
            return self.thestatsapi.competition(year)
        groups = self._for_year(
            self._read_parquet(
                "gold/world_cup/gold_tournament_groups/"
                "gold_tournament_groups.parquet"
            ),
            year,
        )
        fixtures = self._for_year(
            self._read_parquet(
                "gold/world_cup/gold_tournament_fixtures/"
                "gold_tournament_fixtures.parquet"
            ),
            year,
        )
        if groups.empty:
            groups = self._gold_substrate_frame(year, "standings")
        if fixtures.empty:
            fixtures = self.matches_frame(year)
        stage_column = next(
            (c for c in ("competition_stage", "stage") if c in fixtures.columns),
            None,
        )
        group_stage_fixtures = (
            fixtures[fixtures[stage_column].astype(str).eq("Group Stage")]
            if stage_column
            else fixtures
        )
        grouped = []
        if not groups.empty and "group_name" in groups.columns:
            sort_columns = [
                column
                for column in ("group_name", "position")
                if column in groups.columns
            ]
            for name, frame in groups.sort_values(sort_columns).groupby(
                "group_name", sort=True
            ):
                group_matches = (
                    group_stage_fixtures[group_stage_fixtures["group_name"].astype(str).eq(str(name))]
                    if "group_name" in group_stage_fixtures.columns
                    else group_stage_fixtures.iloc[0:0]
                )
                grouped.append(
                    {
                        "name": str(name),
                        "teams": self._records(frame),
                        "matches": self._records(group_matches),
                    }
                )
        available = bool(grouped) or not fixtures.empty
        best_thirds = self._advancing_best_thirds(groups, fixtures, stage_column)
        # Historical StatsBomb editions (2019/2022/2023) are fully played out —
        # unlike 2026's own rich payload, this generic path has no live/partial
        # state to track, so the knockout bracket and "group stage complete"
        # framing can just be computed directly from the fixture results.
        return {
            "year": year,
            "available": available,
            "groups": grouped,
            "group_stage_complete": available,
            "best_thirds": best_thirds,
            # How many thirds advanced (2019: 4 of 6) — derived from who reached the knockout,
            # not a fixed number, so the UI never hardcodes "8 melhores" (that is 2026's format).
            "best_third_slots": sum(1 for row in best_thirds if row.get("status") == "Classificado"),
            "knockout": self._competition_knockout(fixtures),
            "fixtures": self._records(fixtures),
            "notice": None if available else "Estrutura da competição ausente.",
        }

    def teams(self, year: int) -> dict[str, Any]:
        if self._gold_cutover_active(year):
            return self._gold_or_unavailable(
                year,
                "teams",
                extra={"summary": {}, "rankings": {}, "items": []},
            )
        if self._has_thestatsapi(year):
            payload = self._gold_payload(year, "teams")
            if payload is not None:
                return payload
            return self.thestatsapi.teams(year)
        frame = self.teams_frame(year)
        available = not frame.empty
        ranking_metrics = (
            "xg",
            "goals",
            "shots",
            "shots_on_target",
            "shot_accuracy",
            "attempts_at_goal",
            "attempts_on_target",
            "pass_completion_pct",
            "total_distance_km",
        )
        return {
            "year": year,
            "available": available,
            "summary": {
                "teams": int(frame["team_name"].nunique())
                if "team_name" in frame.columns
                else len(frame),
                "shots": self._numeric_total(frame, "shots"),
                "goals": self._numeric_total(frame, "goals"),
                "xg": self._numeric_total(frame, "xg"),
            },
            "rankings": {
                metric: self._rank(frame, metric)
                for metric in ranking_metrics
                if metric in frame.columns
            },
            "shot_breakdowns": self._edition_shot_breakdowns(year) if available else {},
            "items": self._records(frame),
            "notice": None if available else "Dados de times ausentes.",
        }

    # Per-90 and ratio columns that the TheStatsAPI builder ships precomputed (2026) but the StatsBomb
    # substrate does not store. The comparison map, the "Por 90" rankings and "Conversão" read them, so
    # without these the StatsBomb editions showed empty tabs ("Comparação indisponível"). Derived only from
    # columns the row already has — no new ingestion — and never overwriting a column that exists.
    _PER_90_SOURCES = {
        "goals_per_90": "goals",
        "assists_per_90": "assists",
        "xg_per_90": "xg",
        "xa_per_90": "xa",
        "shots_per_90": "shots",
        "key_passes_per_90": "key_passes",
        "defensive_actions_per_90": "defensive_actions",
        "saves_per_90": "saves",
        "goal_involvements_per_90": "goal_involvements",
    }

    @classmethod
    def _derive_player_rates(cls, frame: pd.DataFrame) -> pd.DataFrame:
        if frame.empty:
            return frame
        frame = frame.copy()

        def numeric(column: str) -> pd.Series | None:
            return pd.to_numeric(frame[column], errors="coerce") if column in frame.columns else None

        def put(name: str, values: pd.Series | None) -> None:
            if values is not None and name not in frame.columns:
                frame[name] = values.round(2)

        goals, assists, xg, shots = numeric("goals"), numeric("assists"), numeric("xg"), numeric("shots")
        tackles, interceptions, clearances = numeric("tackles"), numeric("interceptions"), numeric("clearances")
        with_shots = shots.where(shots > 0) if shots is not None else None
        if goals is not None and with_shots is not None:
            put("shot_conversion", goals / with_shots * 100)
        if xg is not None and with_shots is not None:
            put("xg_per_shot", xg / with_shots)
        if goals is not None and xg is not None:
            put("goals_minus_xg", goals - xg)
        if goals is not None and assists is not None:
            put("goal_involvements", goals + assists)
        if tackles is not None and interceptions is not None and clearances is not None:
            put("defensive_actions", tackles + interceptions + clearances)
        minutes = numeric("minutes_played")
        if minutes is not None:
            played = minutes.where(minutes > 0)
            for name, source in cls._PER_90_SOURCES.items():
                values = numeric(source) if source in frame.columns else None
                put(name, values / played * 90 if values is not None else None)
        return frame

    def players(self, year: int) -> dict[str, Any]:
        if self._gold_cutover_active(year):
            return self._gold_or_unavailable(
                year,
                "players",
                extra={"summary": {}, "leaders": {}, "scatter": [], "items": []},
            )
        if self._has_thestatsapi(year):
            payload = self._gold_payload(year, "players")
            if payload is not None:
                return payload
            return self.thestatsapi.players(year)
        frame = self._derive_player_rates(self.players_frame(year))
        available = not frame.empty
        leader_metrics = (
            "goals",
            "xg",
            "shots",
            "shots_on_target",
            "goals_minus_xg",
            "attempts_at_goal",
            "passes_completed",
            "total_distance_m",
            "top_speed_kmh",
            "tackles_won",
        )
        scatter_columns = [
            column
            for column in (
                "player_name",
                "team_name",
                "shots",
                "goals",
                "xg",
                "goals_minus_xg",
                "attempts_at_goal",
                "passes_completed",
            )
            if column in frame.columns
        ]
        # Filters for the players page. The 2026 payload ships them precomputed; this generic path sent
        # none, so "Posição (grupo amplo)", "Posição (detalhada)" and "Seleção" each had a single dead option.
        filters: dict[str, list[str]] = {}
        if not frame.empty and "resolved_position" in frame.columns:
            frame = frame.copy()
            frame["api_position_group"] = frame["resolved_position"].map(
                lambda role: position_group_for_role(role) if isinstance(role, str) else None
            )
            filters["position_groups"] = sorted(frame["api_position_group"].dropna().unique())
            filters["inferred_positions"] = sorted(frame["resolved_position"].dropna().unique())
        if not frame.empty and "team_name" in frame.columns:
            filters["teams"] = sorted(frame["team_name"].dropna().unique())
        return {
            "year": year,
            "available": available,
            "filters": filters,
            "shot_breakdowns": self._edition_shot_breakdowns(year),
            "summary": {
                "players": int(frame["player_name"].nunique())
                if "player_name" in frame.columns
                else len(frame),
                "goals": self._numeric_total(frame, "goals"),
                "shots": self._numeric_total(frame, "shots"),
                "xg": self._numeric_total(frame, "xg"),
            },
            "leaders": {
                metric: self._rank(frame, metric)
                for metric in leader_metrics
                if metric in frame.columns
            },
            "scatter": self._records(frame[scatter_columns])
            if scatter_columns
            else [],
            "items": self._records(frame),
            "notice": None if available else "Dados de jogadores ausentes.",
        }

    # pt-BR label for every stage string a match's `stage` column can hold —
    # "Group Stage" plus the same six knockout stages as _KNOCKOUT_ROUND_ORDER
    # (kept separate from that tuple since it's keyed by raw name, not
    # ordered play sequence). Falls back to the raw stage text when unknown,
    # never a hardcoded wrong default like the old frontend fallback did.
    _STAGE_LABELS = {
        "Group Stage": "Fase de grupos",
        **{stage_name: stage_label for stage_name, _id, stage_label in _KNOCKOUT_ROUND_ORDER},
    }

    def matches(self, year: int) -> dict[str, Any]:
        if self._gold_cutover_active(year):
            return self._gold_or_unavailable(
                year,
                "matches",
                extra={"summary": {}, "stage_distribution": [], "items": []},
            )
        if self._has_thestatsapi(year):
            payload = self._gold_payload(year, "matches")
            if payload is not None:
                return payload
            return self.thestatsapi.matches(year)
        frame = self.matches_frame(year).copy()
        available = not frame.empty
        stage_column = next(
            (
                column
                for column in ("competition_stage", "stage", "group_name")
                if column in frame.columns
            ),
            None,
        )
        # The frontend's Matches/Competition-page code reads `match.stage`
        # (matches_frame's own column is aliased to `competition_stage` for
        # older generic consumers like _champion()) — alias it back so both
        # naming conventions resolve to the same value.
        if stage_column and "stage" not in frame.columns:
            frame["stage"] = frame[stage_column]
        if "match_date" in frame.columns:
            local_dates = pd.to_datetime(frame["match_date"], utc=True, errors="coerce").dt.tz_convert(HOME_TIMEZONE)
            frame["local_date"] = local_dates.dt.date.astype(str).where(local_dates.notna(), None)
            # Source parquet/substrate order isn't guaranteed chronological (StatsBomb
            # editions in particular come back in an arbitrary order) — the calendar
            # groups rows by date/stage in whatever order `items` arrives, so this must
            # be sorted here rather than relying on the frontend.
            frame = frame.assign(_kickoff_sort=local_dates).sort_values(
                "_kickoff_sort", kind="stable", na_position="last"
            ).drop(columns="_kickoff_sort")
        distribution = []
        if stage_column:
            distribution = [
                {
                    "stage": str(stage),
                    "stage_label": self._STAGE_LABELS.get(str(stage), str(stage)),
                    "matches": int(count),
                }
                for stage, count in frame[stage_column]
                .fillna("Não informada")
                .value_counts()
                .items()
            ]
        goals = None
        if {"home_score", "away_score"}.issubset(frame.columns):
            scores = frame[["home_score", "away_score"]].apply(
                pd.to_numeric, errors="coerce"
            )
            goals = float(scores.sum().sum()) if not scores.empty else None
        finished = (
            int(frame[["home_score", "away_score"]].notna().all(axis=1).sum())
            if {"home_score", "away_score"}.issubset(frame.columns)
            else None
        )
        groups = sorted({str(v) for v in frame.get("group_name", pd.Series(dtype=object)).dropna()})
        teams = sorted({
            str(v)
            for column in ("home_team", "away_team")
            if column in frame.columns
            for v in frame[column].dropna()
        })
        dates = sorted({str(v) for v in frame.get("local_date", pd.Series(dtype=object)).dropna()})
        return {
            "year": year,
            "available": available,
            "summary": {
                "matches": len(frame),
                "finished": finished,
                "upcoming": (len(frame) - finished) if finished is not None else None,
                "goals": int(goals) if goals is not None else None,
                "goals_per_match": (
                    round(goals / len(frame), 2)
                    if goals is not None and len(frame)
                    else None
                ),
            },
            "stage_distribution": distribution,
            "filters": {"groups": groups, "teams": teams, "dates": dates},
            "items": self._records(frame),
            "notice": None if available else "Dados de partidas ausentes.",
        }

    @staticmethod
    def _numeric_total(frame: pd.DataFrame, column: str) -> float | int | None:
        if frame.empty or column not in frame.columns:
            return None
        total = pd.to_numeric(frame[column], errors="coerce").sum(min_count=1)
        if pd.isna(total):
            return None
        return int(total) if float(total).is_integer() else round(float(total), 2)

    def shots(self, year: int) -> dict[str, Any]:
        if self._gold_cutover_active(year):
            return self._gold_or_unavailable(
                year,
                "shots",
                extra={
                    "summary": {},
                    "shot_map": [],
                    "player_leaders": [],
                    "team_summary": [],
                    "xg_flow": [],
                    "breakdowns": {},
                    "items": [],
                },
            )
        if self._has_thestatsapi(year):
            payload = self._gold_payload(year, "shots")
            if payload is not None:
                return payload
            return self.thestatsapi.shots(year)
        frame = self._gold_shots_frame(year)
        if frame.empty:
            frame = self._for_year(
                self._read_parquet(
                    "gold/world_cup/gold_player_shots/"
                    "gold_player_shots.parquet"
                ),
                year,
            )
        if frame.empty:
            thestatsapi_shots = self.thestatsapi.shots(year)
            if thestatsapi_shots["available"]:
                return thestatsapi_shots
            return {
                "year": year,
                "available": False,
                "summary": {},
                "items": [],
                "notice": "Finalizações granulares ausentes para esta edição.",
            }

        # Penalty-shootout kicks (StatsBomb period 5) are not shots/goals/xG of the
        # match: every aggregate below (leaders, breakdowns, xG flow, summary) runs
        # on match play only. The kicks are still exposed, separately, as
        # `shootout_shots` so the penalty diagram can draw them.
        frame, shootout_frame = self._split_shootout_shots(frame)
        frame = frame.assign(minute_label=_minute_label_column(frame))
        shootout_frame = shootout_frame.assign(minute_label=None)
        numeric_xg = pd.to_numeric(
            frame.get("statsbomb_xg", pd.Series(dtype=float)),
            errors="coerce",
        )
        goals = pd.Series(False, index=frame.index)
        if "is_goal" in frame.columns:
            goals = frame["is_goal"].fillna(False).astype(bool)
        map_columns = [
            column
            for column in (
                "shot_id",
                "match_id",
                "match_date",
                "competition_stage",
                "home_team",
                "away_team",
                "home_score",
                "away_score",
                "team_name",
                "player_name",
                "minute",
                "x",
                "y",
                "statsbomb_xg",
                "shot_outcome",
                "body_part",
                "shot_type",
                "is_goal",
                "is_on_target",
                "is_penalty",
                "shot_end_y",
                "shot_end_z",
                "period",
                "minute_label",
            )
            if column in frame.columns
        ]
        player_group_columns = [
            column for column in ("player_name", "team_name") if column in frame.columns
        ]
        player_leaders: list[dict[str, Any]] = []
        if player_group_columns:
            aggregation: dict[str, tuple[str, str]] = {}
            if "shot_id" in frame.columns:
                aggregation["shots"] = ("shot_id", "count")
            else:
                frame = frame.assign(_shot_count=1)
                aggregation["shots"] = ("_shot_count", "sum")
            if "is_goal" in frame.columns:
                aggregation["goals"] = ("is_goal", "sum")
            if "statsbomb_xg" in frame.columns:
                aggregation["xg"] = ("statsbomb_xg", "sum")
            leaders = frame.groupby(player_group_columns, as_index=False).agg(
                **aggregation
            )
            player_leaders = self._records(
                leaders.sort_values(
                    [column for column in ("goals", "xg", "shots") if column in leaders],
                    ascending=False,
                ).head(12)
            )

        breakdowns = {}
        for column in ("body_part", "shot_type", "play_pattern", "shot_outcome"):
            if column in frame.columns:
                breakdowns[column] = [
                    {"label": str(label), "value": int(value)}
                    for label, value in frame[column]
                    .fillna("Não informado")
                    .value_counts()
                    .items()
                ]

        team_summary: list[dict[str, Any]] = []
        if "team_name" in frame.columns:
            aggregation = {"shots": ("team_name", "size")}
            if "is_goal" in frame.columns:
                aggregation["goals"] = ("is_goal", "sum")
            if "is_on_target" in frame.columns:
                aggregation["shots_on_target"] = ("is_on_target", "sum")
            if "statsbomb_xg" in frame.columns:
                aggregation["xg"] = ("statsbomb_xg", "sum")
            grouped = frame.groupby("team_name", as_index=False).agg(
                **aggregation
            )
            team_summary = self._records(
                grouped.sort_values(
                    [column for column in ("xg", "goals", "shots") if column in grouped],
                    ascending=False,
                )
            )

        xg_flow: list[dict[str, Any]] = []
        if {
            "team_name",
            "statsbomb_xg",
            "minute",
        }.issubset(frame.columns):
            flow_columns = [
                column
                for column in (
                    "match_id",
                    "home_team",
                    "away_team",
                    "team_name",
                    "minute",
                    "second",
                    "statsbomb_xg",
                    "is_goal",
                    "period",
                    "minute_label",
                )
                if column in frame.columns
            ]
            flow = frame[flow_columns].copy()
            flow["minute"] = pd.to_numeric(flow["minute"], errors="coerce")
            flow["statsbomb_xg"] = pd.to_numeric(
                flow["statsbomb_xg"], errors="coerce"
            )
            flow = flow.dropna(subset=["minute", "statsbomb_xg"])
            sort_columns = [
                column for column in ("minute", "second") if column in flow.columns
            ]
            flow = flow.sort_values(sort_columns)
            flow_groups = [
                column
                for column in ("match_id", "team_name")
                if column in flow.columns
            ]
            flow["cumulative_xg"] = flow.groupby(flow_groups)[
                "statsbomb_xg"
            ].cumsum()
            xg_flow = self._records(flow)

        return {
            "year": year,
            "available": True,
            "summary": {
                "shots": len(frame),
                "goals": int(goals.sum()),
                "xg": float(numeric_xg.sum()) if not numeric_xg.empty else None,
                "players": (
                    int(frame["player_name"].nunique())
                    if "player_name" in frame.columns
                    else None
                ),
            },
            "shot_map": self._records(frame[map_columns])
            if map_columns
            else [],
            "shootout_shots": self._records(shootout_frame[map_columns])
            if map_columns and not shootout_frame.empty
            else [],
            "player_leaders": player_leaders,
            "team_summary": team_summary,
            "xg_flow": xg_flow,
            "breakdowns": breakdowns,
            "items": self._records(frame.head(500)),
            "notice": (
                "A tabela exibe até 500 finalizações; os indicadores usam "
                "todas as linhas da edição."
            ),
        }

    def thestatsapi_match(self, year: int) -> dict[str, Any]:
        if self._gold_cutover_active(year):
            return self._gold_or_unavailable(year, "thestatsapi_match")
        payload = self._gold_payload(year, "thestatsapi_match")
        if payload is not None:
            return payload
        return self.thestatsapi.opening_match(year)

    def profiles(self, year: int) -> dict[str, Any]:
        if self._gold_cutover_active(year):
            return self._gold_or_unavailable(
                year,
                "profiles",
                extra={"players": [], "teams": [], "filters": {}},
            )
        if self._has_thestatsapi(year):
            payload = self._gold_payload(year, "profiles")
            if payload is not None:
                return payload
            return self.thestatsapi.profiles(year)
        generic = self._generic_profiles(year)
        if generic is not None:
            return generic
        return {
            "year": year,
            "available": False,
            "players": [],
            "teams": [],
            "notice": "Perfis detalhados ainda não estão disponíveis para esta edição.",
        }

    def _generic_profiles(self, year: int) -> dict[str, Any] | None:
        """List-level counterpart the Perfil selector reads before drilling
        into `_generic_player_detail`/`_generic_team_detail` — same
        players_agg/teams_agg substrate, just unfiltered."""
        players_agg = self._gold_substrate_frame(year, "players_agg")
        teams_agg = self._gold_substrate_frame(year, "teams_agg")
        if players_agg.empty and teams_agg.empty:
            return None
        players = self._records(players_agg)
        teams = self._records(teams_agg)
        return {
            "year": year,
            "available": bool(players or teams),
            "players": players,
            "teams": teams,
            "filters": {
                "player_teams": sorted({p["team_name"] for p in players if p.get("team_name")}),
                "positions": sorted({p["position"] for p in players if p.get("position")}),
                "position_groups": [],
                "inferred_positions": [],
                "groups": sorted({t["group_name"] for t in teams if t.get("group_name")}),
            },
            "notice": None,
        }

    def match_detail(self, year: int, match_id: str) -> dict[str, Any]:
        if self._gold_cutover_active(year):
            return self._gold_or_unavailable(
                year,
                "match_detail",
                entity_id=match_id,
                notice="Partida não encontrada no recorte publicado.",
            )
        if self._has_thestatsapi(year):
            payload = self._gold_payload(year, "match_detail", entity_id=match_id)
            if payload is not None:
                return payload
            return self.thestatsapi.match_detail(year, match_id)
        generic = self._generic_match_detail(year, match_id)
        if generic is not None:
            return generic
        return {
            "year": year,
            "available": False,
            "notice": "Detalhe de partida disponível apenas para partidas com estatísticas preparadas.",
        }

    def player_detail(
        self,
        year: int,
        player_id: str,
        scope: str = "all",
        match_id: str | None = None,
    ) -> dict[str, Any]:
        payload = self._player_detail_payload(year, player_id, scope=scope, match_id=match_id)
        if payload.get("available"):
            payload["other_editions"] = self.other_editions_for_player(year, player_id)
        return payload

    def other_editions_for_player(self, year: int, player_id: str) -> list[dict[str, Any]]:
        """Every other (edition_year, player_id) this player is known under —
        their own internal_id's other editions (free within one source, see
        GoldPayloadRepository.other_edition_appearances) plus any
        human-confirmed cross-source link (core.player_identity_links).
        Empty for old fakes/test doubles that predate this method — same
        defensive idiom as `_gold_cutover_active`'s `has_payloads` check."""
        if not self.gold_enabled:
            return []
        identity_lookup = getattr(self.gold_payloads, "identity_for", None)
        appearances_lookup = getattr(self.gold_payloads, "other_edition_appearances", None)
        if identity_lookup is None or appearances_lookup is None:
            return []
        identity = identity_lookup("player", player_id)
        if not identity:
            return []
        appearances = appearances_lookup(identity["internal_id"])
        return [
            appearance
            for appearance in appearances
            if not (
                appearance.get("edition_year") == year
                and str(appearance.get("player_id")) == str(player_id)
            )
        ]

    def _player_detail_payload(
        self,
        year: int,
        player_id: str,
        scope: str = "all",
        match_id: str | None = None,
    ) -> dict[str, Any]:
        if self._gold_cutover_active(year):
            payload_scope = f"match:{match_id}" if scope == "match" and match_id else scope
            return self._gold_or_unavailable(
                year,
                "player_detail",
                entity_id=player_id,
                scope=payload_scope,
                notice="Não há dados do jogador neste recorte.",
                extra={"context": {"scope": scope, "match_id": match_id}},
            )
        if self._has_thestatsapi(year):
            payload_scope = f"match:{match_id}" if scope == "match" and match_id else scope
            payload = self._gold_payload(
                year,
                "player_detail",
                entity_id=player_id,
                scope=payload_scope,
            )
            if payload is not None:
                return payload
            return self.thestatsapi.player_detail(
                year,
                player_id,
                scope=scope,
                match_id=match_id,
            )
        generic = self._generic_player_detail(year, player_id, scope=scope, match_id=match_id)
        if generic is not None:
            return generic
        return {
            "year": year,
            "available": False,
            "notice": "Detalhe de jogador disponível apenas quando há estatísticas preparadas.",
        }

    def team_detail(self, year: int, team_id: str) -> dict[str, Any]:
        if self._gold_cutover_active(year):
            return self._gold_or_unavailable(
                year,
                "team_detail",
                entity_id=team_id,
                notice="Seleção não encontrada no recorte publicado.",
            )
        if self._has_thestatsapi(year):
            payload = self._gold_payload(year, "team_detail", entity_id=team_id)
            if payload is not None:
                return payload
            return self.thestatsapi.team_detail(year, team_id)
        generic = self._generic_team_detail(year, team_id)
        if generic is not None:
            return generic
        return {
            "year": year,
            "available": False,
            "notice": "Detalhe de seleção disponível apenas quando há estatísticas preparadas.",
        }

    @staticmethod
    def _with_stage_alias(frame: pd.DataFrame) -> pd.DataFrame:
        if "competition_stage" in frame.columns and "stage" not in frame.columns:
            frame = frame.copy()
            frame["stage"] = frame["competition_stage"]
        return frame

    def _generic_action_events(self, year: int, match_id: str) -> list[dict[str, Any]]:
        """`gold.match_events` rows for one match, flattened for direct field
        access — shared by `_generic_match_detail` (pass map/action map/
        momentum/`_generic_stats_comparison`) and `pressure_events` (the
        matplotlib pressure map, phase E5) so both read `under_pressure`/
        `duel_type` the same way instead of re-deriving them from `payload`."""
        match_events = self._gold_substrate_frame(year, "match_events", match_id)
        if match_events.empty or "match_id" not in match_events.columns:
            return []
        # `under_pressure` (Pass only) / `duel_type` (Duel only) ride inside
        # `payload` (see build_match_event_rows) — flattened here so callers
        # can filter on them without reaching into nested dicts, same
        # precedent as `_gold_shots_frame`.
        if "payload" in match_events.columns:
            match_events = match_events.copy()
            match_events["under_pressure"] = match_events["payload"].apply(
                lambda v: (v or {}).get("under_pressure") if isinstance(v, dict) else None
            )
            match_events["duel_type"] = match_events["payload"].apply(
                lambda v: (v or {}).get("duel_type") if isinstance(v, dict) else None
            )
        selected = match_events[match_events["match_id"].astype(str) == str(match_id)].copy()
        selected["minute_label"] = _minute_label_column(selected)
        return self._records(selected)

    def pressure_events(self, year: int, match_id: str) -> dict[str, Any] | None:
        """Feeds the matplotlib pressure-map PNG endpoint (phase E5) —
        just the home/away team names plus each `Pressure` event's own
        (x, y), no other match_detail machinery needed."""
        matches = self._with_stage_alias(self.matches_frame(year))
        if matches.empty or "match_id" not in matches.columns:
            return None
        row = matches[matches["match_id"].astype(str) == str(match_id)]
        if row.empty:
            return None
        match = self._records(row)[0]
        events = self._generic_action_events(year, match_id)
        pressures = [
            {"team_name": event.get("team_name"), "x": number(event.get("x")), "y": number(event.get("y"))}
            for event in events
            if event.get("event_type") == "Pressure" and number(event.get("x")) is not None and number(event.get("y")) is not None
        ]
        return {
            "home_team": match.get("home_team"),
            "away_team": match.get("away_team"),
            "pressures": pressures,
        }

    def _generic_match_detail(self, year: int, match_id: str) -> dict[str, Any] | None:
        """Builds a match_detail payload for editions with a substrate (StatsBomb)
        but no pre-computed rich payload — reuses the same fields/shapes the
        thestatsapi-only renderTheStatsApiMatch already knows how to draw
        (match/players/shot_map/xg_flow), just sourced from gold.matches +
        gold.match_players + the existing shots() aggregation instead of
        thestatsapi's bronze bundles. Lineups/discrete events aren't available
        in this substrate, so those sections stay empty — the renderer already
        degrades those gracefully (matchMoments falls back to match.goals,
        lineupPanel no-ops on a missing side). `stats_comparison`/
        `comparison_bars`/`match_story` reuse TheStatsAPI's own (already
        stateless) `_comparison_bars`/`_match_story` — see
        `_generic_stats_comparison`."""
        matches = self._with_stage_alias(self.matches_frame(year))
        if matches.empty or "match_id" not in matches.columns:
            return None
        row = matches[matches["match_id"].astype(str) == str(match_id)]
        if row.empty:
            return None
        match = self._records(row)[0]

        shots_payload = self.shots(year)
        shot_map = [shot for shot in shots_payload.get("shot_map", []) if str(shot.get("match_id")) == str(match_id)]
        xg_flow = [item for item in shots_payload.get("xg_flow", []) if str(item.get("match_id")) == str(match_id)]
        shootout_shots = [
            shot for shot in shots_payload.get("shootout_shots", []) if str(shot.get("match_id")) == str(match_id)
        ]
        # A shootout only happens after extra time; a match decided in extra time is the other case.
        match["went_to_extra_time"] = match.get("decided_by") in ("extra_time", "penalties")
        # matchMoments() synthesizes a goal timeline from match.goals when no
        # discrete event log exists (see reconciledMatchEvents in app.js).
        match["goals"] = [
            {
                **dict(zip(("minute", "extra_time", "minute_label"), statsbomb_minute_parts(shot.get("minute"), shot.get("period")))),
                "team_name": shot.get("team_name"),
                "player_name": shot.get("player_name"),
                "xg": shot.get("statsbomb_xg"),
                "is_own_goal": False,
            }
            for shot in shot_map
            if shot.get("is_goal")
        ]

        match_players = self._gold_substrate_frame(year, "match_players", match_id)
        players: list[dict[str, Any]] = []
        mine = match_players.iloc[0:0]
        if not match_players.empty and "match_id" in match_players.columns:
            mine = match_players[match_players["match_id"].astype(str) == str(match_id)]
            players = self._records(mine)

        players = self._generic_apply_match_player_radar(year, players)
        top_impacts = self._generic_top_impacts(players)

        # Event-level feed (pass/carry/pressure/duel/interception/recovery/
        # block/clearance, one row per event) — powers the pass map, the
        # per-player action map, and momentum's pressing/progression series.
        # gold.match_players/match_shots are per-match *aggregates*; this is
        # the only gold table with real per-event granularity (StatsBomb
        # parity redesign, phase C).
        action_events = self._generic_action_events(year, match_id)
        # Own goals are not shots: StatsBomb logs them as "Own Goal Against" (the player who scored it, on the
        # team that conceded). Keep them out of the action feed and merge them into the goal list, credited to
        # the opponent — otherwise 30 matches showed a score that disagreed with the goals listed under it.
        own_goal_events = [event for event in action_events if event.get("event_type") == "Own Goal Against"]
        if own_goal_events:
            action_events = [event for event in action_events if event.get("event_type") != "Own Goal Against"]
            match["goals"] = self._merge_own_goals(match, shot_map, own_goal_events)

        stats_comparison = self._generic_stats_comparison(match, mine, shot_map, action_events)
        comparison_bars = self.thestatsapi._comparison_bars(match, stats_comparison)
        # `_match_story` reads `shot.get("xg")` — this substrate's shot_map only
        # carries `statsbomb_xg` (see `shots()`'s `map_columns`), so alias it
        # here rather than touching the shared, source-agnostic function.
        # The story prints "aos 23'": hand it the match-sheet minute, not the raw elapsed-clock one.
        story_shots = [
            {
                **shot,
                "xg": shot.get("xg", shot.get("statsbomb_xg")),
                "minute": statsbomb_minute_parts(shot.get("minute"), shot.get("period"))[0] or shot.get("minute"),
            }
            for shot in shot_map
        ]
        match_story = self.thestatsapi._match_story(match, stats_comparison, players, story_shots)
        match_story = match_story + self._generic_tactical_notes(match, stats_comparison)
        momentum = self._generic_momentum(match, shot_map, action_events)

        # Per-period "Visão geral" breakdown (1º/2º tempo, prorrogação) for
        # the frontend's period toggle — computed once here so switching
        # periods client-side needs no extra request, same pattern as
        # momentum's 4-mode toggle. "all" mirrors `stats_comparison` exactly.
        periods_present = sorted(
            {
                int(p)
                for p in (number(e.get("period")) for e in action_events)
                if p is not None
            }
            | {int(p) for p in (number(s.get("period")) for s in shot_map) if p is not None}
        )
        stats_comparison_by_period = {"all": stats_comparison}
        for period in periods_present:
            stats_comparison_by_period[str(period)] = self._generic_stats_comparison(
                match, mine, shot_map, action_events, period=period
            )

        return {
            "year": year,
            "available": True,
            "match": match,
            "players": players,
            "shot_map": shot_map,
            "shootout_shots": shootout_shots,
            "xg_flow": xg_flow,
            "lineups": {},
            "events": [],
            "action_events": action_events,
            "stats_comparison": stats_comparison,
            "stats_comparison_by_period": stats_comparison_by_period,
            "comparison_bars": comparison_bars,
            "match_story": match_story,
            "momentum": momentum,
            "top_impacts": top_impacts,
            "notice": None,
        }

    @staticmethod
    def _merge_own_goals(
        match: dict[str, Any], shot_map: list[dict[str, Any]], own_goal_events: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """`match["goals"]` (open-play/penalty goals from the shot map) + own goals, in match order.

        The own goal counts for the OPPONENT of the player's team (`team_name` there is the team that conceded)
        and is flagged `is_own_goal` so the UI writes "(contra)" and gives no xG."""
        home, away = match.get("home_team"), match.get("away_team")
        goals: list[tuple[tuple[float, float], dict[str, Any]]] = []
        for shot in shot_map:
            if not shot.get("is_goal"):
                continue
            order = (number(shot.get("period")) or 0, number(shot.get("minute")) or 0)
            goals.append((order, {
                **dict(zip(("minute", "extra_time", "minute_label"), statsbomb_minute_parts(shot.get("minute"), shot.get("period")))),
                "team_name": shot.get("team_name"),
                "player_name": shot.get("player_name"),
                "xg": shot.get("statsbomb_xg"),
                "is_own_goal": False,
            }))
        for event in own_goal_events:
            conceding = event.get("team_name")
            beneficiary = away if conceding == home else home
            order = (number(event.get("period")) or 0, number(event.get("minute")) or 0)
            goals.append((order, {
                **dict(zip(("minute", "extra_time", "minute_label"), statsbomb_minute_parts(event.get("minute"), event.get("period")))),
                "team_name": beneficiary,
                "player_name": event.get("player_name"),
                "xg": None,
                "is_own_goal": True,
            }))
        goals.sort(key=lambda item: item[0])
        return [goal for _, goal in goals]

    _RADAR_RATE_METRICS = {"pass_accuracy", "pressured_pass_accuracy", "long_pass_accuracy", "save_percentage", "xg_per_shot"}
    _RADAR_METRIC_NAMES = {
        metric
        for config in (OUTFIELD_RADAR_CONFIG, GOALKEEPER_RADAR_CONFIG)
        for weights in config.values()
        for metric in weights
    }

    @classmethod
    def _per90_transform(cls, row: dict[str, Any]) -> dict[str, Any]:
        """Raw season/match totals -> per-90 rates for every radar metric,
        except the ones that are already a ratio (`_RADAR_RATE_METRICS`) or
        `minutes_played` itself. Needed because `gold.players_agg`'s radar
        (materialized once per edition) benchmarks raw season totals against
        other full seasons — comparable there, but meaningless if a single
        match's raw totals were compared against a whole tournament's raw
        totals directly. Aula_Cbf's own "influence_index" benchmarks per-90
        rates for exactly this reason."""
        minutes = number(row.get("minutes_played")) or 0
        transformed = dict(row)
        if minutes <= 0:
            return transformed
        for metric in cls._RADAR_METRIC_NAMES:
            if metric in cls._RADAR_RATE_METRICS or metric == "minutes_played":
                continue
            value = number(row.get(metric))
            if value is None:
                continue
            transformed[metric] = value * 90 / minutes
        return transformed

    def _generic_apply_match_player_radar(
        self, year: int, match_players_rows: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Per-match player radar ("Influência") — live-computed, not the
        same thing as the edition-scope radar already materialized in
        `gold.players_agg` (see `_per90_transform`'s docstring for why raw
        totals don't work here). Reuses `build_reference_distribution`/
        `calculate_player_radar` unchanged, just feeds them per-90-
        transformed rows; `benchmark_position` is borrowed from the
        player's own edition-wide `players_agg` row (an edition-long cohort
        assignment, doesn't need recomputing per match)."""
        if not match_players_rows:
            return match_players_rows
        players_agg = self._gold_substrate_frame(year, "players_agg")
        if players_agg.empty:
            return match_players_rows
        agg_records = self._records(players_agg)
        reference = build_reference_distribution([self._per90_transform(row) for row in agg_records])
        agg_by_player = {str(row.get("player_id")): row for row in agg_records}

        enriched = []
        for row in match_players_rows:
            agg_row = agg_by_player.get(str(row.get("player_id")), {})
            macroposition = radar_profile_group(agg_row) if agg_row else radar_profile_group(row)
            benchmark_position = agg_row.get("benchmark_position") or macroposition
            per90_row = {**self._per90_transform(row), "macroposition": macroposition}
            analytics = calculate_player_radar(per90_row, reference, macroposition, reference_key=benchmark_position)
            enriched.append({
                **row,
                "macroposition": macroposition,
                "profile_score": analytics.get("profile_score"),
                "radar": analytics.get("radar", []),
                "radar_dimensions": analytics.get("dimensions", {}),
            })
        return enriched

    @staticmethod
    def _generic_top_impacts(players: list[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
        """"Top N impactos da partida" — players ranked by the per-match
        radar's `profile_score` (see `_generic_apply_match_player_radar`),
        min. 45 minutes played (same eligibility Aula_Cbf's own
        `_build_top_impacts` uses). Reason text built from each player's
        own already-computed dimension scores, not a new scoring pass."""
        eligible = [player for player in players if (number(player.get("minutes_played")) or 0) >= 45 and player.get("profile_score") is not None]
        ranked = sorted(eligible, key=lambda player: player["profile_score"], reverse=True)[:limit]
        results = []
        for player in ranked:
            dimensions = player.get("radar_dimensions") or {}
            top_dimensions = sorted(
                ((name, info.get("score")) for name, info in dimensions.items() if info.get("score") is not None),
                key=lambda item: item[1],
                reverse=True,
            )[:2]
            score_text = f"{player['profile_score']:.1f}".replace(".", ",")  # pt-BR decimal comma
            reason = (
                f"Influência {score_text}, com destaque em " + " e ".join(name for name, _ in top_dimensions)
                if top_dimensions else f"Influência {score_text}."
            )
            results.append({
                "player_id": player.get("player_id"),
                "player_name": player.get("player_name"),
                "team_name": player.get("team_name"),
                "position": player.get("resolved_position") or player.get("position"),
                "profile_score": player["profile_score"],
                "reason": reason,
            })
        return results

    @staticmethod
    def _generic_momentum(
        match: dict[str, Any],
        shot_map: list[dict[str, Any]],
        action_events: list[dict[str, Any]],
        bucket_minutes: int = 5,
    ) -> dict[str, Any]:
        """Momentum for StatsBomb editions — xG/shots per 5-minute bucket
        from `shot_map` (already built for "Finalizações & xG"), plus
        pressing/progression counts from `gold.match_events` (phase C's new
        event-level table). Matches the reference Aula_Cbf dashboard's own
        momentum model exactly: pure event-count/xG signal, no possession or
        territory model."""
        home, away = match.get("home_team"), match.get("away_team")
        if not home or not away:
            return {"bucket_minutes": bucket_minutes, "buckets": [], "series": {}}
        shot_minutes = [number(shot.get("minute")) or 0 for shot in shot_map]
        event_minutes = [number(event.get("minute")) or 0 for event in action_events]
        final_minute = max([*shot_minutes, *event_minutes, 90])
        bucket_count = math.ceil((final_minute + 1) / bucket_minutes)

        def empty_side() -> dict[str, Any]:
            return {
                "xg": 0.0, "shots": 0, "pressures": 0, "counterpress": 0,
                "progressive_passes": 0, "progressive_carries": 0, "offensive_recoveries": 0,
            }

        buckets = [
            {"start": index * bucket_minutes, "end": (index + 1) * bucket_minutes, "home": empty_side(), "away": empty_side()}
            for index in range(bucket_count)
        ]

        def bucket_index(minute: float) -> int:
            return min(int(minute // bucket_minutes), bucket_count - 1)

        for shot in shot_map:
            team = shot.get("team_name")
            side = "home" if team == home else "away" if team == away else None
            if side is None:
                continue
            index = bucket_index(number(shot.get("minute")) or 0)
            xg = number(shot.get("xg", shot.get("statsbomb_xg"))) or 0.0
            buckets[index][side]["xg"] = round(buckets[index][side]["xg"] + xg, 3)
            buckets[index][side]["shots"] += 1

        for event in action_events:
            team = event.get("team_name")
            side = "home" if team == home else "away" if team == away else None
            if side is None:
                continue
            index = bucket_index(number(event.get("minute")) or 0)
            bucket_side = buckets[index][side]
            event_type = event.get("event_type")
            if event_type == "Pressure":
                bucket_side["pressures"] += 1
            if event.get("counterpress"):
                bucket_side["counterpress"] += 1
            if event_type == "Pass" and event.get("progressive"):
                bucket_side["progressive_passes"] += 1
            elif event_type == "Carry" and event.get("progressive"):
                bucket_side["progressive_carries"] += 1
            elif event_type == "Ball Recovery" and event.get("completed") and (number(event.get("x")) or 0) >= 80:
                bucket_side["offensive_recoveries"] += 1

        return {
            "bucket_minutes": bucket_minutes,
            "buckets": buckets,
            "series": {
                "xg": ["xg"],
                "shots": ["shots"],
                "pressure": ["pressures", "counterpress"],
                "progression": ["progressive_passes", "progressive_carries", "offensive_recoveries"],
            },
        }

    @staticmethod
    def _generic_stats_comparison(
        match: dict[str, Any],
        match_players: pd.DataFrame,
        shot_map: list[dict[str, Any]],
        action_events: list[dict[str, Any]] | None = None,
        period: int | None = None,
    ) -> list[dict[str, Any]]:
        """StatsBomb counterpart to `TheStatsApiBronzeService._stats_comparison` —
        same `{metric, section, <home_team>: value, <away_team>: value}` row
        shape, so the shared `_match_story`/`_comparison_bars` and the
        frontend's `matchOverview` all work unmodified. `ball_possession` and
        fouls/cards aren't derivable from this substrate yet (no possession
        sequencing or foul/card aggregation) — `matchOverview` already drops
        metrics/groups that don't resolve, so they're just absent.

        With `period=None` (the whole-match default), shot-derived metrics
        and passes/accurate_passes/ball_recoveries/tackles/interceptions/
        counterpressures/high_turnovers/passes_under_pressure/ppda all read
        from the whole-match values already precomputed at build time
        (`gold.matches`' home_*/away_* pressing columns, `gold.match_players`'
        per-match aggregates) — unchanged from before phase E3, byte-for-byte
        the same numbers.

        With a `period` given (1=1º tempo, 2=2º tempo, 3-4=prorrogação,
        5=pênaltis), those same metrics are instead recomputed *live* from
        `action_events`/`shot_map` (both now carry a `period` field — see
        `build_match_event_rows`/`build_match_shot_rows`), duplicating the
        formulas `src/statsbomb/serving.py`'s `_team_pressing_aggregates`/
        `_event_per90_aggregates` use at build time — a deliberate tradeoff
        (some logic lives in two places) to keep "Visão geral" itself
        genuinely period-filterable without a live event-index. `tackles`
        can't be recomputed this way (`gold.match_events` doesn't carry
        `duel_type` outside `payload`'s Duel-only reading, which only
        disambiguates *which* duel — StatsBomb's per-tackle-only aggregate
        needs the same field, now available in `payload.duel_type`, so it
        *is* included below alongside `passes_under_pressure` via
        `payload.under_pressure`)."""
        home, away = match.get("home_team"), match.get("away_team")
        if not home or not away:
            return []
        rows: list[dict[str, Any]] = []

        def add(metric: str, section: str, home_value: Any, away_value: Any) -> None:
            if home_value is None and away_value is None:
                return
            rows.append({"metric": metric, "section": section, home: home_value, away: away_value})

        events = action_events or []
        if period is not None:
            shot_map = [s for s in shot_map if number(s.get("period")) == period]
            events = [e for e in events if number(e.get("period")) == period]

        if period is None:
            home_xg, away_xg = number(match.get("home_xg")), number(match.get("away_xg"))
            home_shots, away_shots = number(match.get("home_shots")), number(match.get("away_shots"))
        else:
            home_xg = round(sum(number(s.get("statsbomb_xg")) or 0.0 for s in shot_map if s.get("team_name") == home), 3)
            away_xg = round(sum(number(s.get("statsbomb_xg")) or 0.0 for s in shot_map if s.get("team_name") == away), 3)
            home_shots = sum(1 for s in shot_map if s.get("team_name") == home)
            away_shots = sum(1 for s in shot_map if s.get("team_name") == away)
        add("expected_goals", "overview", home_xg, away_xg)
        add("total_shots", "overview", home_shots, away_shots)

        on_target: dict[str, int] = {}
        for shot in shot_map:
            if shot.get("is_on_target"):
                team = shot.get("team_name")
                on_target[team] = on_target.get(team, 0) + 1
        add(
            "shots_on_target", "shots",
            on_target.get(home, 0) if home_shots is not None else None,
            on_target.get(away, 0) if away_shots is not None else None,
        )

        if period is None and not match_players.empty and "team_name" in match_players.columns:
            columns = [
                c for c in ("passes", "accurate_passes", "recoveries", "tackles", "interceptions", "counterpressures")
                if c in match_players.columns
            ]
            sums = match_players.groupby("team_name")[columns].sum() if columns else pd.DataFrame()

            def total(team: Any, column: str) -> float | None:
                return number(sums.loc[team, column]) if team in sums.index and column in sums.columns else None

            add("passes", "overview", total(home, "passes"), total(away, "passes"))
            add("accurate_passes", "overview", total(home, "accurate_passes"), total(away, "accurate_passes"))
            add("ball_recoveries", "defending", total(home, "recoveries"), total(away, "recoveries"))
            add("tackles", "defending", total(home, "tackles"), total(away, "tackles"))
            add("interceptions", "defending", total(home, "interceptions"), total(away, "interceptions"))
            add("counterpressures", "pressing", total(home, "counterpressures"), total(away, "counterpressures"))
        elif period is not None:
            def team_event_count(team: str, predicate: Any) -> int:
                return sum(1 for e in events if e.get("team_name") == team and predicate(e))

            add(
                "passes", "overview",
                team_event_count(home, lambda e: e.get("event_type") == "Pass"),
                team_event_count(away, lambda e: e.get("event_type") == "Pass"),
            )
            add(
                "accurate_passes", "overview",
                team_event_count(home, lambda e: e.get("event_type") == "Pass" and e.get("completed")),
                team_event_count(away, lambda e: e.get("event_type") == "Pass" and e.get("completed")),
            )
            add(
                "ball_recoveries", "defending",
                team_event_count(home, lambda e: e.get("event_type") == "Ball Recovery" and e.get("completed")),
                team_event_count(away, lambda e: e.get("event_type") == "Ball Recovery" and e.get("completed")),
            )
            add(
                "tackles", "defending",
                team_event_count(home, lambda e: e.get("event_type") == "Duel" and e.get("duel_type") == "Tackle"),
                team_event_count(away, lambda e: e.get("event_type") == "Duel" and e.get("duel_type") == "Tackle"),
            )
            add(
                "interceptions", "defending",
                team_event_count(home, lambda e: e.get("event_type") == "Interception"),
                team_event_count(away, lambda e: e.get("event_type") == "Interception"),
            )
            add(
                "counterpressures", "pressing",
                team_event_count(home, lambda e: bool(e.get("counterpress"))),
                team_event_count(away, lambda e: bool(e.get("counterpress"))),
            )

        if period is None:
            # Pressing metrics — computed once at build time in
            # src/statsbomb/serving.py::build_match_rows (event-location based:
            # high turnovers, passes under pressure, PPDA), stored directly on
            # gold.matches' home_*/away_* columns, same pattern as home_xg/away_xg.
            add(
                "high_turnovers", "pressing",
                number(match.get("home_high_turnovers")), number(match.get("away_high_turnovers")),
            )
            add(
                "passes_under_pressure", "pressing",
                number(match.get("home_passes_under_pressure")), number(match.get("away_passes_under_pressure")),
            )
            add("ppda", "pressing", number(match.get("home_ppda")), number(match.get("away_ppda")))
        else:
            defensive_types = {"Interception", "Duel", "Block", "Ball Recovery"}
            defensive_zone48_types = defensive_types | {"Pressure"}

            def high_turnovers(team: str) -> int:
                return team_event_count(
                    team, lambda e: e.get("event_type") in defensive_types and (number(e.get("x")) or 0) >= 80
                )

            def defensive_zone48(team: str) -> int:
                return team_event_count(
                    team, lambda e: e.get("event_type") in defensive_zone48_types and (number(e.get("x")) or 0) >= 48
                )

            def completed_passes_zone72(team: str) -> int:
                return team_event_count(
                    team,
                    lambda e: e.get("event_type") == "Pass" and e.get("completed") and (number(e.get("x")) or 0) <= 72,
                )

            def passes_under_pressure(team: str) -> int:
                return team_event_count(
                    team, lambda e: e.get("event_type") == "Pass" and bool(e.get("under_pressure"))
                )

            home_zone48, away_zone48 = defensive_zone48(home), defensive_zone48(away)
            home_zone72, away_zone72 = completed_passes_zone72(home), completed_passes_zone72(away)
            add("high_turnovers", "pressing", high_turnovers(home), high_turnovers(away))
            add("passes_under_pressure", "pressing", passes_under_pressure(home), passes_under_pressure(away))
            # PPDA: a team's own pressing intensity is measured by how few
            # passes it *lets the opponent* complete in its own defensive
            # two-thirds — home's PPDA divides away's completed-zone72
            # passes by home's own defensive actions (same formula as
            # build_match_rows).
            add(
                "ppda", "pressing",
                round(away_zone72 / home_zone48, 2) if home_zone48 else None,
                round(home_zone72 / away_zone48, 2) if away_zone48 else None,
            )
        return rows

    def _generic_tactical_notes(
        self, match: dict[str, Any], stats_comparison: list[dict[str, Any]]
    ) -> list[str]:
        """Rule-based pressing notes appended to `match_story` for StatsBomb
        editions — same trigger pattern as the reference Aula_Cbf dashboard's
        tactical-notes generator (a gap in a pressing metric names the
        leader), adapted to the metrics this substrate actually has: no xA
        for StatsBomb (stays NULL, see src/statsbomb/serving.py's module
        docstring), so PPDA/counterpress/high-turnovers gaps stand in."""
        home, away = match.get("home_team"), match.get("away_team")
        if not home or not away:
            return []
        by_metric = {row.get("metric"): row for row in stats_comparison}
        fmt = self.thestatsapi._pt_br_number

        def values(metric: str) -> tuple[float, float] | None:
            row = by_metric.get(metric)
            if not row:
                return None
            left, right = number(row.get(home)), number(row.get(away))
            if left is None or right is None:
                return None
            return left, right

        notes: list[str] = []

        ppda = values("ppda")
        if ppda and ppda[0] != ppda[1]:
            team = home if ppda[0] < ppda[1] else away
            value, other = ppda if team == home else (ppda[1], ppda[0])
            notes.append(f"{team} marcou com mais intensidade: PPDA de {fmt(value)} contra {fmt(other)} do adversário.")

        counterpress = values("counterpressures")
        if counterpress and abs(counterpress[0] - counterpress[1]) >= 3:
            team = home if counterpress[0] > counterpress[1] else away
            value, other = counterpress if team == home else (counterpress[1], counterpress[0])
            notes.append(f"{team} liderou o counterpress: {fmt(value)} a {fmt(other)}.")

        turnovers = values("high_turnovers")
        if turnovers and abs(turnovers[0] - turnovers[1]) >= 2:
            team = home if turnovers[0] > turnovers[1] else away
            value, other = turnovers if team == home else (turnovers[1], turnovers[0])
            notes.append(f"{team} recuperou mais bolas no campo ofensivo: {fmt(value)} a {fmt(other)}.")

        return notes[:3]

    def _generic_team_detail(self, year: int, team_id: str) -> dict[str, Any] | None:
        """team_detail counterpart to `_generic_match_detail` — see its docstring.
        Radar/benchmarks/comparables need cross-edition percentile machinery
        that doesn't exist for this substrate yet, so they're left empty; the
        profile renderer already hides those sections when empty rather than
        showing broken charts."""
        teams_agg = self._gold_substrate_frame(year, "teams_agg")
        if teams_agg.empty or "team_id" not in teams_agg.columns:
            return None
        row = teams_agg[teams_agg["team_id"].astype(str) == str(team_id)]
        if row.empty:
            return None
        team = self._records(row)[0]

        played = team.get("played") or 0

        def per_game(key: str) -> float | None:
            value = team.get(key)
            return round(value / played, 2) if value is not None and played else None

        team["goals_per_game"] = per_game("goals_for")
        team["xg_per_game"] = per_game("xg")
        team["shots_per_game"] = per_game("shots")
        team["goals_against_per_game"] = per_game("goals_against")
        team["xga_per_game"] = per_game("xga")
        goals_for, shots_total, xg_total = team.get("goals_for"), team.get("shots"), team.get("xg")
        team["conversion"] = round(goals_for / shots_total * 100, 1) if goals_for is not None and shots_total else None
        team["goals_minus_xg"] = round(goals_for - xg_total, 2) if goals_for is not None and xg_total is not None else None

        matches = self._with_stage_alias(self.matches_frame(year))
        team_matches: list[dict[str, Any]] = []
        if not matches.empty and {"home_team_id", "away_team_id"}.issubset(matches.columns):
            mine = matches[
                matches["home_team_id"].astype(str).eq(str(team_id))
                | matches["away_team_id"].astype(str).eq(str(team_id))
            ]
            for match in self._records(mine):
                is_home = str(match.get("home_team_id")) == str(team_id)
                team_matches.append({
                    **match,
                    "opponent": match.get("away_team") if is_home else match.get("home_team"),
                    "goals_for": match.get("home_score") if is_home else match.get("away_score"),
                    "goals_against": match.get("away_score") if is_home else match.get("home_score"),
                    "xg_for": match.get("home_xg") if is_home else match.get("away_xg"),
                    "xg_against": match.get("away_xg") if is_home else match.get("home_xg"),
                    "shots_for": match.get("home_shots") if is_home else match.get("away_shots"),
                    "shots_against": match.get("away_shots") if is_home else match.get("home_shots"),
                })
            team_matches.sort(key=lambda item: str(item.get("match_date") or "9999"))

        shots_payload = self.shots(year)
        shot_map = [shot for shot in shots_payload.get("shot_map", []) if shot.get("team_name") == team.get("team_name")]

        return {
            "year": year,
            "available": True,
            "team": team,
            "summary": team,
            "matches": team_matches,
            "shot_map": shot_map,
            "benchmarks": {},
            "radar": [],
            "comparable_teams": [],
            "notice": None,
        }

    def _generic_player_detail(
        self, year: int, player_id: str, *, scope: str = "all", match_id: str | None = None
    ) -> dict[str, Any] | None:
        """player_detail counterpart to `_generic_match_detail` — see its
        docstring. `scope` (group_stage/knockout/match) isn't applied here:
        the aggregate always reflects the whole campaign, since re-aggregating
        per scope would need the same benchmark machinery noted above. The
        context selector still renders, it just doesn't change the numbers
        for these editions yet."""
        players_agg = self._gold_substrate_frame(year, "players_agg")
        if players_agg.empty or "player_id" not in players_agg.columns:
            return None
        row = players_agg[players_agg["player_id"].astype(str) == str(player_id)]
        if row.empty:
            return None
        player = self._records(row)[0]

        # match_shots has no nickname of its own (no `stats` column there),
        # so it always carries the full legal name — match against whichever
        # of full_name/player_name that is, now that players_agg's own
        # player_name may already be the nickname (see _apply_nickname_to_frame).
        shots_payload = self.shots(year)
        player_names = {name for name in (player.get("player_name"), player.get("full_name")) if name}
        shot_map = [shot for shot in shots_payload.get("shot_map", []) if shot.get("player_name") in player_names]

        match_players = self._gold_substrate_frame(year, "match_players")
        match_log: list[dict[str, Any]] = []
        if not match_players.empty and "player_id" in match_players.columns:
            mine = match_players[match_players["player_id"].astype(str) == str(player_id)]
            matches = self._with_stage_alias(self.matches_frame(year))
            matches_by_id = {
                str(item["match_id"]): item for item in self._records(matches)
            } if not matches.empty else {}
            for match_player in self._records(mine):
                match = matches_by_id.get(str(match_player.get("match_id")))
                if not match:
                    continue
                is_home = str(match.get("home_team_id")) == str(match_player.get("team_id"))
                minutes_played = match_player.get("minutes_played") or 0
                match_log.append({
                    "match_id": match_player.get("match_id"),
                    "match": f"{match.get('home_team')} {match.get('home_score')}–{match.get('away_score')} {match.get('away_team')}",
                    "match_date": match.get("match_date"),
                    "stage": match.get("stage"),
                    "group_name": match.get("group_name"),
                    "opponent": match.get("away_team") if is_home else match.get("home_team"),
                    "minutes_played": match_player.get("minutes_played"),
                    "goals": match_player.get("goals"),
                    "xg": match_player.get("xg"),
                    "shots": match_player.get("shots"),
                    "shots_on_target": None,
                    "rating": None,
                    "participated": minutes_played > 0,
                })
            match_log.sort(key=lambda log: str(log.get("match_date") or "9999"))

        return {
            "year": year,
            "available": True,
            "player": player,
            "summary": player,
            "match_log": match_log,
            "shot_map": shot_map,
            "radar": player.get("radar") or [],
            "benchmarks": player.get("benchmarks") or {},
            "comparable_players": [],
            "context": {"scope": scope, "match_id": match_id},
            "notice": None,
        }

    def _collection(
        self, year: int, frame: pd.DataFrame, missing_notice: str
    ) -> dict[str, Any]:
        available = not frame.empty
        return {
            "year": year,
            "available": available,
            "items": self._records(frame),
            "notice": None if available else missing_notice,
        }

    def official_metrics(self, year: int) -> dict[str, Any]:
        if self._gold_cutover_active(year):
            return self._gold_or_unavailable(
                year,
                "official_metrics",
                notice="Métricas oficiais ainda não estão disponíveis para esta edição.",
                extra={
                    "scoreboard": None,
                    "team_comparison": [],
                    "phase_comparison": [],
                    "player_leaders": {},
                    "team_metrics": [],
                    "phases_of_play": [],
                    "player_metrics": [],
                },
            )
        payload = self._gold_payload(year, "official_metrics")
        if payload is not None:
            return payload
        teams = self._read_csv(year, "team_key_statistics.csv")
        phases = self._read_csv(year, "phases_of_play.csv")
        players = self._read_csv(year, "player_metrics.csv")
        available = any(not frame.empty for frame in (teams, phases, players))
        matches = self.matches_frame(year)
        scoreboard = None
        selected_match_id = None
        if not matches.empty:
            match = matches.iloc[0]
            selected_match_id = match.get("match_id")
            scoreboard = {
                key: json_safe(match.get(key))
                for key in (
                    "match_id",
                    "match_date",
                    "group_name",
                    "home_team",
                    "away_team",
                    "home_score",
                    "away_score",
                    "stadium",
                )
                if key in matches.columns
            }

        comparison_teams = teams
        comparison_phases = phases
        comparison_players = players
        if selected_match_id is not None:
            for name, frame in (
                ("teams", teams),
                ("phases", phases),
                ("players", players),
            ):
                if not frame.empty and "match_id" in frame.columns:
                    selected = frame[
                        frame["match_id"].astype(str).eq(str(selected_match_id))
                    ].copy()
                    if name == "teams":
                        comparison_teams = selected
                    elif name == "phases":
                        comparison_phases = selected
                    else:
                        comparison_players = selected

        team_comparison = []
        if not comparison_teams.empty and {
            "team_name",
            "metric_name",
            "value",
        }.issubset(comparison_teams.columns):
            pivot = comparison_teams.pivot_table(
                index=["metric_name", "unit"],
                columns="team_name",
                values="value",
                aggfunc="sum",
            ).reset_index().rename(columns={"metric_name": "metric"})
            pivot.columns.name = None
            if scoreboard:
                home_team = scoreboard.get("home_team")
                away_team = scoreboard.get("away_team")
                pivot["home_value"] = pivot.get(home_team)
                pivot["away_value"] = pivot.get(away_team)
            team_comparison = self._records(pivot)

        phase_comparison = []
        if not comparison_phases.empty and {
            "team_name",
            "phase_name",
            "percentage",
        }.issubset(comparison_phases.columns):
            pivot = comparison_phases.pivot_table(
                index=["possession_state", "phase_name"],
                columns="team_name",
                values="percentage",
                aggfunc="mean",
            ).reset_index()
            pivot.columns.name = None
            if scoreboard:
                home_team = scoreboard.get("home_team")
                away_team = scoreboard.get("away_team")
                pivot["home_value"] = pivot.get(home_team)
                pivot["away_value"] = pivot.get(away_team)
            phase_comparison = self._records(pivot)

        player_leaders = {}
        if not comparison_players.empty and {
            "player_name",
            "team_name",
            "metric_name",
            "value",
        }.issubset(comparison_players.columns):
            for metric in (
                "goals",
                "attempts_at_goal",
                "passes_completed",
                "total_distance_m",
                "top_speed_kmh",
                "tackles_won",
                "possession_regains",
            ):
                selected = comparison_players[
                    comparison_players["metric_name"].eq(metric)
                ].copy()
                if selected.empty:
                    continue
                selected["value"] = pd.to_numeric(
                    selected["value"], errors="coerce"
                )
                player_leaders[metric] = self._records(
                    selected.sort_values("value", ascending=False)[
                        ["player_name", "team_name", "value", "unit"]
                    ].head(10)
                )

        return {
            "year": year,
            "available": available,
            "scoreboard": scoreboard,
            "team_comparison": team_comparison,
            "phase_comparison": phase_comparison,
            "player_leaders": player_leaders,
            "team_metrics": self._records(teams),
            "phases_of_play": self._records(phases),
            "player_metrics": self._records(players),
            "notice": (
                None
                if available
                else "Métricas oficiais ainda não estão disponíveis para esta edição."
            ),
        }

    def availability(self, year: int) -> dict[str, Any]:
        if self._gold_cutover_active(year):
            return self._gold_or_unavailable(
                year,
                "availability",
                extra={"source": "TheStatsAPI", "coverage": {}, "capabilities": []},
            )
        payload = self._gold_payload(year, "availability")
        if payload is not None:
            return payload
        edition = self.edition(year) or {}
        labels = {
            "overview": "Resumo do torneio",
            "competition": "Estrutura da competição",
            "teams": "Métricas de equipes",
            "players": "Métricas de jogadores",
            "matches": "Partidas",
            "shots": "Finalizações granulares",
            "xg": "Expected goals",
            "official_metrics": "Métricas oficiais FIFA",
            "phases_of_play": "Fases de jogo",
            "physical_metrics": "Métricas físicas",
        }
        return {
            "year": year,
            "source": edition.get("source"),
            "coverage": self.coverage(year),
            "capabilities": [
                {
                    "id": key,
                    "label": labels.get(key, key.replace("_", " ").title()),
                    "available": bool(value),
                }
                for key, value in edition.get("capabilities", {}).items()
            ],
        }

    def history(self) -> dict[str, Any]:
        editions = []
        for year in self.years():
            overview = self.overview(year)
            editions.append(
                {
                    "year": year,
                    **overview["summary"],
                    "coverage": overview["coverage"],
                }
            )
        return {
            "default_year": DEFAULT_EDITION,
            "partial_advanced_coverage": any(
                item["coverage"]["partial"] for item in editions
            ),
            "coverage_label": "Amostra histórica avançada parcial",
            "editions": editions,
        }
