import psycopg


def get_conn(db_url: str) -> psycopg.Connection:
    return psycopg.connect(conninfo=db_url)
