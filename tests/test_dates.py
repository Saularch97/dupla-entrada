from dupla_entrada.graph.answer import Answer, fact_line, synthesize_node
from dupla_entrada.verify.dates import unsupported_payment_dates

RECORD = "A data de corte para pagamento dos dividendos será o dia 07 de março de 2025."
PAID = (
    "O pagamento ocorrerá assim: (i) em 7 de janeiro de 2026, será pago R$ 1,24; "
    "(ii) em 4 de março de 2026, será pago R$ 0,76."
)


def test_a_record_date_does_not_support_a_payment():
    for claim in (
        "pagamento previsto para março de 2025",
        "pago em 7 de março de 2025",
    ):
        assert unsupported_payment_dates(f"Há {claim}.", [RECORD, PAID])


def test_real_payment_dates_pass_in_words_or_numbers():
    ok = "Será pago em 7 de janeiro de 2026. Os pagamentos ocorrem em março de 2026."
    assert unsupported_payment_dates(ok, [PAID]) == []
    table = "Data de pagamento 21/11/2025 para as ações."
    assert (
        unsupported_payment_dates("Pagamento em 21 de novembro de 2025.", [table]) == []
    )


def test_a_date_with_another_role_is_not_a_payment_claim():
    for text in (
        "Com data de corte para pagamento em 7 de março de 2025.",
        "O pagamento de JCP, já deliberado em novembro de 2024.",
    ):
        assert unsupported_payment_dates(text, [RECORD]) == []


def result(metric="net_income", scope="consolidated"):
    return {
        "metric": metric,
        "scope": scope,
        "company_name": "X",
        "value": "1000000000",
        "unit": "BRL",
        "fiscal_year_end": "2025-12-31",
        "version": 1,
    }


def test_only_consolidated_net_income_says_it_includes_non_controlling_shareholders():
    assert "não controladores" in fact_line(result())
    assert "não controladores" not in fact_line(result(scope="individual"))
    assert "não controladores" not in fact_line(result(metric="revenue"))


class Says:
    def __init__(self, **answer):
        self.answer = Answer(**answer)

    def parse(self, system, user, schema):
        return self.answer


def test_an_answer_with_a_verified_figure_survives_conclusive_false_and_loses_the_label():
    llm = Says(
        conclusive=False, answer="O lucro foi R$ 1 bilhão [FATOS].", citations=[]
    )
    state = {
        "intent": "numeric",
        "question": "?",
        "numeric_results": [{"result": result()}],
    }
    out = synthesize_node(llm)(state)
    assert out["status"] == "answered" and out["draft"] == "O lucro foi R$ 1 bilhão."


def test_an_abbreviated_month_in_the_filing_supports_the_payment_date():
    cited = ["DIVIDENDOS 4T25: Pagamento a partir de 18 de mar. de 2026"]
    assert (
        unsupported_payment_dates("pagamento a partir de 18 de março de 2026", cited)
        == []
    )
    assert (
        unsupported_payment_dates("pagamento a partir de 18 de maio de 2026", cited)
        != []
    )
