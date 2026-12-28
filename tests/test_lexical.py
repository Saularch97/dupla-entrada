"""Tests for rag/lexical.py and sql/011_chunk_tsv.sql (card F2-07). No network."""

import json
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from dupla_entrada.config import settings
from dupla_entrada.rag.filters import Filters
from dupla_entrada.rag.lexical import bm25_stats, build_sql, lexical_search

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
MIGRATIONS = (
    "010_chunk.sql",
    "011_chunk_tsv.sql",
    "012_lexeme_stat.sql",
    "014_chunk_metadata_index.sql",
    "015_chunk_stat.sql",
)


# --- pure logic ---------------------------------------------------------------


def test_any_mode_swaps_and_for_or_all_mode_does_not():
    assert "replace(" in build_sql("any", "TRUE")
    assert "replace(" not in build_sql("all", "TRUE")


def test_query_text_is_never_in_the_sql_string():
    assert "%(q)s" in build_sql(
        "any", "TRUE"
    )  # a bound parameter, not interpolated text


# --- integration: isolated schema -----------------------------------------------


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = psycopg.connect(settings.database_url, autocommit=True)
    admin.execute(f"CREATE SCHEMA {schema}")
    connection = psycopg.connect(
        settings.database_url, options=f"-c search_path={schema},public"
    )
    for name in MIGRATIONS:
        connection.execute((SQL_DIR / name).read_text(encoding="utf-8"))
    connection.commit()
    try:
        yield connection
    finally:
        connection.close()
        admin.execute(f"DROP SCHEMA {schema} CASCADE")  # only this test's schema
        admin.close()


def add(conn: psycopg.Connection, cid: str, text: str, cvm_code: int = 1) -> None:
    meta = json.dumps({"cvm_code": cvm_code, "category": "Fato Relevante"})
    conn.execute(
        "INSERT INTO chunk (chunk_id, origin, ref, position, text, text_hash, tokens, metadata)"
        " VALUES (%s, 'ipe:1', 'paragraph', 0, %s, 'h', 1, %s::jsonb)",
        (cid, text, meta),
    )


def ids(hits) -> list[str]:
    return [h.chunk_id for h in hits]


def test_generated_column_follows_the_text(conn):
    add(conn, "a", "O programa de recompra foi aprovado")
    assert ids(lexical_search(conn, "recompra")) == ["a"]
    conn.execute("UPDATE chunk SET text = 'dividendos' WHERE chunk_id = 'a'")
    assert lexical_search(conn, "recompra") == []
    assert ids(lexical_search(conn, "dividendos")) == ["a"]


def test_portuguese_stemming_matches_regular_plural(conn):
    add(conn, "a", "Foram aprovadas novas recompras")
    assert ids(lexical_search(conn, "recompra")) == ["a"]


def test_known_gap_irregular_plural_is_not_stemmed_together(conn):
    # The Snowball stemmer gives "açã" for "ação" and "açõ" for "ações". If this test ever
    # fails, the stemmer improved: update decision 30 and drop this test.
    add(conn, "a", "A companhia aprovou a recompra de ações")
    assert lexical_search(conn, "ação") == []


def test_exact_rare_term_is_found(conn):
    add(conn, "a", "Acordo com a Novonor sobre as ações da Braskem")
    add(conn, "b", "Acordo sobre as ações da Braskem")
    assert ids(lexical_search(conn, "Novonor")) == ["a"]


def test_only_stop_words_returns_nothing(conn):
    add(conn, "a", "de o a para")
    assert lexical_search(conn, "de o para") == []


def test_all_mode_requires_every_word_any_mode_one(conn):
    add(conn, "a", "resolução sobre dividendos")
    add(conn, "b", "resolução sobre recompra")
    assert ids(lexical_search(conn, "dividendos recompra", match="any")) == ["a", "b"]
    assert lexical_search(conn, "dividendos recompra", match="all") == []


def test_more_matching_words_rank_higher_in_any_mode(conn):
    add(conn, "one", "dividendos pagos")
    add(conn, "two", "dividendos e recompra pagos")
    assert ids(lexical_search(conn, "dividendos recompra"))[0] == "two"


def test_filter_by_company_and_category(conn):
    add(conn, "a", "dividendos", cvm_code=1)
    add(conn, "b", "dividendos", cvm_code=2)
    assert ids(lexical_search(conn, "dividendos", Filters(cvm_code=2))) == ["b"]
    assert lexical_search(conn, "dividendos", Filters(category="Estatuto")) == []


def test_k_limits_the_result(conn):
    for i in range(5):
        add(conn, f"c{i}", "dividendos")
    assert len(lexical_search(conn, "dividendos", k=3)) == 3


def test_hostile_query_text_is_data_not_sql(conn):
    add(conn, "a", "dividendos")
    assert lexical_search(conn, "'; DROP TABLE chunk; --") == []
    assert ids(lexical_search(conn, "dividendos")) == ["a"]


def refresh(conn: psycopg.Connection) -> None:
    conn.execute("SELECT refresh_lexeme_stat()")


def test_rare_mode_ignores_common_words(conn):
    for i in range(150):
        add(conn, f"common{i}", "dividendos pagos")
    add(conn, "rare", "dividendos da Novonor")
    refresh(conn)
    # "dividendos" is in all 151 chunks, "novonor" in 1 (under 1%): only the rare word is searched
    assert ids(lexical_search(conn, "dividendos Novonor", match="rare")) == ["rare"]
    assert len(lexical_search(conn, "dividendos Novonor", match="any", k=500)) == 151


def test_rare_mode_with_only_common_words_returns_nothing(conn):
    for i in range(150):
        add(conn, f"c{i}", "dividendos pagos")
    refresh(conn)
    assert lexical_search(conn, "dividendos", match="rare") == []


def test_rare_query_escapes_quotes_and_backslashes(conn):
    add(conn, "a", "texto qualquer")
    refresh(conn)
    # unknown lexemes count as rare; the quoted tsquery must still parse
    assert lexical_search(conn, "d'agua \\\\ it's", match="rare") == []


def test_bm25_reads_the_stored_lengths_and_sees_new_chunks_only_after_a_refresh(conn):
    add(conn, "a", "recompra de ações")
    add(conn, "b", "recompra")
    conn.execute("SELECT refresh_lexeme_stat()")
    n, avgdl = bm25_stats(conn)
    assert n == 2 and avgdl == 1.5  # "de" is a stop word: 2 words and 1 word
    add(conn, "c", "dividendos")
    assert bm25_stats(conn) == (2, 1.5)
    conn.execute("SELECT refresh_lexeme_stat()")
    assert bm25_stats(conn)[0] == 3


def test_bm25_finds_only_the_filtered_company_and_ranks_the_shorter_match_first(conn):
    add(conn, "long", "recompra " + "outras palavras sobre governança " * 20)
    add(conn, "short", "programa de recompra")
    add(conn, "other", "programa de recompra", cvm_code=2)
    conn.execute("SELECT refresh_lexeme_stat()")
    hits = lexical_search(conn, "recompra", Filters(cvm_code=1), 10, "bm25")
    assert ids(hits) == ["short", "long"]
