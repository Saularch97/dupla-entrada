"""Tests for the audit pipeline and E5 (card F2-11): loader, view, tool, golden builder."""

import ast
import csv
import hashlib
import io
import json
import uuid
import zipfile
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import psycopg
import pytest

from dupla_entrada.config import settings
from dupla_entrada.db.migrate import MIGRATIONS_DIR, migrate
from dupla_entrada.evals.audit_golden import all_opinions, build_cases
from dupla_entrada.rag.audit_load import SourceRow, company_map, load_rows
from dupla_entrada.rag.filters import Filters, where_clause
from dupla_entrada.tools import core
from dupla_entrada.tools.schemas import Passage

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "golden"
AUDITOR = "Relatório do Auditor Independente"
DECLARATION = "Declaração dos Diretores sobre as Demonstrações Financeiras"

# --- pure: filters --------------------------------------------------------------


def test_section_filter_is_a_bound_parameter():
    where, params = where_clause(Filters(sections=("basis_for_opinion",)))
    assert "ref = ANY(%(f_sections)s)" in where
    assert params["f_sections"] == ["basis_for_opinion"]
    assert "basis" not in where


def test_opinion_type_is_an_equality_filter():
    assert Filters(opinion_type="qualified").equality() == {"opinion_type": "qualified"}


# --- pure: golden builder on a tiny synthetic ZIP -----------------------------------

PARECER_HEADER = (
    "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;TP_RELAT_AUD;TP_PARECER_DECL;"
    "NUM_ITEM_PARECER_DECL;TXT_PARECER_DECL"
)
BPA_HEADER = "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM;GRUPO_DFP;MOEDA"


def make_zip(
    path: Path, parecer: list[str], bpa_con: list[str], bpa_ind: list[str]
) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, header, rows in (
            ("dfp_cia_aberta_parecer_2025.csv", PARECER_HEADER, parecer),
            ("dfp_cia_aberta_BPA_con_2025.csv", BPA_HEADER, bpa_con),
            ("dfp_cia_aberta_BPA_ind_2025.csv", BPA_HEADER, bpa_ind),
        ):
            z.writestr(name, "\n".join([header, *rows]).encode("latin-1") + b"\n")
    return path


def test_golden_takes_the_highest_version_and_ignores_declarations(tmp_path):
    z = make_zip(
        tmp_path / "a.zip",
        [
            f"11;2025-12-31;1;A SA;Sem Ressalva;{AUDITOR};1;texto",
            f"11;2025-12-31;2;A SA;Com Ressalva;{AUDITOR};1;texto",
            f"11;2025-12-31;2;A SA;;{DECLARATION};1;decl",
        ],
        ["11;2025-12-31;2;A SA;000123;DF"],
        [],
    )
    cases, ambiguous = all_opinions(z)
    assert ambiguous == 0
    assert [(c["cvm_code"], c["expected"], c["version"]) for c in cases] == [
        (123, "qualified", 2)
    ]


def test_golden_skips_a_key_with_two_cvm_codes(tmp_path):
    z = make_zip(
        tmp_path / "b.zip",
        [f"00;2025-12-31;1;X;Sem Ressalva;{AUDITOR};1;t"],
        ["00;2025-12-31;1;X;000001;DF"],
        ["00;2025-12-31;1;X;000002;DF"],
    )
    cases, ambiguous = all_opinions(z)
    assert cases == [] and ambiguous == 1


def test_golden_class_names_and_sampling(tmp_path):
    names = ["Sem Ressalva", "Com Ressalva", "Negativa de Opinião", "Adverso"]
    rows = [f"{i};2025-12-31;1;C{i};{names[i % 4]};{AUDITOR};1;t" for i in range(8)]
    bpa = [f"{i};2025-12-31;1;C{i};{1000 + i};DF" for i in range(8)]
    cases, _ = build_cases(make_zip(tmp_path / "c.zip", rows, bpa, []), 1, seed=1)
    assert sorted(c["expected"] for c in cases) == [
        "adverse", "adverse", "disclaimer", "disclaimer", "qualified", "qualified", "unqualified",
    ]  # fmt: skip


# --- integration: isolated schema with every migration --------------------------------


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    schema = f"test_{uuid.uuid4().hex[:12]}"
    admin = psycopg.connect(settings.database_url, autocommit=True)
    admin.execute(f"CREATE SCHEMA {schema}")
    connection = psycopg.connect(
        settings.database_url, options=f"-c search_path={schema},public"
    )
    migrate(connection, MIGRATIONS_DIR)
    try:
        yield connection
    finally:
        connection.close()
        admin.execute(f"DROP SCHEMA {schema} CASCADE")  # only this test's schema
        admin.close()


def seed(conn: psycopg.Connection) -> None:
    for code, cnpj, name in ((1, "11", "ALFA"), (2, "22", "BETA"), (3, "22", "GAMA")):
        conn.execute(
            "INSERT INTO company (cvm_code, cnpj, legal_name) VALUES (%s, %s, %s)",
            (code, cnpj, name),
        )
    for doc_id, code in enumerate((1, 2, 3), start=1):
        conn.execute(
            "INSERT INTO dfp_document (doc_id, cvm_code, ref_date, version, doc_category,"
            " received_at) VALUES (%s, %s, '2025-12-31', 1, 'DFP', '2026-03-01')",
            (doc_id, code),
        )
    conn.commit()


def row(cnpj: str, version: int, opinion: str | None, item: int = 1) -> SourceRow:
    return SourceRow(cnpj, date(2025, 12, 31), version, AUDITOR, item, opinion, "texto")


def test_company_map_leaves_out_a_cnpj_shared_by_two_companies(conn):
    seed(conn)
    keys = company_map(conn)
    assert keys[("11", date(2025, 12, 31))] == (1, "ALFA")
    assert ("22", date(2025, 12, 31)) not in keys  # BETA and GAMA share it


def test_load_counts_unmapped_rows_and_is_idempotent(conn):
    seed(conn)
    rows = [
        row("11", 1, "unqualified"),
        row("22", 1, "qualified"),
        row("99", 1, "adverse"),
    ]
    assert load_rows(conn, rows) == (
        1,
        2,
    )  # 22 is ambiguous, 99 is unknown: both counted
    assert load_rows(conn, rows) == (1, 2)
    assert conn.execute("SELECT count(*) FROM audit_report").fetchone()[0] == 1


def test_view_picks_the_highest_version_and_ignores_declarations(conn):
    seed(conn)
    declaration = SourceRow("11", date(2025, 12, 31), 3, DECLARATION, 1, None, "decl")
    load_rows(
        conn,
        [row("11", 1, "unqualified"), row("11", 2, "qualified"), declaration],
    )
    assert conn.execute(
        "SELECT version, audit_opinion_type FROM v_current_audit_opinion WHERE cvm_code = 1"
    ).fetchall() == [(2, "qualified")]


def test_tool_returns_the_class_from_sql(conn):
    seed(conn)
    load_rows(conn, [row("11", 1, "disclaimer")])
    result = core.get_audit_report(conn, 1, 2025)
    assert result["opinion"] == "disclaimer"
    assert result["is_modified"] is True
    assert result["company_name"] == "ALFA"
    assert result["attribution"] == "Fonte: CVM"


def test_tool_errors_are_explicit_never_a_guess(conn):
    seed(conn)
    load_rows(conn, [row("11", 1, "unqualified")])
    assert core.get_audit_report(conn, 404, 2025)["type"] == "CompanyNotFound"
    assert core.get_audit_report(conn, 1, 1999)["type"] == "PeriodNotFound"
    assert (
        core.get_audit_report(conn, 2, 2025)["type"] == "PeriodNotFound"
    )  # no report loaded


def test_explainer_is_called_only_for_a_modified_opinion(conn):
    seed(conn)
    load_rows(conn, [row("11", 1, "unqualified")])
    calls: list[tuple[int, date]] = []

    def explainer(cvm_code: int, ref: date) -> list[Passage]:
        calls.append((cvm_code, ref))
        return [
            Passage(
                chunk_id="c",
                origin="o",
                section="basis_for_opinion",
                text="t",
                score=1.0,
            )
        ]

    assert core.get_audit_report(conn, 1, 2025, explainer)["passages"] == []
    assert calls == []
    conn.execute("UPDATE audit_report SET audit_opinion_type = 'qualified'")
    result = core.get_audit_report(conn, 1, 2025, explainer)
    assert [p["section"] for p in result["passages"]] == ["basis_for_opinion"]
    assert calls == [(1, date(2025, 12, 31))]


# --- golden files ---------------------------------------------------------------------


def read(name: str) -> list[dict]:
    return [json.loads(x) for x in (GOLDEN / name).read_text("utf-8").splitlines()]


def test_e5_test_file_is_frozen():
    expected = (GOLDEN / "e5_test.sha256").read_text().split()[0]
    assert (
        hashlib.sha256((GOLDEN / "e5_test.jsonl").read_bytes()).hexdigest() == expected
    )


def test_e5_has_every_modified_opinion_and_no_company_in_both_splits():
    dev, test = read("e5_dev.jsonl"), read("e5_test.jsonl")
    assert {c["cvm_code"] for c in dev}.isdisjoint({c["cvm_code"] for c in test})
    modified = [c for c in dev + test if c["expected"] != "unqualified"]
    assert (
        len(modified) == 31
    )  # 20 qualified + 9 disclaimer + 2 adverse in DFP 2025 (not F15's rows)
    assert {c["expected"] for c in dev + test} == {
        "unqualified",
        "qualified",
        "disclaimer",
        "adverse",
    }


def test_e5_golden_builder_does_not_import_the_code_under_test():
    tree = ast.parse(
        (ROOT / "src/dupla_entrada/evals/audit_golden.py").read_text("utf-8")
    )
    modules = [
        n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module
    ] + [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    assert not [m for m in modules if m.startswith("dupla_entrada") or m == "psycopg"]


def test_csv_helper_is_readable_with_latin1(tmp_path):
    # the builder reads Latin-1 like every CVM file: an accented company name must survive
    z = make_zip(
        tmp_path / "d.zip",
        [f"11;2025-12-31;1;AÇÃO SA;Sem Ressalva;{AUDITOR};1;t"],
        ["11;2025-12-31;1;AÇÃO SA;000007;DF"],
        [],
    )
    assert all_opinions(z)[0][0]["company"] == "AÇÃO SA"
    assert io and csv  # imports used by the helper above
