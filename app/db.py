"""Postgres is the only place state lives.

The web service holds nothing: no disk, no in-process cache that a restart
could lose, no flag that claims something the database cannot back.
"""
import os
import pathlib
import threading

import psycopg2
import psycopg2.extras

DSN = os.environ.get("DATABASE_URL", "")
_local = threading.local()


def conn():
    c = getattr(_local, "c", None)
    if c is not None and c.closed == 0:
        return c
    if not DSN:
        raise RuntimeError("DATABASE_URL is not set")
    c = psycopg2.connect(DSN, connect_timeout=15, application_name="sanad")
    c.autocommit = True
    _local.c = c
    return c


def q(sql, args=(), one=False):
    with conn().cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, args)
        try:
            rows = cur.fetchall()
        except psycopg2.ProgrammingError:
            return None
        if one:
            return rows[0] if rows else None
        return rows


def x(sql, args=()):
    with conn().cursor() as cur:
        cur.execute(sql, args)
        return cur.rowcount


def init():
    here = pathlib.Path(__file__).resolve().parent.parent / "schema.sql"
    sql = here.read_text(encoding="utf-8")
    with conn().cursor() as cur:
        cur.execute(sql)


def healthy():
    r = q("select 1 as ok", one=True)
    return bool(r and r["ok"] == 1)
