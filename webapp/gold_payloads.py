from __future__ import annotations

import json
import os
import threading
import time
from typing import Any


def database_url_from_env() -> str | None:
    explicit = os.getenv("THESTATSAPI_DATABASE_URL") or os.getenv(
        "SERVING_DATABASE_URL"
    )
    if explicit:
        return explicit

    postgres_db = os.getenv("POSTGRES_DB")
    postgres_user = os.getenv("POSTGRES_USER")
    postgres_password = os.getenv("POSTGRES_PASSWORD")
    if postgres_db and postgres_user and postgres_password:
        host = os.getenv("POSTGRES_HOST", "postgres")
        port = (
            os.getenv("POSTGRES_INTERNAL_PORT", "5432")
            if host == "postgres"
            else os.getenv("POSTGRES_PORT", "5432")
        )
        return (
            f"postgresql://{postgres_user}:{postgres_password}"
            f"@{host}:{port}/{postgres_db}"
        )
    return None


class GoldPayloadRepository:
    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = database_url or database_url_from_env()
        self._unavailable = not bool(
            self.database_url and self.database_url.startswith("postgres")
        )
        self._pool: Any | None = None
        # Short-lived cache of the SMALL edition-wide substrate tables: one match-detail request reads
        # matches / players_agg / teams_agg / match_players ... several times, and each read was a full
        # round trip. Rows only change on a gold rebuild, so a minute of staleness is harmless.
        self._substrate_cache: dict[tuple[int, str], tuple[float, list[dict[str, Any]]]] = {}
        self._substrate_cache_lock = threading.Lock()
        self._substrate_ttl = float(os.getenv("GOLD_SUBSTRATE_TTL_SECONDS", "60"))

    def _connection_pool(self) -> Any | None:
        if self._unavailable:
            return None
        if self._pool is not None:
            return self._pool
        try:
            import psycopg2.pool
        except ImportError:
            self._unavailable = True
            return None
        try:
            maxconn = int(os.getenv("THESTATSAPI_GOLD_POOL_MAX", "5"))
            self._pool = psycopg2.pool.ThreadedConnectionPool(
                1,
                max(1, maxconn),
                self.database_url,
                # An unreachable database must fail fast so every request falls back to
                # the bronze/file path instead of hanging on the OS default connect timeout.
                connect_timeout=2,
            )
        except Exception:
            self._unavailable = True
            return None
        return self._pool

    def get_payload(
        self,
        year: int,
        endpoint: str,
        *,
        entity_id: str | None = None,
        scope: str | None = None,
    ) -> dict[str, Any] | None:
        payload = self.get_payload_text(
            year,
            endpoint,
            entity_id=entity_id,
            scope=scope,
        )
        if payload is None:
            return None
        try:
            parsed = json.loads(payload)
        except json.JSONDecodeError:
            return None
        return parsed if isinstance(parsed, dict) else None

    def get_payload_text(
        self,
        year: int,
        endpoint: str,
        *,
        entity_id: str | None = None,
        scope: str | None = None,
    ) -> str | None:
        pool = self._connection_pool()
        if pool is None:
            return None
        try:
            import psycopg2.extras
        except ImportError:
            self._unavailable = True
            return None

        conn = None
        try:
            conn = pool.getconn()
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT payload::text AS payload
                    FROM gold.api_payloads
                    WHERE edition_year = %s
                      AND endpoint = %s
                      AND entity_id = %s
                      AND scope = %s
                    """,
                    (year, endpoint, entity_id or "", scope or ""),
                )
                row = cur.fetchone()
        except Exception:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
            return None
        finally:
            if conn is not None:
                pool.putconn(conn)
        if not row:
            return None
        payload = row.get("payload")
        return payload if isinstance(payload, str) else None

    def known_editions(self) -> list[dict[str, Any]]:
        """Every edition with a `gold.edition_summary` row — `catalog.py`
        folds this into its parquet-based discovery so any edition built
        into Postgres shows up in `/api/editions` even without a matching
        parquet file (every StatsBomb edition; see `src/statsbomb/serving.py`).
        Empty list if Postgres is unreachable — parquet discovery still runs."""
        pool = self._connection_pool()
        if pool is None:
            return []
        try:
            import psycopg2.extras
        except ImportError:
            self._unavailable = True
            return []

        conn = None
        try:
            conn = pool.getconn()
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute("SELECT edition_year, summary FROM gold.edition_summary")
                rows = cur.fetchall()
        except Exception:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
            return []
        finally:
            if conn is not None:
                pool.putconn(conn)
        return [dict(row) for row in rows]

    def has_payloads(self, year: int) -> bool:
        """Whether `gold.api_payloads` has anything for `year` — the signal
        `DataService._gold_cutover_active` uses to pick the fast pre-computed-
        JSON path over the frame-based one. An edition can have a full
        Postgres substrate (`gold.matches`/etc.) without this being true —
        every StatsBomb edition does, deliberately (see
        `src/statsbomb/serving.py`), so they keep rendering through the
        older frame path instead."""
        pool = self._connection_pool()
        if pool is None:
            return False
        conn = None
        try:
            conn = pool.getconn()
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM gold.api_payloads WHERE edition_year = %s LIMIT 1",
                    (year,),
                )
                return cur.fetchone() is not None
        except Exception:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
            return False
        finally:
            if conn is not None:
                pool.putconn(conn)

    # Tables worth caching edition-wide (hundreds to a few thousand rows). `match_events` is ~155k rows per
    # edition and is only ever read for ONE match at a time.
    _CACHEABLE_SUBSTRATE_TABLES = {
        "matches", "match_players", "match_shots", "players_agg", "teams_agg", "standings", "edition_summary",
    }
    _MATCH_SCOPED_TABLES = {"matches", "match_players", "match_shots", "match_events"}

    def substrate_rows(self, year: int, table: str, match_id: str | None = None) -> list[dict[str, Any]] | None:
        """Raw `gold.<table>` rows for `year` — used by `DataService`'s legacy
        frame-based rendering path (`matches_frame`/`teams_frame`/etc.) for
        editions that have a Postgres substrate but no pre-computed
        `gold.api_payloads` (StatsBomb editions — see `src/statsbomb/serving.py`).
        Returns None (not []) when Postgres itself is unreachable, so callers
        can tell "no rows for this edition" apart from "couldn't check".

        `match_id` narrows a per-match table to ONE match in SQL (the primary keys lead with
        `(edition_year, match_id, ...)`). Without it a match page pulled all ~155k `match_events`
        rows of the edition (3 s, plus 2 s of dict building) just to keep a few hundred."""
        if table not in {
            "matches", "match_players", "match_shots", "match_events", "players_agg",
            "teams_agg", "standings", "edition_summary",
        }:
            raise ValueError(f"Unknown gold table: {table}")
        if match_id is not None and table not in self._MATCH_SCOPED_TABLES:
            match_id = None

        cacheable = match_id is None and table in self._CACHEABLE_SUBSTRATE_TABLES and self._substrate_ttl > 0
        if cacheable:
            with self._substrate_cache_lock:
                hit = self._substrate_cache.get((year, table))
            if hit is not None and time.monotonic() - hit[0] < self._substrate_ttl:
                return [dict(row) for row in hit[1]]

        pool = self._connection_pool()
        if pool is None:
            return None
        conn = None
        try:
            conn = pool.getconn()
            # A plain cursor + zip beats RealDictCursor here: RealDictRow.__setitem__ alone was ~2.3 s of a
            # 5 s request when a whole edition's events were read.
            with conn.cursor() as cur:
                if match_id is None:
                    cur.execute(f"SELECT * FROM gold.{table} WHERE edition_year = %s", (year,))
                else:
                    cur.execute(
                        f"SELECT * FROM gold.{table} WHERE edition_year = %s AND match_id = %s",
                        (year, str(match_id)),
                    )
                columns = [column[0] for column in cur.description]
                rows = [dict(zip(columns, values)) for values in cur.fetchall()]
        except Exception:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
            return None
        finally:
            if conn is not None:
                pool.putconn(conn)
        if cacheable:
            with self._substrate_cache_lock:
                self._substrate_cache[(year, table)] = (time.monotonic(), rows)
            return [dict(row) for row in rows]
        return rows

    def resolve_match_ref(self, year: int, ref: str) -> str | None:
        """Resolve a matches/{ref} path param into the raw provider id used
        as gold.api_payloads.entity_id. `ref` may be a full match_key
        ('2026-7'), the bare official number within `year` ('7' — the app's
        own URLs use this form since the year is already the path's own
        segment), an internal numeric id, or (during the transition) the
        raw id itself — tried in that order. Returns None if `ref` doesn't
        resolve to anything in core.* (caller should fall back to treating
        `ref` as already a raw id).

        Not filtered by `source`: a given `core.matches` row (and its id) is
        only ever written by one ingestion pipeline (thestatsapi for 2026,
        statsbomb for every other edition), so `internal_id` alone already
        identifies at most one `core.external_ids` row — adding a hardcoded
        `source = 'thestatsapi'` filter here just made every StatsBomb
        edition's match links (`/2022/matches/<internal_id>`) fail to
        resolve and 404."""
        pool = self._connection_pool()
        if pool is None:
            return None
        conn = None
        try:
            conn = pool.getconn()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT e.external_id
                    FROM core.matches m
                    JOIN core.external_ids e
                        ON e.entity_type = 'match' AND e.internal_id = m.id
                    WHERE m.match_key = ANY(%s) AND m.edition_year = %s
                    """,
                    ([ref, f"{year}-{ref}"], year),
                )
                row = cur.fetchone()
                if row:
                    return row[0]
                if ref.isdigit():
                    cur.execute(
                        """
                        SELECT external_id FROM core.external_ids
                        WHERE entity_type = 'match' AND internal_id = %s
                        """,
                        (int(ref),),
                    )
                    row = cur.fetchone()
                    if row:
                        return row[0]
        except Exception:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
            return None
        finally:
            if conn is not None:
                pool.putconn(conn)
        return None

    def resolve_internal_ref(self, entity_type: str, ref: str) -> str | None:
        """Resolve a teams/{ref} or players/{ref} path param: `ref` as an
        internal numeric id -> raw provider id. Returns None if `ref` isn't
        a known internal id (caller falls back to treating it as raw). Not
        filtered by `source` — see resolve_match_ref's docstring; the same
        reasoning applies to team/player internal ids."""
        if not ref.isdigit():
            return None
        pool = self._connection_pool()
        if pool is None:
            return None
        conn = None
        try:
            conn = pool.getconn()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT external_id FROM core.external_ids
                    WHERE entity_type = %s AND internal_id = %s
                    """,
                    (entity_type, int(ref)),
                )
                row = cur.fetchone()
                return row[0] if row else None
        except Exception:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
            return None
        finally:
            if conn is not None:
                pool.putconn(conn)

    def identity_for(self, entity_type: str, raw_id: str) -> dict[str, Any] | None:
        """internal_id (+ match_key for matches) for a raw provider id — used
        to enrich single-entity detail responses at read time. Returns None
        if unresolved (e.g. gold hasn't been rebuilt since 018 shipped). Not
        filtered by `source` — see resolve_match_ref's docstring: a raw id
        only ever comes from the one pipeline that wrote it, so entity_type +
        external_id alone already identify at most one row."""
        pool = self._connection_pool()
        if pool is None:
            return None
        conn = None
        try:
            conn = pool.getconn()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT internal_id FROM core.external_ids
                    WHERE entity_type = %s AND external_id = %s
                    """,
                    (entity_type, raw_id),
                )
                row = cur.fetchone()
                if not row:
                    return None
                internal_id = row[0]
                result: dict[str, Any] = {"internal_id": internal_id}
                if entity_type == "match":
                    cur.execute("SELECT match_key FROM core.matches WHERE id = %s", (internal_id,))
                    match_row = cur.fetchone()
                    if match_row and match_row[0]:
                        result["match_key"] = match_row[0]
                return result
        except Exception:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
            return None
        finally:
            if conn is not None:
                pool.putconn(conn)

    def other_edition_appearances(self, internal_id: int) -> list[dict[str, Any]]:
        """Every (edition_year, internal_id, external player_id, team_name) a
        player's internal_id appears under in `gold.players_agg` — its own
        internal_id already covers every edition of whichever source created
        it for free (StatsBomb's own player_id is stable across StatsBomb
        seasons, see src/identity_matching.py's docstring), plus any OTHER
        internal_id confirmed as the same person via
        `core.player_identity_links` (status='confirmed' only —
        pending/rejected pairs never reach here). Empty list if Postgres is
        unreachable or nothing links up.

        Returns `internal_id` alongside the raw `player_id` because for
        editions with a pre-built rich payload (2026's own gold.api_payloads),
        every id a client already has (list rows, other detail responses) is
        the internal one — `identity.enrich_payload` swaps it in at build
        time — so a link built from the raw `player_id` here wouldn't match
        anything in that edition's own player list. StatsBomb editions have
        no such payload, so their `internal_id` and `player_id` legitimately
        differ; callers building a cross-edition link should always prefer
        `internal_id` (main.py's routes already resolve internal ids first,
        falling back to raw only when unresolved)."""
        pool = self._connection_pool()
        if pool is None:
            return []
        conn = None
        try:
            conn = pool.getconn()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT player_b_id FROM core.player_identity_links
                    WHERE player_a_id = %s AND status = 'confirmed'
                    UNION
                    SELECT player_a_id FROM core.player_identity_links
                    WHERE player_b_id = %s AND status = 'confirmed'
                    """,
                    (internal_id, internal_id),
                )
                internal_ids = [internal_id] + [row[0] for row in cur.fetchall()]
                cur.execute(
                    """
                    SELECT DISTINCT edition_year, player_internal_id, player_id, team_name
                    FROM gold.players_agg
                    WHERE player_internal_id = ANY(%s) AND scope = 'all'
                    ORDER BY edition_year DESC
                    """,
                    (internal_ids,),
                )
                return [
                    {
                        "edition_year": row[0],
                        "internal_id": row[1],
                        "player_id": row[2],
                        "team_name": row[3],
                    }
                    for row in cur.fetchall()
                ]
        except Exception:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
            return []
        finally:
            if conn is not None:
                pool.putconn(conn)

    @staticmethod
    def _player_identity_context(cur: Any, internal_id: int) -> dict[str, Any]:
        cur.execute(
            "SELECT source FROM core.external_ids WHERE entity_type = 'player' AND internal_id = %s LIMIT 1",
            (internal_id,),
        )
        source_row = cur.fetchone()
        cur.execute(
            """
            SELECT DISTINCT edition_year, team_name FROM gold.players_agg
            WHERE player_internal_id = %s AND scope = 'all'
            ORDER BY edition_year DESC
            """,
            (internal_id,),
        )
        editions = [{"edition_year": row[0], "team_name": row[1]} for row in cur.fetchall()]
        return {"source": source_row[0] if source_row else None, "editions": editions}

    def list_identity_link_candidates(self, status: str = "pending") -> list[dict[str, Any]]:
        """Candidate pairs for the identity-review surface (webapp/main.py's
        `/api/admin/identity-links`) — each with enough context (source,
        editions/team per side) for a human to actually judge the match, not
        just two internal ids. Populated by src/identity_matching.py."""
        pool = self._connection_pool()
        if pool is None:
            return []
        conn = None
        try:
            conn = pool.getconn()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT l.id, l.player_a_id, l.player_b_id, l.match_score, l.match_reason,
                           l.status, l.reviewed_by, l.reviewed_at, l.created_at,
                           pa.display_name, pb.display_name
                    FROM core.player_identity_links l
                    JOIN core.players pa ON pa.id = l.player_a_id
                    JOIN core.players pb ON pb.id = l.player_b_id
                    WHERE l.status = %s
                    ORDER BY l.created_at DESC
                    """,
                    (status,),
                )
                rows = cur.fetchall()
                items = []
                for (
                    link_id, player_a_id, player_b_id, score, reason,
                    link_status, reviewed_by, reviewed_at, created_at, name_a, name_b,
                ) in rows:
                    items.append(
                        {
                            "id": link_id,
                            "match_score": float(score) if score is not None else None,
                            "match_reason": reason,
                            "status": link_status,
                            "reviewed_by": reviewed_by,
                            "reviewed_at": reviewed_at.isoformat() if reviewed_at else None,
                            "created_at": created_at.isoformat() if created_at else None,
                            "player_a": {
                                "internal_id": player_a_id,
                                "display_name": name_a,
                                **self._player_identity_context(cur, player_a_id),
                            },
                            "player_b": {
                                "internal_id": player_b_id,
                                "display_name": name_b,
                                **self._player_identity_context(cur, player_b_id),
                            },
                        }
                    )
                return items
        except Exception:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
            return []
        finally:
            if conn is not None:
                pool.putconn(conn)

    def decide_identity_link(self, link_id: int, decision: str, *, reviewed_by: str) -> dict[str, Any] | None:
        """Confirms or rejects a candidate pair. Only 'confirmed' links are
        ever read back by `other_edition_appearances` — rejecting one just
        marks it so `list_identity_link_candidates` stops surfacing it as
        pending; nothing else in the app changes."""
        if decision not in {"confirmed", "rejected"}:
            return None
        pool = self._connection_pool()
        if pool is None:
            return None
        conn = None
        try:
            conn = pool.getconn()
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE core.player_identity_links
                    SET status = %s, reviewed_by = %s, reviewed_at = now()
                    WHERE id = %s
                    RETURNING id, player_a_id, player_b_id, status, reviewed_by, reviewed_at
                    """,
                    (decision, reviewed_by, link_id),
                )
                row = cur.fetchone()
                conn.commit()
                if row is None:
                    return None
                return {
                    "id": row[0],
                    "player_a_id": row[1],
                    "player_b_id": row[2],
                    "status": row[3],
                    "reviewed_by": row[4],
                    "reviewed_at": row[5].isoformat() if row[5] else None,
                }
        except Exception:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
            return None
        finally:
            if conn is not None:
                pool.putconn(conn)
