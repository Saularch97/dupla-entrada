"""Skip marker for tests that need the CVM data loaded (the dev database, not an empty CI one)."""

import psycopg
import pytest

from dupla_entrada.config import settings


def data_is_loaded() -> bool:
    try:
        with psycopg.connect(settings.database_url, connect_timeout=3) as conn:
            return (
                conn.execute("select count(*) from v_current_dfp_document").fetchone()[
                    0
                ]
                > 0
            )
    except psycopg.Error:
        return False


needs_data = pytest.mark.skipif(
    not data_is_loaded(), reason="needs the CVM data loaded in the database"
)
