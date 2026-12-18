"""Tests for rag/chunking.py (card F2-05, RN-22/23). Pure logic: no files, no database."""

from itertools import pairwise

import pytest

from dupla_entrada.rag.chunking import (
    Chunk,
    ChunkMeta,
    Piece,
    article_numbers,
    build_chunks,
    by_article,
    by_paragraph,
    by_section,
    chunk_id,
    count_tokens,
    fixed_window,
    normalize,
    token_spans,
)


def words(n: int, prefix: str = "w") -> str:
    return " ".join(f"{prefix}{i}" for i in range(n))


# --- tokens ------------------------------------------------------------------


def test_tokens_are_words_and_punctuation_marks():
    assert count_tokens("Lucro líquido: R$ 1,5 mi.") == 10
    assert token_spans("ab cd") == [(0, 2), (3, 5)]


# --- (a) fixed window ----------------------------------------------------------


def test_window_sizes_and_the_declared_overlap():
    text = words(100)
    pieces = fixed_window(text, size=30, overlap=10)
    assert [count_tokens(p.text) for p in pieces[:-1]] == [30] * (
        len(pieces) - 1
    )  # all full but the last
    for a, b in pairwise(pieces):
        assert a.text.split()[-10:] == b.text.split()[:10]  # exactly 10 shared tokens
    assert all(count_tokens(p.text) <= 30 for p in pieces)


def test_window_union_covers_every_token_in_order():
    text = words(95)
    pieces = fixed_window(text, size=30, overlap=10)
    seen: list[str] = []
    for p in pieces:
        seen += (
            p.text.split()[10:] if seen else p.text.split()
        )  # drop the declared overlap
    assert seen == text.split()


def test_window_text_is_the_original_slice():
    text = "alfa   beta\n\ngama delta"
    assert fixed_window(text, size=10, overlap=0)[0].text == text


def test_window_without_overlap_partitions_the_tokens():
    pieces = fixed_window(words(25), size=10, overlap=0)
    assert [count_tokens(p.text) for p in pieces] == [10, 10, 5]


def test_window_short_text_is_one_piece_and_empty_text_none():
    assert len(fixed_window("a b c", size=10, overlap=2)) == 1
    assert fixed_window("   ", size=10, overlap=2) == []


@pytest.mark.parametrize(("size", "overlap"), [(0, 0), (10, 10), (10, -1), (5, 9)])
def test_window_rejects_bad_parameters(size, overlap):
    with pytest.raises(ValueError):
        fixed_window("a b c", size, overlap)


# --- (b) paragraphs ------------------------------------------------------------


def test_paragraphs_are_packed_up_to_the_ceiling():
    text = "\n\n".join([words(40, "a"), words(40, "b"), words(40, "c")])
    pieces = by_paragraph(text, max_tokens=100)
    assert [count_tokens(p.text) for p in pieces] == [80, 40]
    assert "\n\n" in pieces[0].text  # paragraphs stay whole and separated


def test_paragraph_union_is_the_whole_text():
    text = "\n\n".join(words(30, p) for p in "abcdef")
    pieces = by_paragraph(text, max_tokens=70)
    assert " ".join(p.text for p in pieces).split() == text.split()


def test_long_paragraph_is_cut_by_sentences():
    sentences = ". ".join(words(20, s) for s in "abcd") + "."
    pieces = by_paragraph(sentences, max_tokens=50)
    assert all(count_tokens(p.text) <= 50 for p in pieces)
    assert all(p.text.rstrip().endswith(".") for p in pieces)  # cut at sentence ends


def test_a_sentence_over_the_ceiling_falls_back_to_a_window():
    pieces = by_paragraph(words(120), max_tokens=50)
    assert [count_tokens(p.text) for p in pieces] == [50, 50, 20]


def test_paragraph_rejects_a_bad_ceiling():
    with pytest.raises(ValueError):
        by_paragraph("a", max_tokens=0)


# --- sections ------------------------------------------------------------------


def test_section_that_fits_is_one_chunk_and_a_long_one_is_windowed():
    pieces = by_section(
        [("opinion", words(30)), ("key_audit_matters", words(120)), ("empty", "  ")],
        50,
        10,
    )
    assert [p.ref for p in pieces] == [
        "opinion",
        "key_audit_matters",
        "key_audit_matters",
        "key_audit_matters",
    ]
    assert count_tokens(pieces[0].text) == 30


# --- (c) articles --------------------------------------------------------------

BYLAWS = (
    "ESTATUTO SOCIAL\n\nCAPÍTULO I\n"
    "Artigo 1º - A Companhia reger-se-á por este estatuto.\n"
    "Art. 2º - A sede fica em São Paulo.\n"
    "Parágrafo único - Pode abrir filiais.\n"
    "Artigo 3 - O prazo é indeterminado.\n"
)


def test_articles_are_found_in_order():
    assert article_numbers(BYLAWS) == [1, 2, 3]


def test_by_article_one_piece_per_article_plus_preamble():
    pieces = by_article(BYLAWS, max_tokens=100, overlap=10)
    assert [p.ref for p in pieces] == ["preamble", "Art. 1", "Art. 2", "Art. 3"]
    assert "Parágrafo único" in pieces[2].text  # the paragraph stays in its article


def test_by_article_ignores_a_reference_inside_a_line():
    text = "Artigo 1 - Vale o disposto no Artigo 5 da lei.\nArtigo 2 - Outro."
    assert [p.ref for p in by_article(text, 100, 10)] == ["Art. 1", "Art. 2"]


def test_long_article_is_windowed_and_keeps_its_ref():
    pieces = by_article("Artigo 1 - " + words(120), max_tokens=50, overlap=10)
    assert len(pieces) > 1
    assert {p.ref for p in pieces} == {"Art. 1"}
    assert all(count_tokens(p.text) <= 50 for p in pieces)


def test_long_preamble_respects_the_ceiling_too():
    pieces = by_article(words(120) + "\nArtigo 1 - fim", max_tokens=50, overlap=10)
    assert all(count_tokens(p.text) <= 50 for p in pieces)


def test_small_articles_are_joined_with_the_next():
    text = "Artigo 1 - curto.\nArtigo 2 - também curto.\nArtigo 3 - " + words(95)
    pieces = by_article(text, max_tokens=100, overlap=10, min_tokens=20)
    assert pieces[0].ref == "Art. 1-2"
    assert "Artigo 2" in pieces[0].text
    assert pieces[1].ref == "Art. 3"  # too big to join: stays alone


def test_no_article_means_a_windowed_preamble():
    pieces = by_article(words(120), max_tokens=50, overlap=10)
    assert {p.ref for p in pieces} == {"preamble"} and len(pieces) == 3


# --- ids and metadata ----------------------------------------------------------

META = ChunkMeta(1, "ACME", "Fato Relevante", None, None, 1, "http://x", "IPE")


def test_chunk_ids_are_stable_across_runs():
    pieces = fixed_window(words(80), 30, 5)
    first = [c.chunk_id for c in build_chunks("ipe:1", pieces)]
    again = [c.chunk_id for c in build_chunks("ipe:1", fixed_window(words(80), 30, 5))]
    assert first == again
    assert len(set(first)) == len(first)


def test_chunk_id_changes_with_origin_ref_position_or_text():
    base = chunk_id("o", "r", 0, "texto")
    assert chunk_id("o2", "r", 0, "texto") != base
    assert chunk_id("o", "r2", 0, "texto") != base
    assert chunk_id("o", "r", 1, "texto") != base
    assert chunk_id("o", "r", 0, "outro") != base


def test_chunk_id_ignores_layout_noise_and_unicode_form():
    assert chunk_id("o", "r", 0, "ação  líquida\n") == chunk_id(
        "o", "r", 0, "ação líquida"
    )
    assert chunk_id("o", "r", 0, "a\u0303") == chunk_id("o", "r", 0, "ã")
    assert normalize("  a \n b ") == "a b"


def test_build_chunks_numbers_positions_skips_blank_pieces_and_carries_metadata():
    chunks = build_chunks(
        "ipe:1", [Piece("a", "um"), Piece("b", "  "), Piece("c", "dois")], META
    )
    assert [(c.position, c.ref) for c in chunks] == [(0, "a"), (1, "c")]
    assert all(isinstance(c, Chunk) and c.meta == META for c in chunks)
    assert chunks[0].tokens == 1
