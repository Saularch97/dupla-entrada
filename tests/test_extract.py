"""Tests for the pure logic of rag/extract.py (card F2-03). No poppler, no database."""

from pathlib import Path

import pytest

from dupla_entrada.rag.extract import (
    DocQuality,
    classify_document,
    clean_pages,
    dehyphenate,
    is_suspect,
    measure,
    split_pages,
    strip_repeated_lines,
    useful_chars,
)


def test_split_pages_drops_the_empty_tail_after_the_last_form_feed():
    assert split_pages("a\fb\f") == ["a", "b"]


def test_split_pages_keeps_an_empty_middle_page():
    assert split_pages("a\f\fb\f") == ["a", "", "b"]


def test_useful_chars_counts_letters_and_digits_only():
    assert useful_chars("Lucro 1.234,5 ... \n --") == 10  # Lucro=5, 12345=5


def test_useful_chars_counts_accents():
    assert useful_chars("ação") == 4


def test_is_suspect_threshold_is_exclusive():
    assert is_suspect("a" * 299)
    assert not is_suspect("a" * 300)


def test_classify_document():
    full, empty = "a" * 400, "a" * 10
    assert classify_document([full, full]) == "ok"
    assert classify_document([full, empty]) == "partial"
    assert classify_document([empty] * 10) == "no_text"
    assert classify_document([]) == "no_text"


def test_classify_document_nine_in_ten_suspect_is_no_text():
    full, empty = "a" * 400, "a" * 10
    assert classify_document([full] + [empty] * 9) == "no_text"
    assert classify_document([full, full] + [empty] * 8) == "partial"


def test_dehyphenate_joins_a_word_split_at_line_end():
    assert dehyphenate("as demonstra-\nções foram") == "as demonstrações foram"


@pytest.mark.parametrize("text", ["Rio-\nGrande", "2020-\n2021", "item -\nlista"])
def test_dehyphenate_leaves_real_hyphens_alone(text):
    assert dehyphenate(text) == text


WORDS = ["alfa", "beta", "gama", "delta", "epsilon", "zeta"]


def _pages(n: int) -> list[str]:
    return [
        f"Demonstrações Contábeis\nconteúdo {WORDS[i]}\nPágina {i} de {n}"
        for i in range(n)
    ]


def test_strip_repeated_lines_removes_header_and_numbered_footer():
    cleaned = strip_repeated_lines(_pages(6))
    assert all("Demonstrações Contábeis" not in p for p in cleaned)
    assert all("Página" not in p for p in cleaned)
    assert all("conteúdo" in p for p in cleaned)


def test_strip_repeated_lines_skips_short_documents():
    pages = _pages(3)
    assert strip_repeated_lines(pages) == pages


def test_strip_repeated_lines_keeps_long_repeated_lines():
    long_line = "x" * 150
    pages = [f"{long_line}\nunico {WORDS[i]}" for i in range(6)]
    assert strip_repeated_lines(pages) == pages


def test_clean_pages_applies_both_steps():
    pages = ["Cabeçalho\ndemonstra-\nções alfa"] + [
        f"Cabeçalho\ntexto {w}" for w in WORDS[1:5]
    ]
    cleaned = clean_pages(pages)
    assert cleaned[0].strip() == "demonstrações alfa"
    assert "Cabeçalho" not in "".join(cleaned)


def test_measure_never_raises_on_a_missing_file(tmp_path: Path):
    result = measure(tmp_path / "missing.pdf")
    assert isinstance(result, DocQuality)
    assert result.status == "error"
    assert result.n_pages == 0
