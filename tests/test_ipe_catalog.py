"""Tests for ingest/ipe_catalog.py, ingest/universe.py and sql/007-008 (card F2-01)."""

import uuid
import zipfile
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from dupla_entrada.config import settings
from dupla_entrada.db.migrate import migrate
from dupla_entrada.ingest.ipe_catalog import (
    ReadStats,
    document_key,
    find_catalog_csv,
    iter_records,
    load_catalog,
    parse_sequence_no,
)
from dupla_entrada.ingest.universe import load_universe

HEADER = (
    "CNPJ_Companhia;Nome_Companhia;Codigo_CVM;Data_Referencia;Categoria;Tipo;Especie;"
    "Assunto;Data_Entrega;Tipo_Apresentacao;Protocolo_Entrega;Versao;Link_Download"
)


def link(sequence: int) -> str:
    return (
        "https://www.rad.cvm.gov.br/ENET/frmDownloadDocumento.aspx?Tela=ext&descTipo=IPE"
        f"&CodigoInstituicao=1&numProtocolo=1{sequence}&numSequencia={sequence}&numVersao=1"
    )


def row(sequence: int, version: int = 1, cvm: str = "1023", category: str = "Fato Relevante",
        subject: str = "Guidance", kind: str = "", doc_type: str = "", delivered: str = "2025-03-27",
        protocol: str | None = None) -> str:  # fmt: skip
    if protocol is None:
        protocol = f"001023IPE27032025{version:02d}04537811-36"
    return (
        f"00.000.000/0001-91;BANCO;{cvm};2025-03-27;{category};{doc_type};{kind};{subject};"
        f"{delivered};AP - Apresentação;{protocol};{version};{link(sequence)}"
    )


def make_zip(tmp_path: Path, lines: list[str], year: int = 2025) -> Path:
    path = tmp_path / f"ipe_{year}.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            f"ipe_cia_aberta_{year}.csv",
            "\r\n".join([HEADER, *lines]).encode("latin-1"),
        )
    return path


# --- Pure --------------------------------------------------------------------------


def test_sequence_number_comes_from_the_link():
    assert parse_sequence_no(link(716315)) == 716315


def test_a_link_without_sequence_number_is_an_error():
    with pytest.raises(ValueError, match="numSequencia"):
        parse_sequence_no("https://www.rad.cvm.gov.br/x?numProtocolo=1")


def test_versions_of_one_document_share_the_same_key():
    v1 = document_key("002437IPE270320240104537811-36", 1)
    v2 = document_key("002437IPE270320240204537811-36", 2)

    assert v1 == v2
    assert document_key("002437IPE270320240104537999-36", 3) != v1  # another document


def test_a_protocol_that_does_not_fit_the_pattern_stands_alone():
    assert document_key("", 77) == "seq-77"
    assert document_key("", 78) != document_key("", 77)


def test_only_useful_categories_are_read_and_a_leading_zero_cvm_code_is_an_integer(
    tmp_path,
):
    path = make_zip(
        tmp_path,
        [
            row(1, cvm="001023"),
            row(2, category="Assembleia"),
            row(3, category="Valores Mobiliários negociados e detidos (art. 11 da Instr. CVM nº 358)"),
        ],
    )  # fmt: skip
    from dupla_entrada.ingest.zip_reader import iter_rows

    stats = ReadStats()
    records = list(
        iter_records(
            iter_rows(path, find_catalog_csv(path)), stats, tmp_path / "r.jsonl"
        )
    )

    assert [r.sequence_no for r in records] == [1]
    assert records[0].cvm_code == 1023
    assert (stats.read, stats.useful, stats.rejected) == (3, 1, 0)


def test_an_invalid_useful_row_goes_to_the_rejects_file_not_to_the_void(tmp_path):
    from dupla_entrada.ingest.zip_reader import iter_rows

    path = make_zip(tmp_path, [row(1), row(2, delivered="not-a-date")])
    stats = ReadStats()
    rejects = tmp_path / "r.jsonl"

    records = list(
        iter_records(iter_rows(path, find_catalog_csv(path)), stats, rejects)
    )

    assert len(records) == 1
    assert stats.rejected == 1
    assert "not-a-date" in rejects.read_text(encoding="utf-8")


# --- Integration ---------------------------------------------------------------------


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = psycopg.connect(settings.database_url, autocommit=True)
    admin.execute(f"CREATE SCHEMA {schema}")
    connection = psycopg.connect(
        settings.database_url, options=f"-c search_path={schema},public"
    )
    migrate(connection)
    connection.execute(
        "INSERT INTO company (cvm_code, legal_name, status) VALUES (1023, 'BANCO', 'ATIVO'), (9512, 'PETRO', 'ATIVO'), (555, 'NO DFP', 'ATIVO')"
    )
    for doc_id, code in ((1, 1023), (2, 9512)):  # 555 has no DFP: outside the universe
        connection.execute(
            "INSERT INTO dfp_document (doc_id, cvm_code, ref_date, version, doc_category, received_at)"
            " VALUES (%s, %s, '2025-12-31', 1, 'DFP', '2026-02-01')",
            (doc_id, code),
        )
    connection.commit()
    try:
        yield connection
    finally:
        connection.close()
        admin.execute(f"DROP SCHEMA {schema} CASCADE")
        admin.close()


@pytest.mark.integration
def test_load_is_idempotent_and_keeps_the_download_work(conn, tmp_path):
    path = make_zip(tmp_path, [row(1), row(2, category="Estatuto Social")])

    first = load_catalog(conn, [path], tmp_path)
    conn.execute(
        "UPDATE ipe_document SET sha256 = 'abc', download_status = 'downloaded' WHERE sequence_no = 1"
    )
    conn.commit()
    second = load_catalog(conn, [path], tmp_path)

    assert first.written == 2
    assert second.written == 0
    assert conn.execute(
        "SELECT sha256, download_status FROM ipe_document WHERE sequence_no = 1"
    ).fetchone() == ("abc", "downloaded")
    assert conn.execute(
        "SELECT download_status FROM ipe_document WHERE sequence_no = 2"
    ).fetchone() == ("pending",)


@pytest.mark.integration
def test_companies_without_a_dfp_document_are_counted_and_left_out(conn, tmp_path):
    path = make_zip(tmp_path, [row(1), row(2, cvm="555")])

    stats = load_catalog(conn, [path], tmp_path)

    assert (stats.written, stats.outside_universe) == (1, 1)


@pytest.mark.integration
def test_the_same_document_in_two_yearly_files_is_loaded_once(conn, tmp_path):
    first = make_zip(tmp_path, [row(1)], year=2024)
    second = make_zip(tmp_path, [row(1), row(2)], year=2025)

    stats = load_catalog(conn, [first, second], tmp_path)

    assert (stats.written, stats.duplicates) == (2, 1)


@pytest.mark.integration
def test_the_current_view_keeps_only_the_highest_version(conn, tmp_path):
    path = make_zip(
        tmp_path,
        [
            row(1, version=1),
            row(
                2, version=2
            ),  # same document resubmitted: same protocol without the version
            row(
                3, version=1, protocol="001023IPE27032025010999999-11"
            ),  # another document
        ],
    )

    load_catalog(conn, [path], tmp_path)
    current = conn.execute(
        "SELECT sequence_no FROM v_current_ipe_document ORDER BY 1"
    ).fetchall()

    assert current == [(2,), (3,)]
    assert conn.execute("SELECT count(*) FROM ipe_document").fetchone() == (
        3,
    )  # history kept


@pytest.mark.integration
def test_several_documents_of_one_protocol_do_not_supersede_each_other(conn, tmp_path):
    same_protocol = "001023IPE27032025010453781-36".replace("0453781", "04537811")
    path = make_zip(
        tmp_path,
        [
            row(1, protocol=same_protocol, subject="A"),
            row(
                2, protocol=same_protocol, subject="B", category="Comunicado ao Mercado"
            ),
        ],
    )

    load_catalog(conn, [path], tmp_path)

    assert conn.execute("SELECT count(*) FROM v_current_ipe_document").fetchone() == (
        2,
    )


@pytest.mark.integration
def test_corpus_view_applies_the_selection_rule(conn, tmp_path):
    stake = "Declaração de Aquisição de Participação Acionária Relevante - Art.12 da Instrução CVM nº358/02"
    path = make_zip(
        tmp_path,
        [
            row(1),  # Fato Relevante: in
            row(2, category="Comunicado ao Mercado"),  # in
            row(3, category="Comunicado ao Mercado", kind=stake),  # Art. 12 declaration: out
            row(4, category="Dados Econômico-Financeiros", doc_type="Press-release"),  # in
            row(5, category="Dados Econômico-Financeiros", doc_type="Relatório de Agente Fiduciário"),  # out
            row(6, delivered="2023-12-31"),  # before 2024: out
            row(7, cvm="9512"),  # company outside the MVP universe seed: out
        ],
    )  # fmt: skip
    seed = tmp_path / "universe.csv"
    seed.write_text("cvm_code,reason\n1023,test\n", encoding="utf-8")

    load_catalog(conn, [path], tmp_path)
    load_universe(conn, seed)
    picked = conn.execute(
        "SELECT sequence_no FROM v_corpus_candidate ORDER BY 1"
    ).fetchall()

    assert picked == [(1,), (2,), (4,)]


@pytest.mark.integration
def test_universe_load_is_idempotent_and_rejects_unknown_codes(conn, tmp_path):
    seed = tmp_path / "universe.csv"
    seed.write_text("cvm_code,reason\n1023,test\n", encoding="utf-8")

    assert load_universe(conn, seed) == 1
    assert load_universe(conn, seed) == 0

    seed.write_text("cvm_code,reason\n99999,typo\n", encoding="utf-8")
    with pytest.raises(ValueError, match="99999"):
        load_universe(conn, seed)
