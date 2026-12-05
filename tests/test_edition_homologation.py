"""Homologation gate (webapp/editions.py).

An edition is public only when it is listed in HOMOLOGATED_EDITIONS, and listing
one means: complete (every match accounted for) AND styled by hand. These tests
make "homologar = adicionar o estilo" enforceable instead of a convention.
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from webapp.catalog import edition_catalog
from webapp.data_service import EXPECTED_MATCHES
from webapp.editions import HOMOLOGATED_EDITIONS, homologated_set
from webapp.main import create_app

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "webapp" / "static"


def _styled_editions_from_app_js() -> set[str]:
    source = (STATIC / "app.js").read_text(encoding="utf-8")
    match = re.search(r"const styledEditions = new Set\(\[(.*?)\]\)", source, re.S)
    assert match, "styledEditions not found in app.js"
    return set(re.findall(r'"(\d{4})"', match.group(1)))


@pytest.mark.parametrize("year", sorted(HOMOLOGATED_EDITIONS))
def test_homologated_edition_has_its_own_style_and_full_match_count(year: int) -> None:
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert f'data-skin="{year}"' in css, f"{year} is homologated but has no body[data-skin] block in styles.css"
    assert str(year) in _styled_editions_from_app_js(), f"{year} is homologated but missing from styledEditions in app.js"
    # Completeness is part of homologation: the manifest must know how many
    # matches the tournament has (partial archives never go public).
    assert year in EXPECTED_MATCHES, f"{year} is homologated but has no EXPECTED_MATCHES total"


def test_every_team_known_to_the_ui_has_a_flag_asset() -> None:
    """Every country in countryMeta must have its SVG in static/flags/ and be listed in
    availableFlagCodes; otherwise the UI degrades to a text badge ("ITA", "JAM") — which is what the
    2019/2023 pages showed for nine teams until 2026-12-05."""
    source = (STATIC / "app.js").read_text(encoding="utf-8")
    meta_block = source[source.index("const countryMeta"):source.index("const availableFlagCodes")]
    meta_codes = set(re.findall(r'"[^"]+":\s*\["[^"]+",\s*"([a-z]{3})"\]', meta_block))
    available = set(re.findall(r'"([a-z]{3})"', source[source.index("const availableFlagCodes"):source.index("const teamColors")]))
    files = {path.stem for path in (STATIC / "flags").glob("*.svg")}
    assert meta_codes, "countryMeta not parsed"
    assert not meta_codes - available, f"countries without a flag in availableFlagCodes: {sorted(meta_codes - available)}"
    assert not available - files, f"availableFlagCodes lists codes with no SVG file: {sorted(available - files)}"
    colors_block = source[source.index("const teamColors"):source.index("const rawTeamName")]
    team_colour_codes = set(re.findall(r"\b([a-z]{3}):\s*\"#", colors_block))
    assert not meta_codes - team_colour_codes, f"countries without a team colour: {sorted(meta_codes - team_colour_codes)}"


def test_partial_historical_editions_are_not_homologated() -> None:
    for year in (1958, 1962, 1970, 1974, 1986, 1990):
        assert year not in HOMOLOGATED_EDITIONS


def _fake_archive(root: Path, years: list[int]) -> None:
    """Minimal parquet archive so discover_editions() finds each year."""
    path = root / "gold/world_cup/gold_match_summary/gold_match_summary.parquet"
    path.parent.mkdir(parents=True)
    pd.DataFrame({"edition_year": years}).to_parquet(path)


def test_catalog_only_lists_homologated_editions(tmp_path: Path) -> None:
    _fake_archive(tmp_path, [1990, 2018, 2022])
    years = [item["year"] for item in edition_catalog(tmp_path)["editions"]]
    assert years == [2022, 2018]  # 1990 exists on disk but is not homologated


def test_catalog_override_is_explicit_for_tests(tmp_path: Path) -> None:
    _fake_archive(tmp_path, [1990, 2022])
    years = [item["year"] for item in edition_catalog(tmp_path, homologated=[1990, 2022])["editions"]]
    assert years == [2022, 1990]
    assert homologated_set(None) == HOMOLOGATED_EDITIONS


def test_non_homologated_year_is_404_for_api_and_spa(tmp_path: Path) -> None:
    _fake_archive(tmp_path, [1990, 2022])
    app = create_app(tmp_path, admin_db_path=tmp_path / "admin.db")
    client = TestClient(app)
    # API: the catalog hides it and every edition route 404s.
    assert client.get("/api/editions/1990/overview").status_code == 404
    assert client.get("/api/editions/1990/matches").status_code == 404
    assert 1990 not in [e["year"] for e in client.get("/api/editions").json()["editions"]]
    # SPA: /{year} pages only exist for homologated years. Any other year keeps the
    # 404 status but still serves the app shell, so the visitor sees "Edição não
    # disponível" (rendered client-side) instead of a raw JSON error.
    for path in ("/1990", "/1990/matches/1", "/1234"):
        response = client.get(path)
        assert response.status_code == 404, path
        assert "text/html" in response.headers["content-type"], path
        assert 'id="view"' in response.text, path
    assert client.get("/2022").status_code == 200
    assert client.get("/about").status_code == 200
    # Non-year unknown paths stay a plain JSON 404.
    assert client.get("/nao-existe").status_code == 404
    assert "text/html" not in client.get("/nao-existe").headers["content-type"]
