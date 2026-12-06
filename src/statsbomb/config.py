"""StatsBomb open data World Cup seasons — one entry per edition ingested.

`competition_id=43` is the Men's FIFA World Cup; `competition_id=72` is the
Women's World Cup (different competition entirely in StatsBomb's catalog).
See docs/statsbomb_catalog.md for the full catalog survey (competition/season
ids, licensing terms) this was derived from.
"""

from __future__ import annotations

from dataclasses import dataclass

MEN_WORLD_CUP = 43
WOMEN_WORLD_CUP = 72

COMPETITION_LABELS = {
    MEN_WORLD_CUP: "Copa do Mundo",
    WOMEN_WORLD_CUP: "Copa do Mundo Feminina",
}


@dataclass(frozen=True)
class StatsBombSeason:
    edition_year: int
    competition_id: int
    season_id: int

    @property
    def competition_label(self) -> str:
        return COMPETITION_LABELS[self.competition_id]

    @property
    def gender(self) -> str:
        return "women" if self.competition_id == WOMEN_WORLD_CUP else "men"


WORLD_CUP_SEASONS = [
    # Men's World Cup (StatsBomb competition_id=43)
    StatsBombSeason(edition_year=2022, competition_id=MEN_WORLD_CUP, season_id=106),
    StatsBombSeason(edition_year=2018, competition_id=MEN_WORLD_CUP, season_id=3),
    StatsBombSeason(edition_year=1990, competition_id=MEN_WORLD_CUP, season_id=55),
    StatsBombSeason(edition_year=1986, competition_id=MEN_WORLD_CUP, season_id=54),
    StatsBombSeason(edition_year=1974, competition_id=MEN_WORLD_CUP, season_id=51),
    StatsBombSeason(edition_year=1970, competition_id=MEN_WORLD_CUP, season_id=272),
    StatsBombSeason(edition_year=1962, competition_id=MEN_WORLD_CUP, season_id=270),
    StatsBombSeason(edition_year=1958, competition_id=MEN_WORLD_CUP, season_id=269),
    # Women's World Cup (StatsBomb competition_id=72)
    StatsBombSeason(edition_year=2023, competition_id=WOMEN_WORLD_CUP, season_id=107),
    StatsBombSeason(edition_year=2019, competition_id=WOMEN_WORLD_CUP, season_id=30),
]

SEASONS_BY_YEAR = {season.edition_year: season for season in WORLD_CUP_SEASONS}
