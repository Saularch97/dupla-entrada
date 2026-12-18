"""Tests for rag/audit_text.py and rag/audit_data.py (card F2-04). No database, no real files."""

import zipfile
from pathlib import Path

import pytest

from dupla_entrada.rag.audit_data import read_reports
from dupla_entrada.rag.audit_text import (
    Section,
    Vocabulary,
    clean_text,
    count_named_sections,
    find_headings,
    reassemble,
    sectionize,
    segment,
    split_glued_regex,
    split_glued_vocab,
    split_sections,
    split_windows,
    word_counts,
)

# --- reassemble -------------------------------------------------------------


def test_reassemble_orders_by_item_and_does_not_add_separators():
    assert reassemble([(2, "lidadas"), (1, "conso")]) == "consolidadas"


# --- approach A: regex -------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("opiniãoNossa", "opinião Nossa"),
        ("relatório.Em", "relatório. Em"),
        ("seguintes:Entendimento", "seguintes: Entendimento"),
        ("(iii)Com", "(iii) Com"),
        ("KPMGAuditores", "KPMG Auditores"),
        ("SPOpiniãoExaminamos", "SP Opinião Examinamos"),
        ("F-5Adriano", "F-5 Adriano"),
        ("2026Pricewaterhouse", "2026 Pricewaterhouse"),
    ],
)
def test_regex_splits_where_a_line_break_was_lost(raw, expected):
    assert split_glued_regex(raw) == expected


@pytest.mark.parametrize(
    "text", ["S.A.", "Ltda.", "CRC 1SP245785/O-2", "kpmg.com.br", "Brasília - DF"]
)
def test_regex_leaves_abbreviations_and_ids_alone(text):
    assert split_glued_regex(text) == text


def test_regex_protects_names_with_an_inner_capital():
    assert split_glued_regex("PricewaterhouseCoopers") == "PricewaterhouseCoopers"
    assert (
        split_glued_regex("daPricewaterhouseCoopers")
        == "da Pricewaterhouse" + "Coopers"
    )


def test_regex_keeps_the_whitespace_between_words():
    assert split_glued_regex("a  b\nc") == "a  b\nc"


# --- approach B: vocabulary -------------------------------------------------

VOCAB = Vocabulary.from_counts(
    {
        "demonstrações": 5000,
        "financeiras": 4000,
        "individuais": 3000,
        "de": 90000,
        "auditoria": 2000,
        "e": 80000,
        "consolidadas": 1500,
        "mais": 5000,
        "dados": 5000,
        "rara": 3,  # below MIN_PIECE_COUNT: never a piece
    }
)


def test_segment_splits_a_concatenation_of_frequent_words():
    assert segment("demonstraçõesfinanceiras", VOCAB) == [
        "demonstrações",
        "financeiras",
    ]


def test_segment_returns_none_when_a_piece_is_unknown_or_rare():
    assert segment("demonstraçõesxyz", VOCAB) is None
    assert segment("demonstraçõesrara", VOCAB) is None


def test_vocab_split_only_touches_unknown_long_tokens():
    assert (
        split_glued_vocab("maisdados", VOCAB) == "maisdados"
    )  # 9 letters: shorter than the minimum, left alone
    assert (
        split_glued_vocab("demonstraçõesfinanceiras", VOCAB)
        == "demonstrações financeiras"
    )
    assert split_glued_vocab("financeiras", VOCAB) == "financeiras"  # a known word


def test_vocab_split_never_cuts_inside_a_capitalised_word():
    assert (
        split_glued_vocab("Demonstraçõesfinanceiras", VOCAB)
        == "Demonstraçõesfinanceiras"
    )


def test_single_letter_piece_rules():
    assert (
        split_glued_vocab("econsolidadas", VOCAB) == "e consolidadas"
    )  # `e` at the start
    assert split_glued_vocab("individuaise", VOCAB) == "individuais e"  # `e` at the end
    vocab = Vocabulary.from_counts(
        {"financeiras": 4000, "a": 90000, "individuais": 3000}
    )
    assert (
        split_glued_vocab("financeirasaindividuais", vocab) == "financeirasaindividuais"
    )  # `a` in the middle


def test_clean_text_runs_regex_then_vocabulary():
    assert (
        clean_text("opiniãoNossa demonstraçõesfinanceiras", VOCAB)
        == "opinião Nossa demonstrações financeiras"
    )
    assert clean_text("opiniãoNossa") == "opinião Nossa"  # vocabulary is optional


# --- sections ----------------------------------------------------------------

REPORT = (
    "Aos Acionistas da XOpiniãoExaminamos as contas.Base para opiniãoRealizamos a auditoria "
    "conforme descrito na seção Base para opinião acima.Principais assuntos de auditoriaOs assuntos são "
    "estes.Responsabilidades da administração e da governança pelas demonstraçõesA administração é "
    "responsável."
)


def test_find_headings_uses_the_glued_capital_and_ignores_body_mentions():
    names = [name for _, _, name in find_headings(REPORT)]
    assert names == [
        "opinion",
        "basis_for_opinion",
        "key_audit_matters",
        "management_responsibility",
    ]


def test_find_headings_accepts_a_spaced_heading_but_not_a_quoted_one():
    assert [n for *_, n in find_headings("Brasília - DF  Opinião  Examinamos")] == [
        "opinion"
    ]
    assert find_headings('conforme a seção "Opinião" Examinamos') == []


def test_find_headings_does_not_overlap_basis_and_opinion():
    assert [
        n for *_, n in find_headings("Base para opinião com ressalvasRealizamos")
    ] == ["basis_for_opinion"]


def test_split_sections_gives_preamble_then_one_section_per_heading():
    sections = split_sections(REPORT)
    assert [s.name for s in sections][:3] == [
        "preamble",
        "opinion",
        "basis_for_opinion",
    ]
    assert sections[0].text == "Aos Acionistas da X"
    assert sections[1].text.startswith("Examinamos")
    assert "Realizamos" in sections[2].text


def test_split_sections_without_headings_is_empty():
    assert split_sections("texto corrido sem títulos") == []


def test_sectionize_falls_back_to_windows_when_headings_are_missing():
    sections, fallback = sectionize("palavra " * 1000)
    assert fallback
    assert {s.name for s in sections} == {"window"}


def test_sectionize_uses_headings_when_there_are_enough():
    sections, fallback = sectionize(REPORT)
    assert not fallback
    assert count_named_sections(sections) == 4


def test_count_named_sections_ignores_preamble_and_windows():
    sections = [
        Section("preamble", "x"),
        Section("window", "y"),
        Section("opinion", "a"),
        Section("opinion", "b"),
    ]
    assert count_named_sections(sections) == 1


def test_split_windows_overlap_and_coverage():
    text = " ".join(f"w{i}" for i in range(600))
    windows = split_windows(text, size=300, overlap=50)
    assert len(windows) > 1
    assert all(len(w.text) <= 300 for w in windows)
    assert windows[0].text.startswith("w0")
    assert text.endswith(windows[-1].text)
    tail, head = windows[0].text[-30:], windows[1].text
    assert tail.split()[-1] in head  # consecutive windows share text


def test_split_windows_rejects_overlap_not_smaller_than_size():
    with pytest.raises(ValueError):
        split_windows("abc", size=10, overlap=10)


def test_word_counts_is_lower_case_letters_only():
    assert word_counts(["Lucro 2025 lucro, LUCRO!"])["lucro"] == 3


# --- reading the CSV ----------------------------------------------------------

HEADER = "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;TP_RELAT_AUD;TP_PARECER_DECL;NUM_ITEM_PARECER_DECL;TXT_PARECER_DECL"
AUD = "Relatório do Auditor Independente"
DECL = "Declaração dos Diretores sobre as Demonstrações Financeiras"
FISCAL = "Parecer do Conselho Fiscal ou Órgão Equivalente"


def _zip(tmp_path: Path, rows: list[str]) -> Path:
    path = tmp_path / "dfp.zip"
    body = "\n".join([HEADER, *rows]).encode("latin-1")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("parecer.csv", body)
    return path


def test_read_reports_filters_kinds_joins_fragments_and_keeps_the_latest_version(
    tmp_path,
):
    rows = [
        f"1;2025-12-31;1;A;Sem Ressalva;{AUD};1;velho",
        f"1;2025-12-31;2;A;Com Ressalva;{AUD};2;lidadas",
        f"1;2025-12-31;2;A;Com Ressalva;{AUD};1;conso",
        f"1;2025-12-31;2;A;;{DECL};1;declaração",
        f"1;2025-12-31;2;A;;{FISCAL};1;parecer",
    ]
    reports = read_reports(_zip(tmp_path, rows), "parecer.csv")
    by_kind = {r.kind: r for r in reports}
    assert set(by_kind) == {
        "auditor_report",
        "fiscal_council",
    }  # declaration excluded (RN-21)
    assert by_kind["auditor_report"].text == "consolidadas"
    assert by_kind["auditor_report"].version == 2
    assert by_kind["auditor_report"].opinion_type == "qualified"
    assert by_kind["fiscal_council"].opinion_type is None


def test_read_reports_maps_every_tp_relat_aud_value(tmp_path):
    values = {
        "Sem Ressalva": "unqualified",
        "Com Ressalva": "qualified",
        "Negativa de Opinião": "disclaimer",
        "Adverso": "adverse",
    }
    rows = [f"{i};2025-12-31;1;A;{src};{AUD};1;t" for i, src in enumerate(values)]
    got = {
        r.cnpj: r.opinion_type
        for r in read_reports(_zip(tmp_path, rows), "parecer.csv")
    }
    assert got == {str(i): v for i, v in enumerate(values.values())}
