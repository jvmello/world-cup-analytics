from __future__ import annotations

import json
import os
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

    def substrate_rows(self, year: int, table: str) -> list[dict[str, Any]] | None:
        """Raw `gold.<table>` rows for `year` — used by `DataService`'s legacy
        frame-based rendering path (`matches_frame`/`teams_frame`/etc.) for
        editions that have a Postgres substrate but no pre-computed
        `gold.api_payloads` (StatsBomb editions — see `src/statsbomb/serving.py`).
        Returns None (not []) when Postgres itself is unreachable, so callers
        can tell "no rows for this edition" apart from "couldn't check"."""
        if table not in {
            "matches", "match_players", "match_shots", "players_agg",
            "teams_agg", "standings", "edition_summary",
        }:
            raise ValueError(f"Unknown gold table: {table}")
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
                    f"SELECT * FROM gold.{table} WHERE edition_year = %s",
                    (year,),
                )
                rows = cur.fetchall()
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
        return [dict(row) for row in rows]

    def resolve_match_ref(self, year: int, ref: str) -> str | None:
        """Resolve a matches/{ref} path param into the raw TheStatsAPI id
        used as gold.api_payloads.entity_id. `ref` may be a full match_key
        ('2026-7'), the bare official number within `year` ('7' — the app's
        own URLs use this form since the year is already the path's own
        segment), an internal numeric id, or (during the transition) the
        raw id itself — tried in that order. Returns None if `ref` doesn't
        resolve to anything in core.* (caller should fall back to treating
        `ref` as already a raw id)."""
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
                        ON e.entity_type = 'match' AND e.internal_id = m.id AND e.source = 'thestatsapi'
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
                        WHERE entity_type = 'match' AND source = 'thestatsapi' AND internal_id = %s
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
        internal numeric id -> raw TheStatsAPI id. Returns None if `ref`
        isn't a known internal id (caller falls back to treating it as raw)."""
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
                    WHERE entity_type = %s AND source = 'thestatsapi' AND internal_id = %s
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
        """internal_id (+ match_key for matches) for a raw TheStatsAPI id —
        used to enrich single-entity detail responses at read time. Returns
        None if unresolved (e.g. gold hasn't been rebuilt since 018 shipped)."""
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
                    WHERE entity_type = %s AND source = 'thestatsapi' AND external_id = %s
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
