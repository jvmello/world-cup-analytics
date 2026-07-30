from __future__ import annotations

from identity_matching import _fetch_players, normalize_name, score_pair, upsert_candidate


def test_normalize_name_strips_accents_case_and_collapses_whitespace() -> None:
    assert normalize_name("Lionel  Andrés   Messi") == "lionel andres messi"
    assert normalize_name(None) == ""
    assert normalize_name("") == ""


def test_score_pair_matches_via_nickname_even_when_full_names_differ() -> None:
    # Real case found in the review queue: TheStatsAPI already uses the common
    # name, StatsBomb's nickname matches it exactly even though its own
    # display_name is the full legal name.
    player_a = {"display_name": "Lionel Messi", "nickname": None}
    player_b = {"display_name": "Lionel Andrés Messi Cuccittini", "nickname": "Lionel Messi"}
    score, reason = score_pair(player_a, player_b)
    assert score == 1.0
    assert reason == "apelido"


def test_score_pair_returns_none_when_neither_side_has_a_usable_name() -> None:
    player_a = {"display_name": None, "nickname": None}
    player_b = {"display_name": "Someone", "nickname": None}
    assert score_pair(player_a, player_b) is None


def test_score_pair_keeps_different_real_people_below_a_slam_dunk_score() -> None:
    # Regression for the real false positives the queue surfaced: two
    # different players sharing a surname/first name score low enough that a
    # human should look, but the function itself doesn't (and shouldn't)
    # decide anything — score_pair never filters by threshold, the caller does.
    player_a = {"display_name": "Emiliano Martínez", "nickname": None}
    player_b = {"display_name": "Lisandro Martínez", "nickname": None}
    score, _ = score_pair(player_a, player_b)
    assert score < 0.9


class _FakeCursor:
    def __init__(self, rows: list[tuple] | None = None) -> None:
        self.rows = rows or []
        self.executed: list[tuple] = []
        self.rowcount = 1

    def execute(self, sql: str, params: tuple) -> None:
        self.executed.append((sql, params))

    def fetchall(self) -> list[tuple]:
        return self.rows


def test_fetch_players_dedupes_rows_per_source_and_internal_id() -> None:
    # The LEFT JOIN LATERAL in the real query can't actually fan out (it's
    # capped with LIMIT 1), but _fetch_players dedupes defensively anyway —
    # this locks that behavior in.
    cursor = _FakeCursor([
        ("thestatsapi", 1, "Lionel Messi", None),
        ("thestatsapi", 1, "Lionel Messi", None),
        ("statsbomb", 2, "Lionel Andrés Messi Cuccittini", "Lionel Messi"),
    ])
    by_source = _fetch_players(cursor)
    assert len(by_source["thestatsapi"]) == 1
    assert len(by_source["statsbomb"]) == 1
    assert by_source["statsbomb"][0]["nickname"] == "Lionel Messi"


def test_upsert_candidate_orders_ids_so_player_a_is_always_the_smaller() -> None:
    cursor = _FakeCursor()
    upsert_candidate(cursor, 500, 10, 0.91, "nome completo")
    _, params = cursor.executed[0]
    assert params[0] == 10
    assert params[1] == 500
    assert params[2] == 0.91
    assert params[3] == "nome completo"
