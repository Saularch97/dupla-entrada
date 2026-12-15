"""Tests for ingest/registry.py (card F1-04). Integration tests use a throw-away schema."""

import csv
import io
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from dupla_entrada.config import settings
from dupla_entrada.db.migrate import migrate
from dupla_entrada.ingest.registry import (
    WHITELIST,
    CompanyRecord,
    RegistryConflictError,
    aliases_of,
    dedupe,
    derive_plan_type,
    iter_registry,
    load_registry,
)

# The real header has 47 columns, most of them contact data and persons in charge.
HEADER = (
    "CNPJ_CIA;DENOM_SOCIAL;DENOM_COMERC;DT_REG;DT_CONST;DT_CANCEL;MOTIVO_CANCEL;SIT;DT_INI_SIT;"
    "CD_CVM;SETOR_ATIV;TP_MERC;CATEG_REG;DT_INI_CATEG;SIT_EMISSOR;DT_INI_SIT_EMISSOR;"
    "CONTROLE_ACIONARIO;TP_ENDER;LOGRADOURO;COMPL;BAIRRO;MUN;UF;PAIS;CEP;DDD_TEL;TEL;DDD_FAX;FAX;"
    "EMAIL;TP_RESP;RESP;DT_INI_RESP;LOGRADOURO_RESP;COMPL_RESP;BAIRRO_RESP;MUN_RESP;UF_RESP;"
    "PAIS_RESP;CEP_RESP;DDD_TEL_RESP;TEL_RESP;DDD_FAX_RESP;FAX_RESP;EMAIL_RESP;CNPJ_AUDITOR;AUDITOR"
)
COLUMNS = HEADER.split(";")
PRIVATE_VALUES = {
    "EMAIL": "ri@empresa.example",
    "TEL": "999990000",
    "RESP": "JOAO DA SILVA",
    "EMAIL_RESP": "joao@empresa.example",
    "LOGRADOURO": "RUA SECRETA 1",
    "AUDITOR": "MARIA SOUZA CONTADORA",
}


def make_row(**overrides: str) -> str:
    values = dict.fromkeys(COLUMNS, "")
    values.update(
        CNPJ_CIA="00.000.000/0001-91",
        DENOM_SOCIAL="BCO BRASIL S.A.",
        DENOM_COMERC="BANCO DO BRASIL",
        SIT="ATIVO",
        CD_CVM="1023",
        SETOR_ATIV="Bancos",
        TP_MERC="BOLSA",
        **PRIVATE_VALUES,
    )
    values.update(overrides)
    return ";".join(values[c] for c in COLUMNS)


def write_csv(tmp_path: Path, rows: list[str]) -> Path:
    path = tmp_path / "cad.csv"
    path.write_bytes(("\r\n".join([HEADER, *rows]) + "\r\n").encode("latin-1"))
    return path


# --- Privacy: the whitelist -----------------------------------------------------


def test_whitelist_has_no_contact_person_or_auditor_column():
    forbidden = (
        "EMAIL",
        "TEL",
        "FAX",
        "RESP",
        "LOGRADOURO",
        "BAIRRO",
        "CEP",
        "MUN",
        "AUDITOR",
    )

    assert not [col for col in WHITELIST if any(word in col for word in forbidden)]


def test_private_values_never_reach_the_records(tmp_path):
    path = write_csv(tmp_path, [make_row()])

    records = list(iter_registry(path))
    dumped = " ".join(str(record.model_dump()) for record in records)

    assert set(records[0].model_dump()) == {
        "cvm_code", "cnpj", "legal_name", "trade_name", "status", "sector",
    }  # fmt: skip
    for secret in PRIVATE_VALUES.values():
        assert secret not in dumped  # includes the individual auditor's name


def test_a_column_the_cvm_adds_tomorrow_is_ignored_by_default(tmp_path):
    path = tmp_path / "cad.csv"
    new_header = HEADER + ";NEW_PERSONAL_COLUMN"
    path.write_bytes(f"{new_header}\r\n{make_row()};secret\r\n".encode("latin-1"))

    record = next(iter_registry(path))

    assert "secret" not in str(record.model_dump())


# --- Pure rules ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sector", "expected"),
    [
        ("Bancos", "bank"),
        (
            "Emp. Adm. Part. - Bancos",
            "non_financial",
        ),  # RN-08 is literal: only 'Bancos'
        ("Metalurgia e Siderurgia", "non_financial"),
        (None, None),  # empty sector: unknown, not a guess
    ],
)
def test_derive_plan_type(sector, expected):
    assert derive_plan_type(sector) == expected


def test_empty_optional_fields_become_none_and_cvm_code_is_an_integer():
    record = CompanyRecord.model_validate(
        {"CD_CVM": "001023", "CNPJ_CIA": "1", "DENOM_SOCIAL": "A", "DENOM_COMERC": "",
         "SIT": "ATIVO", "SETOR_ATIV": " "}
    )  # fmt: skip

    assert record.cvm_code == 1023
    assert record.trade_name is None
    assert record.sector is None


def test_duplicates_that_differ_only_in_a_dropped_column_collapse(tmp_path):
    """F7: the repeated CD_CVM rows differ only in TP_MERC, which we do not keep."""
    path = write_csv(
        tmp_path, [make_row(TP_MERC="BOLSA"), make_row(TP_MERC="BALCÃO ORGANIZADO")]
    )

    records = list(iter_registry(path))

    assert len(records) == 2
    assert len(dedupe(records)) == 1


def test_conflicting_duplicates_fail_loudly(tmp_path):
    path = write_csv(tmp_path, [make_row(), make_row(SIT="CANCELADA")])

    with pytest.raises(RegistryConflictError, match="1023"):
        dedupe(iter_registry(path))


def test_aliases_are_legal_name_plus_a_different_trade_name():
    base = {
        "CD_CVM": "1",
        "CNPJ_CIA": "1",
        "DENOM_SOCIAL": "ACME S.A.",
        "SIT": "ATIVO",
        "SETOR_ATIV": "",
    }
    with_trade = CompanyRecord.model_validate({**base, "DENOM_COMERC": "ACME"})
    same_trade = CompanyRecord.model_validate({**base, "DENOM_COMERC": "ACME S.A."})
    no_trade = CompanyRecord.model_validate({**base, "DENOM_COMERC": ""})

    assert aliases_of(with_trade) == [
        ("ACME S.A.", "legal_name"),
        ("ACME", "trade_name"),
    ]
    assert aliases_of(same_trade) == [("ACME S.A.", "legal_name")]
    assert aliases_of(no_trade) == [("ACME S.A.", "legal_name")]


def test_latin_1_accents_survive(tmp_path):
    path = write_csv(tmp_path, [make_row(DENOM_SOCIAL="AÇÃO PARTICIPAÇÕES S.A.")])

    assert next(iter_registry(path)).legal_name == "AÇÃO PARTICIPAÇÕES S.A."


# --- Integration: the database ----------------------------------------------------


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = psycopg.connect(settings.database_url, autocommit=True)
    admin.execute(f"CREATE SCHEMA {schema}")
    connection = psycopg.connect(
        settings.database_url, options=f"-c search_path={schema},public"
    )
    migrate(connection)
    try:
        yield connection
    finally:
        connection.close()
        admin.execute(
            f"DROP SCHEMA {schema} CASCADE"
        )  # only the schema this test created
        admin.close()


@pytest.mark.integration
def test_load_inserts_companies_and_aliases_and_derives_plan_type(conn, tmp_path):
    path = write_csv(
        tmp_path,
        [
            make_row(),
            make_row(
                CD_CVM="9512",
                DENOM_SOCIAL="PETROBRAS",
                DENOM_COMERC="",
                SETOR_ATIV="Petróleo",
                CNPJ_CIA="33",
            ),
            make_row(
                CD_CVM="777",
                DENOM_SOCIAL="SEM SETOR S.A.",
                SETOR_ATIV="",
                CNPJ_CIA="44",
            ),
            make_row(TP_MERC="BALCÃO ORGANIZADO"),  # the F7 duplicate
        ],
    )

    stats = load_registry(conn, path)

    assert (stats.read, stats.companies, stats.written) == (4, 3, 3)
    plans = dict(conn.execute("SELECT cvm_code, plan_type FROM company").fetchall())
    assert plans == {1023: "bank", 9512: "non_financial", 777: None}
    aliases = conn.execute(
        "SELECT alias, source FROM company_alias WHERE cvm_code = 1023 ORDER BY 1"
    ).fetchall()
    assert aliases == [
        ("BANCO DO BRASIL", "trade_name"),
        ("BCO BRASIL S.A.", "legal_name"),
    ]


@pytest.mark.integration
def test_running_twice_changes_nothing(conn, tmp_path):
    path = write_csv(
        tmp_path,
        [make_row(), make_row(CD_CVM="9512", DENOM_SOCIAL="PETROBRAS", CNPJ_CIA="33")],
    )
    load_registry(conn, path)
    versions_before = conn.execute(
        "SELECT cvm_code, xmin::text FROM company ORDER BY 1"
    ).fetchall()

    second = load_registry(conn, path)

    assert second.written == 0  # no row rewritten
    assert second.aliases == 0
    assert conn.execute("SELECT count(*) FROM company").fetchone() == (2,)
    assert (
        conn.execute("SELECT cvm_code, xmin::text FROM company ORDER BY 1").fetchall()
        == versions_before
    )


@pytest.mark.integration
def test_a_changed_source_value_is_updated(conn, tmp_path):
    load_registry(conn, write_csv(tmp_path, [make_row(SIT="ATIVO")]))

    stats = load_registry(conn, write_csv(tmp_path, [make_row(SIT="CANCELADA")]))

    assert stats.written == 1
    assert conn.execute(
        "SELECT status FROM company WHERE cvm_code = 1023"
    ).fetchone() == ("CANCELADA",)


@pytest.mark.integration
def test_no_contact_column_exists_anywhere_in_the_schema(conn):
    rows = conn.execute(
        "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = current_schema()"
    ).fetchall()
    forbidden = (
        "email",
        "tel",
        "fax",
        "resp",
        "logradouro",
        "bairro",
        "cep",
        "phone",
        "address",
    )

    offenders = [
        (t, c) for t, c in rows if any(word in c.lower() for word in forbidden)
    ]

    assert offenders == []


def test_csv_module_still_reads_the_fixture_header():
    """Sanity check of the fixture itself: 47 columns, like the real file."""
    assert len(next(csv.reader(io.StringIO(HEADER), delimiter=";"))) == 47
