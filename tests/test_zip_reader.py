"""Tests for ingest/zip_reader.py (card F1-02). The ZIP is built inside the test."""

import json
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from dupla_entrada.ingest.zip_reader import (
    AccountRow,
    PeriodOrder,
    ReadStats,
    Scale,
    find_csv_name,
    iter_account_rows,
    iter_rows,
)

HEADER = (
    "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM;GRUPO_DFP;MOEDA;ESCALA_MOEDA;"
    "ORDEM_EXERC;DT_INI_EXERC;DT_FIM_EXERC;CD_CONTA;DS_CONTA;VL_CONTA;ST_CONTA_FIXA"
)


def make_line(**overrides: str) -> str:
    values = {
        "CNPJ_CIA": "00.000.000/0001-91",
        "DT_REFER": "2025-12-31",
        "VERSAO": "1",
        "DENOM_CIA": "BCO TESTE S.A.",
        "CD_CVM": "001023",
        "GRUPO_DFP": "DF Consolidado - Demonstração do Resultado",
        "MOEDA": "REAL",
        "ESCALA_MOEDA": "MIL",
        "ORDEM_EXERC": "ÚLTIMO",
        "DT_INI_EXERC": "2025-01-01",
        "DT_FIM_EXERC": "2025-12-31",
        "CD_CONTA": "3.01",
        "DS_CONTA": "Receitas de Intermediação Financeira",
        "VL_CONTA": "319462104.0000000000",
        "ST_CONTA_FIXA": "S",
    }
    values.update(overrides)
    return ";".join(values[column] for column in HEADER.split(";"))


def make_zip(
    tmp_path: Path, lines: list[str], name: str = "dfp_cia_aberta_DRE_con_2025.csv"
) -> Path:
    zip_path = tmp_path / "mini.zip"
    content = "\r\n".join([HEADER, *lines]) + "\r\n"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr(name, content.encode("latin-1"))  # the CVM files are Latin-1
    return zip_path


# --- iter_rows ---------------------------------------------------------------


def test_iter_rows_reads_latin_1_accents_and_semicolons(tmp_path):
    zip_path = make_zip(tmp_path, [make_line()])

    rows = list(iter_rows(zip_path, "dfp_cia_aberta_DRE_con_2025.csv"))

    assert len(rows) == 1
    assert rows[0]["ORDEM_EXERC"] == "ÚLTIMO"
    assert rows[0]["DS_CONTA"] == "Receitas de Intermediação Financeira"
    assert rows[0]["VL_CONTA"] == "319462104.0000000000"


def test_iter_rows_is_a_lazy_generator(tmp_path):
    zip_path = make_zip(tmp_path, [make_line(), make_line()])

    rows = iter_rows(zip_path, "dfp_cia_aberta_DRE_con_2025.csv")

    assert iter(rows) is rows  # a generator, not a list: nothing is read until asked
    assert next(rows)["CD_CONTA"] == "3.01"


def test_find_csv_name_matches_by_fragment_because_the_year_changes(tmp_path):
    zip_path = make_zip(tmp_path, [make_line()], name="dfp_cia_aberta_DRE_con_2031.csv")

    assert find_csv_name(zip_path, "DRE_con") == "dfp_cia_aberta_DRE_con_2031.csv"
    with pytest.raises(LookupError):
        find_csv_name(zip_path, "BPA_con")


# --- AccountRow --------------------------------------------------------------


def test_account_row_keeps_the_exact_decimal_and_the_scale():
    raw = dict(zip(HEADER.split(";"), make_line().split(";"), strict=True))

    row = AccountRow.model_validate(raw)

    assert row.original_value == Decimal("319462104.0000000000")
    assert isinstance(row.original_value, Decimal)
    assert row.scale is Scale.THOUSAND
    assert row.period_order is PeriodOrder.LAST
    assert row.cvm_code == 1023  # the leading zero of the DFP is gone
    assert row.is_fixed_account is True


@pytest.mark.parametrize(
    ("scale", "value", "expected_brl"),
    [
        ("MIL", "319462104.0000000000", Decimal(319462104000)),
        ("UNIDADE", "1500.5000000000", Decimal("1500.5")),
        ("MIL", "-168990827.0000000000", Decimal(-168990827000)),
    ],
)
def test_value_brl_applies_the_scale_exactly(scale, value, expected_brl):
    raw = dict(
        zip(
            HEADER.split(";"),
            make_line(ESCALA_MOEDA=scale, VL_CONTA=value).split(";"),
            strict=True,
        )
    )

    assert AccountRow.model_validate(raw).value_brl == expected_brl


def test_a_float_is_rejected_even_if_it_looks_valid():
    raw = dict(zip(HEADER.split(";"), make_line().split(";"), strict=True))
    raw["VL_CONTA"] = 0.1

    with pytest.raises(ValidationError, match="never float"):
        AccountRow.model_validate(raw)


def test_decimal_keeps_precision_that_float_would_lose():
    """Why Decimal: 0.1 + 0.2 is not 0.3 in float, but it is in Decimal."""
    assert 0.1 + 0.2 != 0.3
    assert Decimal("0.1") + Decimal("0.2") == Decimal("0.3")


# --- iter_account_rows: rejects and counts -------------------------------------


def test_invalid_rows_go_to_the_rejects_file_with_counts(tmp_path):
    lines = [
        make_line(),
        make_line(VL_CONTA="not a number"),
        make_line(ESCALA_MOEDA="MILHAO"),  # unknown scale: must be visible, not guessed
        make_line(ORDEM_EXERC="PENÚLTIMO", VL_CONTA="10.0000000000"),
        make_line(DT_FIM_EXERC="2025-13-45"),
    ]
    zip_path = make_zip(tmp_path, lines)
    rejects_path = tmp_path / "rejects" / "out.jsonl"
    stats = ReadStats()

    valid = list(
        iter_account_rows(
            iter_rows(zip_path, "dfp_cia_aberta_DRE_con_2025.csv"), stats, rejects_path
        )
    )

    assert (stats.read, stats.valid, stats.rejected) == (5, 2, 3)
    assert len(valid) == 2
    records = [
        json.loads(line)
        for line in rejects_path.read_text(encoding="utf-8").splitlines()
    ]
    assert [record["line"] for record in records] == [
        3,
        4,
        6,
    ]  # file line numbers, header is 1
    assert "VL_CONTA" in records[0]["errors"][0]
    assert records[1]["row"]["ESCALA_MOEDA"] == "MILHAO"


def test_no_rejects_file_is_created_when_everything_is_valid(tmp_path):
    zip_path = make_zip(tmp_path, [make_line(), make_line()])
    rejects_path = tmp_path / "rejects.jsonl"
    stats = ReadStats()

    list(
        iter_account_rows(
            iter_rows(zip_path, "dfp_cia_aberta_DRE_con_2025.csv"), stats, rejects_path
        )
    )

    assert (stats.read, stats.valid, stats.rejected) == (2, 2, 0)
    assert not rejects_path.exists()


def test_short_and_long_rows_are_rejected_not_crashing(tmp_path):
    zip_path = make_zip(
        tmp_path, [make_line(), "only;three;fields", make_line() + ";extra"]
    )
    stats = ReadStats()

    valid = list(
        iter_account_rows(
            iter_rows(zip_path, "dfp_cia_aberta_DRE_con_2025.csv"),
            stats,
            tmp_path / "r.jsonl",
        )
    )

    assert stats.read == 3
    # The short row and the row with an extra field (columns may be shifted).
    assert stats.rejected == 2
    assert len(valid) == 1


def test_reading_as_utf_8_would_break_the_accents(tmp_path):
    """The watch-out of the card: the CVM files are not UTF-8."""
    zip_path = make_zip(tmp_path, [make_line()])
    with zipfile.ZipFile(zip_path) as archive:
        raw = archive.read("dfp_cia_aberta_DRE_con_2025.csv")

    with pytest.raises(UnicodeDecodeError):
        raw.decode("utf-8")
    assert "Demonstração" in raw.decode("latin-1")


@pytest.mark.parametrize(
    ("account_code", "expected_brl"),
    [
        ("3.99.01.01", Decimal("4.05")),  # per share: reais, never scaled
        ("3.99", Decimal("4.05")),
        ("3.01", Decimal(4050)),  # a normal account in MIL
        ("3.990", Decimal(4050)),  # not a child of 3.99
    ],
)
def test_per_share_accounts_ignore_the_thousand_scale(account_code, expected_brl):
    raw = dict(
        zip(
            HEADER.split(";"),
            make_line(ESCALA_MOEDA="MIL", CD_CONTA=account_code, VL_CONTA="4.05").split(
                ";"
            ),
            strict=True,
        )
    )

    assert AccountRow.model_validate(raw).value_brl == expected_brl
