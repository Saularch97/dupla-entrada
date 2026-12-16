"""Tests for the golden set (card F1-13): independence, frozen test file, split by company, pure rules."""

import ast
import json
from decimal import Decimal
from pathlib import Path

import pytest

from dupla_entrada.evals import golden
from dupla_entrada.evals.golden import expected_value, file_sha256, is_test_company

GOLDEN = Path("golden")


def test_golden_does_not_import_the_code_it_tests():
    """The circularity guard: the independent script must not use metrics, the database, the loader or the tools."""
    tree = ast.parse(Path(golden.__file__).read_text(encoding="utf-8"))
    imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    imported |= {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
    }

    forbidden = [m for m in imported if m.startswith(("dupla_entrada", "psycopg"))]
    assert forbidden == []


def test_the_frozen_test_file_has_not_changed():
    """E1 to E3 test split: if this fails, someone regenerated or edited it. Never tune while looking at test."""
    expected = (GOLDEN / "golden_numeric_test.sha256").read_text().split()[0]

    assert file_sha256(GOLDEN / "golden_numeric_test.jsonl") == expected


def read(name: str) -> list[dict]:
    return [
        json.loads(line)
        for line in (GOLDEN / name).read_text(encoding="utf-8").splitlines()
    ]


def test_split_is_by_company_and_the_set_is_big_enough():
    dev, test = read("golden_numeric_dev.jsonl"), read("golden_numeric_test.jsonl")

    assert {c["cvm_code"] for c in dev}.isdisjoint({c["cvm_code"] for c in test})
    assert len(dev) + len(test) >= 300
    assert 0.1 < len(test) / (len(dev) + len(test)) < 0.3


def test_every_case_is_either_a_decimal_string_or_an_expected_unavailable():
    for case in read("golden_numeric_dev.jsonl") + read("golden_numeric_test.jsonl"):
        assert case["expected_unavailable"] == (case["expected_value"] is None)
        if case["expected_value"] is not None:
            assert Decimal(case["expected_value"]) == Decimal(
                case["expected_value"]
            )  # parses, no float rounding


def test_banks_have_no_revenue_or_gross_debt_cases():
    cases = read("golden_numeric_dev.jsonl") + read("golden_numeric_test.jsonl")
    bank_metrics = {c["metric"] for c in cases if c["cvm_code"] == 19348}  # Itaú

    assert bank_metrics == set(golden.BANK_METRICS)


def test_split_is_deterministic_and_close_to_twenty_percent():
    codes = range(1, 2001)

    assert [is_test_company(c) for c in codes] == [is_test_company(c) for c in codes]
    assert 0.15 < sum(is_test_company(c) for c in codes) / 2000 < 0.25


A = {
    "3.01": ("Receita de Venda de Bens e/ou Serviços", Decimal(1000)),
    "3.11": ("Lucro/Prejuízo Consolidado do Período", Decimal(100)),
    "3.99": ("Lucro por Ação", Decimal(0)),
    "2.03": ("Patrimônio Líquido Consolidado", Decimal(500)),
    "2.01.04": ("Empréstimos e Financiamentos", Decimal(10)),
    "2.02.01": ("Empréstimos e Financiamentos", Decimal(5)),
    "1": ("Ativo Total", Decimal(2000)),
    "1.01.01": ("Caixa e Equivalentes de Caixa", Decimal(50)),
}


@pytest.mark.parametrize(
    ("metric", "expected"),
    [
        ("net_income", 100),
        ("equity", 500),
        ("total_assets", 2000),
        ("cash", 50),
        ("revenue", 1000),
        ("gross_debt", 15),
    ],
)
def test_expected_value_rules_on_a_fixture(metric, expected):
    assert expected_value(metric, A, is_bank=False) == Decimal(expected)


def test_missing_accounts_are_none_never_zero():
    assert (
        expected_value("gross_debt", {"2.01.04": A["2.01.04"]}, is_bank=False) is None
    )
    assert (
        expected_value(
            "revenue",
            {"3.01": ("Receitas de Intermediação Financeira", Decimal(1))},
            is_bank=False,
        )
        is None
    )
    assert expected_value("net_income", {}, is_bank=False) is None


def test_bank_cash_is_level_2():
    assert expected_value(
        "cash", {"1.01": ("Caixa e Equivalentes de Caixa", Decimal(7))}, is_bank=True
    ) == Decimal(7)
