"""Real-data test: download the 2025 DFP ZIP from the CVM and read it (cards F1-01 + F1-02).

Needs the network, so it is skipped unless you ask for it:

    RUN_NETWORK_TESTS=1 uv run pytest tests/test_cvm_real_data.py -v

The file is cached in data/downloads/ (git-ignored). Later runs ask the CVM
with one HEAD request and skip the body when nothing changed (idempotency).
Source of the data: CVM, Portal Dados Abertos, ODbL license ("Fonte: CVM").
"""

import os
from collections import Counter
from pathlib import Path

import pytest

from dupla_entrada.ingest.download import fetch
from dupla_entrada.ingest.zip_reader import (
    PeriodOrder,
    ReadStats,
    Scale,
    find_csv_name,
    iter_account_rows,
    iter_rows,
)

pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(
        os.environ.get("RUN_NETWORK_TESTS") != "1",
        reason="set RUN_NETWORK_TESTS=1 to download from the real CVM",
    ),
]

URL = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/DFP/DADOS/dfp_cia_aberta_2025.zip"
DOWNLOADS = Path("data/downloads")
ZIP_PATH = DOWNLOADS / "dfp_cia_aberta_2025.zip"


@pytest.fixture(scope="module")
def real_zip() -> Path:
    result = fetch(URL, ZIP_PATH, DOWNLOADS / "manifest.json")
    assert result.status in ("new", "unchanged", "changed")
    assert ZIP_PATH.stat().st_size == result.size_bytes
    return ZIP_PATH


def test_second_fetch_of_the_real_file_is_unchanged(real_zip):
    second = fetch(URL, real_zip, DOWNLOADS / "manifest.json")

    assert second.status == "unchanged"


def test_zip_has_the_19_files_described_in_the_spec(real_zip):
    import zipfile

    with zipfile.ZipFile(real_zip) as archive:
        names = archive.namelist()

    assert len(names) == 19
    assert any("DRE_con" in name for name in names)


def test_income_statement_validates_without_rejects(real_zip, tmp_path):
    csv_name = find_csv_name(real_zip, "DRE_con")
    stats = ReadStats()

    rows = list(
        iter_account_rows(
            iter_rows(real_zip, csv_name), stats, tmp_path / "rejects.jsonl"
        )
    )

    assert stats.read > 10_000
    assert stats.rejected == 0
    assert stats.valid == stats.read == len(rows)
    assert not (tmp_path / "rejects.jsonl").exists()


def test_income_statement_matches_the_spec_facts(real_zip, tmp_path):
    csv_name = find_csv_name(real_zip, "DRE_con")
    rows = list(
        iter_account_rows(
            iter_rows(real_zip, csv_name), ReadStats(), tmp_path / "r.jsonl"
        )
    )

    # F2: scales seen in the data. F3: each account appears as LAST and PREVIOUS.
    assert {row.scale for row in rows} == {Scale.THOUSAND, Scale.UNIT}
    orders = Counter(row.period_order for row in rows)
    assert orders[PeriodOrder.LAST] == orders[PeriodOrder.PREVIOUS]
    # Banco do Brasil (CD_CVM 1023) is in the file, with a Decimal value in reais.
    banco_do_brasil = [
        row for row in rows if row.cvm_code == 1023 and row.account_code == "3.01"
    ]
    assert banco_do_brasil
    assert banco_do_brasil[0].value_brl == banco_do_brasil[0].original_value * 1000
