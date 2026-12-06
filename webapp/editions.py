"""Homologated editions: the only ones the site serves.

An edition can have data on disk or in Postgres and still not be public. The
catalog, every `/api/editions/{year}/...` route and the SPA's `/{year}` pages
answer 404 for any year that is not listed here ("homologação"). Homologating
an edition is a deliberate, per-edition act:

1. the edition is COMPLETE — every match of the tournament is ingested
   (`EXPECTED_MATCHES` in `data_service.py` has its total and the real count
   reaches it; partial archives such as 1958-1990 never go public);
2. it has its own hand-made visual identity — a `body[data-skin="<year>"]`
   block in `static/styles.css` and the year in `styledEditions` in
   `static/app.js`;
3. its year is added to `HOMOLOGATED_EDITIONS` below.

`tests/test_edition_homologation.py` enforces 1 and 2 for every year listed,
so adding a year here without its style (or its full match count) fails the
suite. Editions not listed stay on disk/Postgres untouched and can be
homologated later by repeating the three steps.
"""

from __future__ import annotations

from collections.abc import Iterable

HOMOLOGATED_EDITIONS: frozenset[int] = frozenset({2018, 2019, 2022, 2023, 2026})


def homologated_set(editions: Iterable[int] | None = None) -> frozenset[int]:
    """The set a service/app should enforce — `None` means the real manifest.

    Tests that fabricate editions outside the manifest pass their own set;
    production always runs with `None`.
    """
    return HOMOLOGATED_EDITIONS if editions is None else frozenset(int(y) for y in editions)
