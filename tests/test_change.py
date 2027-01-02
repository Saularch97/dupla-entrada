"""Questions about a change (graph/change.py): the year before is fetched and code sets the direction."""

import runpy
from datetime import date
from decimal import Decimal

import pytest
from test_numeric_branch import item

from dupla_entrada.graph.answer import (
    LABELS,
    SYSTEM,
    build_user_prompt,
    deterministic_failure,
    sources_of,
    synthesize_node,
    verify_node,
)
from dupla_entrada.graph.change import (
    CHANGE_REMINDER,
    about_another_company,
    add_comparison,
    asks_change,
    change_lines,
    direction,
    next_quarter_end,
    usable_for_year,
    visible,
    without_quarters,
    year_evidence,
)
from dupla_entrada.graph.fake_llm import FakeLLM
from dupla_entrada.graph.numeric import Plan, PlanSpec, plan_node
from dupla_entrada.graph.reasons import NO_REASON, Chosen
from dupla_entrada.rag.generate import Answer

WHY = "Por que o lucro da Suzano mudou em 2025?"
PROFIT = (
    "operating_result",
    "financial_result",
    "income_tax",
    "discontinued_operations",
)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        (WHY, True),
        ("Por que o lucro caiu?", True),
        ("O que explica a queda da receita da Vale?", True),
        ("Como a receita da WEG evoluiu em 2025?", True),
        ("pq o lucro subiu", True),
        ("Qual o lucro da Suzano em 2025?", False),
        ("Quanto cresceu a receita da Localiza em 2025?", False),
        ("Por que a Vale emitiu debêntures?", False),
        ("A Magazine Luiza mudou de diretor?", False),
        ("Como foi o maior lucro da Vale?", False),
        ("Por que a Vale tem a menor dívida?", False),
    ],
)
def test_only_why_or_how_it_changed_asks_for_a_comparison(question, expected):
    assert asks_change(question) is expected


def keys(items):
    return [(i["metric"], i["fiscal_year"]) for i in items]


def test_the_year_before_and_the_growth_are_added_once():
    extra = add_comparison([item(year=2025)], WHY)
    assert keys(extra) == [("net_income", 2024), ("yoy_growth", 2025)]
    assert all(i["auto"] for i in extra)
    growth = item(metric="yoy_growth", year=2025, base_metric="revenue")
    assert keys(add_comparison([growth], WHY)) == [("revenue", 2025), ("revenue", 2024)]


def test_nothing_is_added_when_it_is_not_needed():
    assert add_comparison([item(year=2025)], "Qual o lucro em 2025?") == []
    assert add_comparison([item(year=2024), item(year=2025)], WHY) == []


def test_plan_metrics_adds_valid_items_and_hides_the_ones_that_do_not_apply():
    def plan(metric):
        spec = PlanSpec(cvm_code=1, metrics=[metric], fiscal_years=[2025])
        node = plan_node(
            FakeLLM([Plan(items=[spec])]),
            lambda codes: dict.fromkeys(codes, "non_financial"),
            lambda code: 2025,
        )
        return node({"question": WHY, "entities": [{"cvm_code": 1, "name": "X"}]})

    assert keys(plan("net_income")["plan"]) == [
        ("net_income", 2025),
        ("net_income", 2024),
        ("yoy_growth", 2025),
        *((part, year) for year in (2025, 2024) for part in PROFIT),
    ]
    rejected = plan("financial_intermediation_income")
    assert rejected["plan"] == [] and len(rejected["plan_rejected"]) == 1


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        (-7, 13, "prejuízo para lucro"),
        (7, -13, "lucro para prejuízo"),
        (-7, -3, "MELHOROU, o prejuízo diminuiu"),
        (-3, -7, "PIOROU, o prejuízo aumentou"),
        (3, 7, "AUMENTOU"),
        (7, 3, "CAIU"),
        (7, 7, "NÃO MUDOU"),
    ],
)
def test_direction_of_a_profit_or_loss(before, after, expected):
    assert expected in direction("net_income", Decimal(before), Decimal(after))


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        (-7, 13, "AUMENTOU, passou de negativo para positivo"),
        (7, -13, "CAIU, passou de positivo para negativo"),
        (-7, -3, "AUMENTOU, ficou menos negativo"),
        (-3, -7, "CAIU, ficou mais negativo"),
        (3, 7, "AUMENTOU"),
    ],
)
def test_other_metrics_name_the_sign_without_loss_words(before, after, expected):
    assert direction("equity", Decimal(before), Decimal(after)) == expected


def outcome(value, year, metric="net_income", auto=False, error=None, **fields):
    request = item(metric=metric, year=year)
    if metric == "yoy_growth":
        request["base_metric"] = "net_income"
    if auto:
        request["auto"] = True
    result = {
        "metric": metric,
        "value": value,
        "unit": "ratio" if metric == "yoy_growth" else "BRL",
        "label": "",
        "scope": "consolidated",
        "cvm_code": 1,
        "company_name": "SUZANO",
        "fiscal_year_end": f"{year}-12-31",
        "version": 1,
        "doc_id": 1,
        "provenance": [],
        "plan_type": "non_financial",
        "rule_version": "1",
        **fields,
    }
    return {
        "request": request,
        "result": None if error else result,
        "error": {"error": "no data", "type": error} if error else None,
    }


NOW = outcome("13437687000", 2025)
BEFORE = outcome("-7044706000", 2024, auto=True)
GROWTH = outcome("2.9074", 2025, "yoy_growth", auto=True)


def test_the_prompt_states_the_direction_and_both_values():
    state = {"question": WHY, "numeric_results": [NOW, BEFORE, GROWTH]}
    prompt = build_user_prompt(state)
    assert "MELHOROU, passou de prejuízo para lucro" in prompt
    assert (
        "de prejuízo de R$ 7,04 bilhões (exercício 2024)" in prompt
        and "R$ 13,44 bilhões" in prompt
    )
    assert "290" not in prompt  # a growth over a loss is not shown
    assert [s["fiscal_year_end"][:4] for s in sources_of(state)] == ["2025", "2024"]


def test_other_questions_keep_the_prompt_they_had():
    prompt = build_user_prompt({"question": "Qual o lucro?", "numeric_results": [NOW]})
    assert "VARIAÇÕES" not in prompt and "VARIAÇÕES" not in SYSTEM


def test_without_the_level_of_the_year_before_the_growth_gives_the_direction():
    missing = outcome("0", 2023, auto=True, error="PeriodNotFound")
    growth = outcome("-1.49", 2024, "yoy_growth", auto=True)
    results = [outcome("-7044706000", 2024), missing, growth]
    (line,) = change_lines(results, LABELS, WHY)
    assert "CAIU no exercício 2024" in line and "negativo" not in line
    assert visible(results) == [results[0], growth]  # the failed extra is not reported


def test_without_any_comparison_the_model_is_told_not_to_guess():
    (line,) = change_lines([NOW], LABELS, WHY)
    assert "não diga se subiu ou caiu" in line


def test_values_of_different_scopes_are_not_compared():
    other = outcome("1", 2024, auto=True, scope="individual")
    (line,) = change_lines([NOW, other], LABELS, WHY)
    assert "sem dado do exercício anterior" in line


def test_eps_is_compared_within_each_share_class():
    def eps(value, year, label):
        return outcome(value, year, "eps", label=label, unit="BRL_per_share")

    results = [eps("2", 2025, "ON"), eps("3", 2025, "PN"), eps("1", 2024, "ON"), eps("4", 2024, "PN")]  # fmt: skip
    on, pn = change_lines(results, LABELS, WHY)
    assert "(ON): AUMENTOU" in on and "(PN): CAIU" in pn


def test_two_named_years_get_one_line_and_other_questions_get_none():
    results = [NOW, outcome("-7044706000", 2024)]
    assert len(change_lines(results, LABELS, WHY)) == 1
    assert change_lines(results, LABELS, "Qual o lucro em 2024 e 2025?") == []


def test_the_year_before_alone_does_not_answer_for_a_missing_year():
    state = {
        "question": WHY,
        "intent": "numeric",
        "numeric_results": [outcome("0", 2026, error="PeriodNotFound"), outcome("1", 2025, auto=True)],
    }  # fmt: skip
    _, status, reason = deterministic_failure(state)
    assert (status, reason) == ("refused", "no_data")


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("No 4T25, o lucro subiu. Esse resultado reflete o câmbio.", ""),
        ("No quarto trimestre de 2025 o lucro subiu.", ""),
        ("O lucro foi maior que no mesmo período de 2024 e no 4T24.", ""),
        ("Em 31 de dezembro de 2025, após o 4T25, a dívida caiu.", ""),
        ("Em 2025, o lucro subiu. Isso reflete o câmbio.", "Em 2025, o lucro subiu.\nIsso reflete o câmbio."),
        ("O lucro caiu no trimestre e no ano.", "O lucro caiu no trimestre e no ano."),
        ("R$ milhões 4T25 4T24 2025 2024", "R$ milhões 4T25 4T24 2025 2024"),
        ("No 4T25 o lucro subiu. No ano, o lucro caiu.", "No ano, o lucro caiu."),
        ("Em 2025 o lucro subiu.\n\nResultados 4T25 | 9\n\nA receita ajudou.", "Em 2025 o lucro subiu.\nA receita ajudou."),
        ("A companhia vendeu uma fábrica.", "A companhia vendeu uma fábrica."),
    ],
)  # fmt: skip
def test_sentences_about_a_quarter_are_removed(text, left):
    assert without_quarters(text) == left


def test_a_stray_year_does_not_turn_a_quarter_into_the_year():
    """Copel: the PDF has two columns and "2025." of the other column fell inside the sentence."""
    text = (
        "A Copel registrou lucro de R$ 1.066,6 milhões no 4T25. Este resultado foi "
        "compensado pelo menor 2025. Resultado financeiro (-R$ 130,6 milhões)."
    )
    assert without_quarters(text) == ""


def test_annual_results_reach_the_model_without_the_fourth_quarter():
    year = "Em 2025, o lucro cresceu com a valorização do real e com a redução das despesas operacionais da companhia."
    both = passage(1, "2025-12-31", text=f"{year} No 4T25, o EBIT subiu 18%.")
    only_quarter = passage(2, "2025-12-31", text="No 4T25, o EBIT subiu 18%.")
    (kept_passage,) = year_evidence([both, only_quarter], [NOW, BEFORE], WHY)
    assert (kept_passage["n"], kept_passage["text"]) == (1, year)
    assert "4T25" in both["text"]  # the state is not changed


def test_a_list_after_a_blank_line_still_belongs_to_the_quarter():
    text = "O lucro foi de R$ 1,9 bilhão no 4T25, influenciado por:\n\n▪ Efeito positivo de R$ 788,1 milhões\n\n▪ Impacto negativo do GSF"
    assert without_quarters(text) == ""


@pytest.mark.parametrize(("size", "stays"), [(99, False), (100, True)])
def test_a_passage_with_only_a_heading_left_is_dropped(size, stays):
    left = "Em 2025 " + "x" * (size - 8)
    evidence = [passage(1, "2025-12-31", text=f"{left}\n\nNo 4T25 caiu.")]
    assert kept(evidence) == ([1] if stays else [])


@pytest.mark.parametrize(("size", "left"), [(80, "A receita ajudou."), (81, "")])
def test_only_a_short_line_with_a_bar_is_a_page_mark(size, left):
    line = "Resultados 4T25 | ".ljust(size, "x")
    assert without_quarters(f"{line}\n\nA receita ajudou.") == left


# the question asks for something else too, so the model writes the answer
MORE = Chosen(asks_more=True, chosen=[])


def test_the_answer_is_verified_against_the_original_passage():
    original = "Em 2025 a receita foi de R$ 5,55 bilhões e cresceu com novos contratos de longo prazo no mercado externo.\n\nNo 4T25 caiu."
    state = {"question": WHY, "intent": "mixed", "numeric_results": [NOW, BEFORE], "evidence": [passage(1, "2025-12-31", text=original)], "evidence_ok": True}  # fmt: skip
    answer = Answer(conclusive=True, answer="A receita foi de R$ 5,55 bilhões [1].", citations=[1])  # fmt: skip
    llm = FakeLLM([MORE, answer])
    out = synthesize_node(llm)(state)
    assert "No 4T25 caiu" not in llm.prompts[1]
    assert state["evidence"][0]["text"] == original
    assert verify_node({**state, **out, "numeric_results": []})["verdict"]["ok"]


def test_a_notice_from_after_the_next_year_does_not_explain_this_one():
    """Vale: a notice of April 2026 was given as the cause of the debt of 2024."""
    notices = [passage(n, d, category="Comunicado ao Mercado", text="emitiu dívida") for n, d in
               ((1, "2024-06-01"), (2, "2025-12-31"), (3, "2026-01-02"), (4, None))]  # fmt: skip
    usable = usable_for_year(notices, {date(2024, 12, 31)})
    assert [e["n"] for e in usable] == [1, 2, 4]


@pytest.mark.parametrize(
    ("text", "another"),
    [
        ("O lucro líquido recorrente foi de R$ 55,4 milhões, 19% abaixo.", True),  # Copel COM
        ("O lucro líquido foi de R$ 2,7 bilhões.", False),
        ("O lucro líquido ajustado foi de R$ 3.382,9 milhões.", False),
        ("O lucro líquido foi de R$ 55,4 milhões e o lucro líquido total de R$ 2,7 bilhões.", False),
        ("O lucro líquido foi de US$ 55,4 milhões.", False),  # only reais are compared
        ("O EBITDA foi de R$ 55,4 milhões.", False),
        ("O lucro líquido foi de R$ 2,7 mil milhões.", False),  # a billion
        ("O lucro líquido foi de R$ 2.687.939 mil.", False),
        ("O lucro líquido subiu 19%.", False),
    ],
)  # fmt: skip
def test_a_profit_ten_times_away_belongs_to_another_company(text, another):
    facts = [{"metric": "net_income", "value": "-2687939000"}]
    assert about_another_company(text, facts) is another
    assert not about_another_company(text, [])


@pytest.mark.parametrize(
    ("text", "another"),
    [
        ("A receita financeira foi de R$ 30 milhões no ano.", False),
        ("A receita do segmento de serviços foi de R$ 30 milhões no ano.", False),
        ("A receita líquida foi de R$ 30 milhões no ano.", True),
        ("A receita operacional líquida foi de R$ 9 bilhões no ano.", False),
    ],
)
def test_a_small_part_of_the_revenue_is_not_another_company(text, another):
    facts = [{"metric": "revenue", "value": "9000000000"}]
    assert about_another_company(text, facts) is another


def test_a_passage_is_compared_with_the_company_that_filed_it():
    text = "No ano, o lucro líquido foi de R$ 55,4 milhões, com menor despesa operacional e menos tributos."
    big, small = NOW["result"], NOW["result"] | {"cvm_code": 99, "value": "55400000"}
    evidence = [
        passage(1, "2025-12-31", text=text) | {"cvm_code": big["cvm_code"]},
        passage(2, "2025-12-31", text=text) | {"cvm_code": 99},
    ]
    assert kept(evidence, (NOW, NOW | {"result": small})) == [2]


def test_the_profit_of_a_subsidiary_is_not_sent_to_the_model():
    small = passage(1, "2025-12-31", text="No ano, o lucro líquido foi de R$ 55,4 milhões, com menor despesa operacional e menos tributos.")  # fmt: skip
    assert kept([small, passage(2, "2025-12-31")]) == [2]


def test_the_quarter_judge_must_quote_a_quarter():
    names = runpy.run_path("scripts/eval_mixed.py")["names_a_quarter"]
    assert names("o EBIT subiu 18% no 4T25") and names("no quarto trimestre")
    assert not names("maiores despesas financeiras no ano") and not names("")


def test_a_new_eval_run_keeps_the_hand_written_reading():
    reading_of = runpy.run_path("scripts/eval_mixed.py")["reading_of"]
    report = "# Mixed\n\n| a |\n\n## Reading (1)\n\nx\n\n## Reading (2)\n\ny\n"
    assert reading_of(report) == "\n## Reading (1)\n\nx\n\n## Reading (2)\n\ny\n"
    assert reading_of("# Mixed\n") == ""


def test_the_eval_stops_before_any_model_call_when_a_direction_is_missing():
    check = runpy.run_path("scripts/eval_mixed.py")["require_directions"]
    check({"Vale": "down"}, ["Vale"])
    with pytest.raises(SystemExit, match="Suzano"):
        check({"Vale": "down"}, ["Vale", "Suzano"])


def passage(
    n,
    ref_date,
    category="Dados Econômico-Financeiros",
    text="lucro maior",
    delivered_at=None,
):
    return {
        "n": n,
        "chunk_id": str(n),
        "text": text,
        "link": "",
        "label": f"X - {ref_date}",
        "category": category,
        "ref_date": ref_date,
        "delivered_at": delivered_at,
    }


def kept(evidence, results=(NOW, BEFORE, GROWTH), question=WHY):
    return [e["n"] for e in year_evidence(evidence, list(results), question)]


@pytest.mark.parametrize(
    ("ref_date", "stays"),
    [
        ("2025-03-31", False),
        ("2025-09-30", False),
        ("2025-12-31", True),
        ("2026-02-23", True),  # the annual results, dated by their delivery
        ("2026-03-31", False),  # already the next year
        (None, True),
    ],
)
def test_results_that_do_not_cover_the_year_are_not_evidence(ref_date, stays):
    assert kept([passage(1, ref_date)]) == ([1] if stays else [])


@pytest.mark.parametrize(
    ("delivered_at", "stays"),
    [
        ("2026-03-31", True),  # annual results filed on the last legal day
        ("2026-05-06", False),  # the first quarter of the next year
        (None, False),  # unknown: withheld, the safer side
    ],
)
def test_on_the_deadline_the_delivery_date_tells_the_year_from_the_quarter(
    delivered_at, stays
):
    evidence = [passage(1, "2026-03-31", delivered_at=delivered_at)]
    assert kept(evidence) == ([1] if stays else [])


@pytest.mark.parametrize("day", ["2026-04-01", "2026-04-02", "2026-05-06"])
def test_a_quarter_filing_is_not_annual_because_it_is_dated_by_its_delivery(day):
    assert kept([passage(1, day, delivered_at=day)]) == []


@pytest.mark.parametrize(
    ("year_end", "expected"),
    [
        ("2025-12-31", "2026-03-31"),
        ("2027-12-31", "2028-03-31"),  # leap year: 91 days
        ("2025-03-31", "2025-06-30"),
        ("2025-06-30", "2025-09-30"),
        ("2025-09-30", "2025-12-31"),
        ("2025-11-30", "2026-02-28"),
    ],
)
def test_the_next_quarter_ends_on_the_last_day_of_the_third_month(year_end, expected):
    assert next_quarter_end(date.fromisoformat(year_end)).isoformat() == expected


def test_the_deadline_follows_a_fiscal_year_that_does_not_end_in_december():
    march = outcome("-55950000", 2025, fiscal_year_end="2025-03-31")
    evidence = [passage(1, "2025-06-30", delivered_at="2025-06-30"), passage(2, "2025-06-30", delivered_at="2025-08-14")]  # fmt: skip
    assert kept(evidence, [march]) == [1]


def test_a_fact_without_category_or_date_stays():
    fact = {"n": 1, "chunk_id": "audit:1:2025", "text": "SEM RESSALVA", "link": "", "label": "Parecer"}  # fmt: skip
    assert kept([fact]) == [1]


def test_with_two_fiscal_year_ends_the_results_of_both_stay():
    march = outcome("-55950000", 2025, fiscal_year_end="2025-03-31")
    evidence = [passage(1, "2025-03-31"), passage(2, "2025-09-30"), passage(3, "2025-12-31")]  # fmt: skip
    assert kept(evidence, [NOW, march]) == [1, 3]


def test_when_every_passage_is_a_quarter_the_answer_has_no_citation():
    state = {"question": WHY, "intent": "mixed", "numeric_results": [NOW, BEFORE], "evidence": [passage(1, "2025-03-31")], "evidence_ok": True}  # fmt: skip
    text = "Os documentos consultados não explicam a mudança"
    llm = FakeLLM(
        [MORE, Answer(conclusive=False, answer=f"{text} [1].", citations=[1])]
    )
    out = synthesize_node(llm)(state)
    assert "EVIDÊNCIAS:\n(nenhuma)" in llm.prompts[1]
    assert (out["draft"], out["citations"]) == (f"{text}.", [])
    assert out["status"] == "answered"


def test_the_window_follows_the_fiscal_year_of_the_company():
    march = outcome("-55950000", 2025, fiscal_year_end="2025-03-31")
    evidence = [passage(1, "2024-12-31"), passage(2, "2025-03-31"), passage(3, "2025-06-30")]  # fmt: skip
    assert kept(evidence, [march]) == [2]


def test_other_documents_stay_unless_they_report_a_quarter():
    notice = "Comunicado ao Mercado"
    evidence = [
        passage(1, "2025-05-10", notice, "A companhia vendeu uma fábrica."),
        passage(2, "2025-11-04", notice, "No 3T25 o lucro subiu."),
    ]
    assert kept(evidence) == [1]


def test_questions_about_a_quarter_or_without_a_change_keep_all_the_evidence():
    evidence = [passage(1, "2025-03-31")]
    assert kept(evidence, question="Por que o lucro caiu no 1T25?") == [1]
    assert kept(evidence, question="Qual o lucro em 2025?") == [1]
    assert kept(evidence, results=[]) == [1]


def test_synthesize_does_not_send_or_accept_a_quarter_as_the_cause():
    evidence = [passage(1, "2025-03-31", text="câmbio do trimestre"), passage(3, "2025-12-31", text="câmbio do ano")]  # fmt: skip
    state = {"question": WHY, "intent": "mixed", "numeric_results": [NOW, BEFORE], "evidence": evidence, "evidence_ok": True}  # fmt: skip
    good = Answer(conclusive=True, answer="O câmbio do ano ajudou [3].", citations=[3])
    llm = FakeLLM([MORE, good])
    out = synthesize_node(llm)(state)
    assert "câmbio do ano" in llm.prompts[1]
    assert CHANGE_REMINDER in llm.prompts[1]
    assert NO_REASON in llm.prompts[1]
    assert "câmbio do trimestre" not in llm.prompts[1]
    assert [c["n"] for c in out["citations"]] == [3]
    bad = Answer(conclusive=True, answer="O câmbio ajudou [1].", citations=[1])
    assert "citação" in synthesize_node(FakeLLM([MORE, bad]))(state)["feedback"][0]
