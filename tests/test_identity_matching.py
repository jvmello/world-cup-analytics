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


def test_venue_date_candidates_prefers_the_exact_day_for_back_to_back_matches_at_one_stadium() -> None:
    # Regression (UI audit 2026-11-30): the 2019 semi-finals were played at Groupama Stadium on 2 and
    # 3 July. With a +/-1 day tolerance each match saw BOTH schedule rows, stayed ambiguous and kept
    # its raw provider id in the URL (/2019/matches/69258) instead of the official number.
    from datetime import date

    from identity import _venue_date_candidates

    schedule = [
        (49, date(2019, 7, 2), "Groupama Stadium", "Semi-finals", "England", "United States"),
        (50, date(2019, 7, 3), "Groupama Stadium", "Semi-finals", "Netherlands", "Sweden"),
        (51, date(2019, 7, 6), "Groupama Stadium", "3rd Place Final", "England", "Sweden"),
    ]
    venue = "groupama stadium"

    assert _venue_date_candidates(schedule, set(), venue, date(2019, 7, 2)) == [49]
    assert _venue_date_candidates(schedule, set(), venue, date(2019, 7, 3)) == [50]
    # still tolerant to the UTC/local day shift when there is no competing match
    assert _venue_date_candidates(schedule, set(), venue, date(2019, 7, 7)) == [51]
    # an already-claimed number is never offered again
    assert _venue_date_candidates(schedule, {49}, venue, date(2019, 7, 3)) == [50]
    # a genuinely ambiguous pair (no exact day) stays ambiguous instead of guessing
    ambiguous = [
        (1, date(2020, 1, 1), "Arena", "Group Stage", "A", "B"),
        (2, date(2020, 1, 3), "Arena", "Group Stage", "C", "D"),
    ]
    assert sorted(_venue_date_candidates(ambiguous, set(), "arena", date(2020, 1, 2))) == [1, 2]
