from dupla_entrada.rag.hybrid import hybrid_sql
from dupla_entrada.rag.lexical import bm25_idf, bm25_sql, bm25_term, build_sql


def test_a_rarer_word_has_a_higher_idf_and_none_is_negative():
    assert bm25_idf(1000, 1) > bm25_idf(1000, 100) > bm25_idf(1000, 999) > 0
    assert bm25_idf(1000, 1000) > 0


def test_repeating_a_word_helps_less_each_time():
    weights = [bm25_term(tf, 100, 100) for tf in (1, 2, 3, 100)]
    assert weights[1] - weights[0] > weights[2] - weights[1] > 0
    assert weights[3] < 2.2  # bounded by k1 + 1


def test_a_longer_chunk_scores_less_for_the_same_count():
    assert bm25_term(2, 50, 100) > bm25_term(2, 100, 100) > bm25_term(2, 400, 100)
    assert bm25_term(2, 400, 100, b=0) == bm25_term(2, 50, 100, b=0)


def test_bm25_is_the_default_sparse_ranking():
    assert build_sql("bm25", "TRUE") == bm25_sql("TRUE")
    assert "lexeme_stat" not in build_sql("any", "TRUE")
    assert "lex_bm25" in hybrid_sql("TRUE")
    assert "ts_rank_cd" not in hybrid_sql("TRUE")
    assert "lex_bm25" not in hybrid_sql("TRUE", ("any",))
