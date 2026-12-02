"""Read the authoritative job catalog with a dedicated PostgreSQL reader."""

import os

import psycopg
from psycopg.rows import dict_row


DB_ENVIRONMENT = (
    "JOBSCREENER_DATABASE_URL", "JOBSCREENER_DB_PASSWORD", "JOBSCREENER_DB_PORT"
)

def database_configured() -> bool:
    return bool(os.environ.get("JOBSCREENER_DATABASE_URL") or os.environ.get("JOBSCREENER_DB_PASSWORD"))


def connect_catalog():
    url = os.environ.get("JOBSCREENER_DATABASE_URL")
    connection_options = dict(connect_timeout=4, row_factory=dict_row)
    if url:
        connection = psycopg.connect(url, **connection_options)
    else:
        connection = psycopg.connect(
            host="127.0.0.1", port=os.environ.get("JOBSCREENER_DB_PORT", "55432"),
            dbname="jobscreener", user="jobscreener_reader",
            password=os.environ["JOBSCREENER_DB_PASSWORD"], **connection_options,
        )
    connection.read_only = True
    return connection
