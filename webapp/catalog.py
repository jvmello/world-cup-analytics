from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pandas as pd

from .editions import homologated_set


DEFAULT_EDITION = 2026

COMMON_MENUS = (
    ("overview", "Início"),
    ("competition", "Competição"),
    ("matches", "Partidas"),
    ("players", "Jogadores"),
    ("teams", "Seleções"),
)


def _read_years(path: Path, column: str) -> set[int]:
    if not path.exists():
        return set()
    try:
        frame = (
            pd.read_csv(path, usecols=[column])
            if path.suffix == ".csv"
            else pd.read_parquet(path, columns=[column])
        )
    except (OSError, ValueError, KeyError, pd.errors.ParserError):
        return set()
    return {
        int(value)
        for value in frame[column].dropna().tolist()
        if str(value).strip()
    }


def discover_editions(data_root: Path, *, gold_payloads: Any | None = None) -> list[int]:
    years: set[int] = set()
    years |= _read_years(
        data_root
        / "gold/world_cup/gold_match_summary/gold_match_summary.parquet",
        "edition_year",
    )
    years |= _read_years(
        data_root
        / "silver/world_cup/metadata/world_cup_data_availability.parquet",
        "edition_year",
    )
    years |= _read_years(
        data_root
        / "gold/world_cup/gold_tournament_groups/gold_tournament_groups.parquet",
        "edition_year",
    )
    fifa_root = data_root / "silver/fifa_pdf/world_cup"
    if fifa_root.exists():
        years |= {
            int(path.name)
            for path in fifa_root.iterdir()
            if path.is_dir() and path.name.isdigit() and any(path.glob("*.csv"))
        }
    thestatsapi_root = data_root / "bronze/thestatsapi/world_cup"
    if thestatsapi_root.exists():
        years |= {
            int(path.name)
            for path in thestatsapi_root.iterdir()
            if path.is_dir() and path.name.isdigit()
        }
    if gold_payloads is not None:
        years |= {int(row["edition_year"]) for row in gold_payloads.known_editions()}
    return sorted(years, reverse=True)


def _edition_meta(gold_payloads: Any | None) -> dict[int, dict[str, str]]:
    if gold_payloads is None:
        return {}
    meta: dict[int, dict[str, str]] = {}
    for row in gold_payloads.known_editions():
        summary = row.get("summary") or {}
        if not isinstance(summary, dict):
            continue
        year = int(row["edition_year"])
        entry = {}
        if summary.get("competition_label"):
            entry["competition_label"] = summary["competition_label"]
        if summary.get("gender"):
            entry["gender"] = summary["gender"]
        if entry:
            meta[year] = entry
    return meta


def edition_catalog(
    data_root: Path,
    *,
    gold_payload_repository: Any | None = None,
    homologated: Iterable[int] | None = None,
) -> dict[str, Any]:
    editions = []
    allowed = homologated_set(homologated)
    fifa_root = data_root / "silver/fifa_pdf/world_cup"
    thestatsapi_root = data_root / "bronze/thestatsapi/world_cup"
    edition_meta = _edition_meta(gold_payload_repository)
    # Editions with a Postgres gold substrate (gold.edition_summary) but no
    # api_payloads — every StatsBomb edition. player_detail/team_detail now
    # have a generic implementation sourced straight from that substrate
    # (DataService._generic_player_detail/_generic_team_detail), so profile
    # pages work for them too, not just TheStatsAPI's 2026.
    gold_substrate_years = (
        {int(row["edition_year"]) for row in gold_payload_repository.known_editions()}
        if gold_payload_repository is not None
        else set()
    )
    for year in discover_editions(data_root, gold_payloads=gold_payload_repository):
        if year not in allowed:
            # Not homologated (see webapp/editions.py): invisible to the
            # catalog, so every /api/editions/{year}/... route 404s for it.
            continue
        fifa_files = list((fifa_root / str(year)).glob("*.csv"))
        is_fifa = bool(fifa_files)
        has_thestatsapi = any(
            (thestatsapi_root / str(year) / "fixtures").glob(
                "page=*/response.json"
            )
        )
        has_gold_substrate = year in gold_substrate_years and not has_thestatsapi
        capabilities = {
            "overview": True,
            "competition": True,
            "teams": True,
            "players": True,
            "profile": has_thestatsapi or has_gold_substrate,
            "matches": True,
            "shots": (not is_fifa) or has_thestatsapi,
            "xg": (not is_fifa) or has_thestatsapi,
            "events": has_thestatsapi,
            "lineups": has_thestatsapi,
            "player_stats": has_thestatsapi,
            "thestatsapi_match": has_thestatsapi,
            "official_metrics": is_fifa and not has_thestatsapi,
            "phases_of_play": is_fifa and not has_thestatsapi,
            "physical_metrics": is_fifa and not has_thestatsapi,
        }
        if has_thestatsapi:
            menus = [
                {"id": "overview", "label": "Início"},
                {"id": "competition", "label": "Competição"},
                {"id": "matches", "label": "Partidas"},
                {"id": "players", "label": "Jogadores"},
                {"id": "teams", "label": "Seleções"},
                {"id": "profile", "label": "Perfil"},
            ]
        else:
            menus = [{"id": key, "label": label} for key, label in COMMON_MENUS]
            if has_gold_substrate:
                menus.append({"id": "profile", "label": "Perfil"})
            # "Finalizações e xG" (menu `shots`) saiu do menu em 2026-12-05: a página mostrava uma partida
            # isolada por vez. O endpoint /api/editions/{ano}/shots e a capability `shots` continuam.
            if capabilities["official_metrics"]:
                menus.append(
                    {"id": "official_metrics", "label": "Métricas oficiais"}
                )
        editions.append(
            {
                "year": year,
                "is_default": year == DEFAULT_EDITION,
                "source": (
                    "TheStatsAPI"
                    if has_thestatsapi
                    else "FIFA PDF"
                    if is_fifa
                    else "StatsBomb"
                ),
                "coverage_level": (
                    "match_sample"
                    if has_thestatsapi
                    else "official_aggregate"
                    if is_fifa
                    else "event"
                ),
                "competition_label": edition_meta.get(year, {}).get("competition_label", "Copa do Mundo"),
                # Data flag only for now — no gender filter/split in the edition
                # selector yet (deferred until the historical archive covers
                # both genders across every decade, not just 2019/2022/2023).
                "gender": edition_meta.get(year, {}).get("gender", "men"),
                "capabilities": capabilities,
                "menus": menus,
            }
        )
    return {"default_year": DEFAULT_EDITION, "editions": editions}
