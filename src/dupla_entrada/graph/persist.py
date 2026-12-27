"""Postgres persistence: the checkpointer (per conversation) and the Store (per user) (F3-07, F3-08).

    checkpointer  a snapshot of the whole graph state after every superstep, keyed by `thread_id`.
                  It is what lets a conversation continue, a paused `interrupt` survive a restart,
                  and `get_state_history` replay the past ("time travel"). Short-term memory.
    store         key-value memory ACROSS threads, keyed by namespace tuples such as
                  ("user", user_id, "aliases"). Long-term memory.

Both use one connection pool opened with the options the libraries require: `autocommit=True` (the
saver manages its own transactions), `prepare_threshold=0` (no prepared statements through poolers
such as Neon's) and `row_factory=dict_row`. `schema` isolates a test in its own `search_path`.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.store.postgres import PostgresStore
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


@contextmanager
def persistence(
    database_url: str, schema: str | None = None, setup: bool = False
) -> Iterator[tuple[PostgresSaver, PostgresStore]]:
    kwargs: dict = {"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}
    if schema:
        kwargs["options"] = f"-c search_path={schema},public"
    # `check` replaces a connection the server has closed (a sleeping Neon drops them all)
    with ConnectionPool(
        conninfo=database_url,
        max_size=10,
        kwargs=kwargs,
        open=True,
        check=ConnectionPool.check_connection,
    ) as pool:
        saver, store = PostgresSaver(pool), PostgresStore(pool)
        if setup:  # idempotent: creates the tables once, a no-op afterwards
            saver.setup()
            store.setup()
        yield saver, store
