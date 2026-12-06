from __future__ import annotations

import pytest

from webapp.player_analytics import (
    build_reference_distribution,
    calculate_match_impact,
    calculate_player_radar,
    impact_display_score,
    robust_score,
    weighted_dimension_score,
)
from webapp.player_positions import radar_profile_group


def test_robust_score_handles_missing_flat_inverted_and_clipped_values() -> None:
    assert robust_score(None, 0, 10) is None
    assert robust_score(5, None, 10) is None
    assert robust_score(5, 4, 4) == 50
    assert robust_score(15, 0, 10) == 100
    assert robust_score(-5, 0, 10) == 0
    assert robust_score(2, 0, 10, higher_is_better=False) == 80


def test_weighted_dimension_score_ignores_missing_scores_and_reweights() -> None:
    result = weighted_dimension_score(
        {"xg": 80, "shots": 20, "dribbles": None},
        {"xg": 0.6, "shots": 0.3, "dribbles": 0.1},
    )

    assert result["score"] == 60
    assert result["available_metrics_count"] == 2
    assert result["expected_metrics_count"] == 3
    assert result["coverage_pct"] == pytest.approx(66.7)
    assert result["confidence"] == "medium"
    assert result["available_metrics"] == ["xg", "shots"]
    assert result["missing_metrics"] == ["dribbles"]


def test_player_radar_keeps_real_zero_and_omits_unavailable_dimensions() -> None:
    reference = {
        "Centroavante": {
            "xg": {"p05": 0, "p50": 0.5, "p95": 1.0, "mean": 0.5, "samples": 8},
            "shots_on_target": {"p05": 0, "p50": 1, "p95": 2, "mean": 1, "samples": 8},
        }
    }
    player = {
        "player_id": "p1",
        "player_name": "Atacante",
        "position": "F",
        "xg": 0,
        "shots": None,
        "shots_on_target": 1,
        "xg_per_shot": None,
    }

    result = calculate_player_radar(player, reference, "Centroavante")

    attack = result["dimensions"]["Ataque"]
    assert attack["score"] == pytest.approx(18.2)
    assert attack["metric_scores"]["xg"]["raw_value"] == 0
    assert "xg" in attack["available_metrics"]
    assert "shots" in attack["missing_metrics"]
    assert result["dimensions"]["Progressão"]["score"] is None
    assert all(axis["axis"] != "Progressão" for axis in result["radar"])


def test_outfield_radar_adds_duels_and_participation_when_supported() -> None:
    metrics = {
        "xg": 0.4,
        "xa": 0.2,
        "accurate_passes": 30,
        "tackles": 2,
        "duels_won": 5,
        "touches": 48,
    }
    reference = {
        "Volante/Meio-campista": {
            metric: {"p05": 0, "p50": value / 2, "p95": value * 2, "mean": value, "samples": 8}
            for metric, value in metrics.items()
        }
    }
    player = {
        "player_id": "p2",
        "player_name": "Meio-campista",
        "position": "M",
        **metrics,
    }

    result = calculate_player_radar(
        player,
        reference,
        "Volante/Meio-campista",
    )

    axes = {axis["axis"] for axis in result["radar"]}
    assert axes == {"Ataque", "Criação", "Passe", "Defesa", "Duelos", "Participação"}


def test_radar_can_use_inferred_benchmark_cohort_without_changing_role_weights() -> None:
    players = [
        {"position": "F", "benchmark_position": "Pontas", "minutes_played": 90, "shots": shots, "xg": xg}
        for shots, xg in ((2, .2), (4, .8), (6, 1.4), (3, .5), (5, 1.0))
    ]
    reference = build_reference_distribution(players)

    result = calculate_player_radar(
        players[-1],
        reference,
        "Meia ofensivo/Ponta",
        reference_key="Pontas",
    )

    assert "Pontas" in reference
    assert result["macroposition"] == "Meia ofensivo/Ponta"
    assert any(axis["axis"] == "Ataque" for axis in result["radar"])


def test_reference_distribution_groups_by_inferred_role_without_benchmark_cohort() -> None:
    """Regression: match-center radar was empty for wingers/attacking-mids/fullbacks because the
    reference pool (raw API position only) and the per-match lookup (inferred role) used
    different bucket vocabularies, so "Meia ofensivo/Ponta" and "Lateral/Ala" never matched
    anything in the reference distribution even though real stats were available."""
    winger_rows = [
        {
            "position": "M",
            "inferred_role": "Meia ofensivo",
            "role_confidence": "high",
            "minutes_played": 79,
            "shots": shots,
            "xg": xg,
        }
        for shots, xg in ((2, 0.2), (4, 0.8), (6, 1.4), (3, 0.5), (5, 1.0))
    ]
    reference = build_reference_distribution(winger_rows)

    assert "Meia ofensivo/Ponta" in reference
    assert "Lateral/Ala" not in reference

    target = winger_rows[-1]
    macroposition = radar_profile_group(target)
    result = calculate_player_radar(target, reference, macroposition)

    assert macroposition == "Meia ofensivo/Ponta"
    assert result["radar"], "radar should not be empty when the reference pool shares the inferred-role bucket"
    assert any(axis["axis"] == "Ataque" for axis in result["radar"])


def test_match_impact_returns_zero_participation_for_unplayed_minutes() -> None:
    result = calculate_match_impact({"minutes_played": 0, "goals": 3}, {})

    assert result == {"score": 0.0, "category": "Participação", "reasons": []}


def test_match_impact_scores_outfield_decisive_actions_without_rating() -> None:
    result = calculate_match_impact(
        {
            "macroposition": "Centroavante",
            "minutes_played": 90,
            "goals": 2,
            "assists": 1,
            "xg": 1.4,
        },
        {"home_team": "A", "away_team": "B", "home_score": 2, "away_score": 1},
    )

    assert result["score"] > 0
    assert result["category"] == "Decisivo"
    assert "2 gols" in result["reasons"]
    assert "rating" not in result


def test_match_impact_goalkeeper_rewards_clean_sheet_over_raw_passes() -> None:
    """Regression for the documented bug: a keeper must be judged on
    saves/clean-sheet/goals conceded, not passes completed."""
    clean_sheet_keeper = calculate_match_impact(
        {
            "macroposition": "Goleiro",
            "minutes_played": 90,
            "saves": 5,
            "accurate_passes": 10,
            "team_name": "A",
        },
        {"home_team": "A", "away_team": "B", "home_score": 0, "away_score": 0},
    )
    leaky_keeper_high_volume_passer = calculate_match_impact(
        {
            "macroposition": "Goleiro",
            "minutes_played": 90,
            "saves": 1,
            "accurate_passes": 60,
            "team_name": "A",
        },
        {"home_team": "A", "away_team": "B", "home_score": 1, "away_score": 3},
    )

    assert clean_sheet_keeper["score"] > leaky_keeper_high_volume_passer["score"]
    assert "sem sofrer gol" in clean_sheet_keeper["reasons"]
    assert any("gols sofridos" in reason for reason in leaky_keeper_high_volume_passer["reasons"])


def test_impact_display_score_compresses_above_85_and_keeps_100_rare() -> None:
    assert impact_display_score(None) is None
    assert impact_display_score(40) == 40.0
    assert impact_display_score(85) == 85.0
    compressed = impact_display_score(200)
    assert 85 < compressed < 100
