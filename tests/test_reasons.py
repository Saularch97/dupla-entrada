"""The reason of a change must be in a document, or the answer says that it was not found."""

from types import SimpleNamespace

import pytest
from openai import LengthFinishReasonError
from test_change import BEFORE, NOW, WHY, outcome, passage

from dupla_entrada.graph.answer import synthesize_node, verify_node
from dupla_entrada.graph.change import the_change
from dupla_entrada.graph.fake_llm import FakeLLM
from dupla_entrada.graph.reasons import (
    NO_REASON,
    NOT_CHECKED,
    Chosen,
    Reason,
    Told,
    candidates,
    checked_reasons,
    written_answer,
)
from dupla_entrada.graph.textual import passages_for
from dupla_entrada.rag.generate import (
    MAX_OUTPUT_TOKENS,
    TOP_EVIDENCE,
    Answer,
    LLMOutputError,
    OpenAILLM,
)

DEBT, PROFIT = "gross_debt", "net_income"
FX = "Em 2025 o lucro líquido foi influenciado pelo ganho com variação cambial."


def picked(text, metric=PROFIT, year=2025):
    return [c.sentence for c in candidates(metric, year, [{"n": 1, "text": text}])]


@pytest.mark.parametrize(
    ("metric", "year", "text"),
    [
        (PROFIT, 2025, FX),
        (PROFIT, 2025, "O Lucro Líquido teve leve redução no ano, refletindo as maiores despesas financeiras."),
        (PROFIT, 2025, "O forte crescimento das vendas em 2025 contribuiu para o lucro líquido."),
        (DEBT, 2024, "A Cemig D fez duas emissões de debêntures ao longo de 2024, tendo captado R$2,0 bilhões em março."),
        (DEBT, 2024, "Em 2024 a companhia fez o pagamento de R$2,8 bilhões em dívida."),
    ],
)  # fmt: skip
def test_a_sentence_that_gives_a_reason_is_picked(metric, year, text):
    assert picked(text, metric, year) == [text]


@pytest.mark.parametrize(
    ("metric", "year", "text"),
    [
        # from the answers reviewed on 2027-01-01
        (DEBT, 2024, "A emissão de R$ 1,5 bilhão em debêntures teve a substituição de dívidas de curto prazo."),
        (DEBT, 2024, "Captamos R$ 4.331,2 milhões e pagamos amortizações de financiamentos de R$ 4.169,0 milhões."),
        (DEBT, 2024, "A Companhia reduziu o endividamento bruto em R$2,8 bilhões ao longo do ano."),
        (DEBT, 2024, "O caixa líquido cresceu 55,1% em 2024 em razão da maior geração de caixa."),
        (DEBT, 2024, "Empréstimos 522,4 1.101,9 Endividamento Líquido (1.825,9) (1.176,9) O caixa líquido cresceu em razão da geração de caixa, não obstante o pagamento de R$ 789,8 milhões em juros."),
        (DEBT, 2024, "Em 09 de janeiro de 2025 houve a emissão de R$47,5 milhões em debêntures do contrato de 2024."),
        (PROFIT, 2025, "Receita 40.804 37.986 7,4% Custo (27.122) (25.173) Lucro 6.376 6.042 5,5% devido 1 2 3"),
        (PROFIT, 2025, "O EBITDA de 2025 cresceu, refletindo a recomposição de tarifas."),
        (PROFIT, 2025, "No 4T25 o lucro líquido subiu devido ao câmbio."),
        (PROFIT, 2025, "Em 9M25 o lucro líquido subiu devido ao câmbio."),
        (PROFIT, 2025, "Em 2024 o lucro líquido caiu devido ao câmbio."),
        (PROFIT, 2025, "O hedge tem o objetivo de tornar o lucro líquido protegido do câmbio, devido à regra fiscal."),
        (PROFIT, 2025, "O lucro líquido de 2025 foi de R$ 1,5 bilhão."),
        (PROFIT, 2025, "A Po爀琀o teve em 2025 lucro líquido maior devido à receita."),
    ],
)  # fmt: skip
def test_a_sentence_that_gives_no_reason_is_not_picked(metric, year, text):
    assert picked(text, metric, year) == []


def test_the_sentences_around_can_take_a_reason_back():
    issue = "A Gerdau concluiu em 2024 a emissão de R$ 1,5 bilhão em debêntures."
    assert picked(issue, DEBT, 2024) == [issue]
    purpose = " Os recursos tiveram como fim o alongamento do perfil."
    assert picked(issue + purpose, DEBT, 2024) == []


def test_a_sentence_glued_to_a_table_is_cut_from_it():
    assert picked(f"Dívida 2024 2023 1.031 2.868 -64,0% {FX}") == [FX]


def test_a_list_after_the_colon_is_kept():
    text = "Em 2025 o lucro líquido cresceu, explicado por: Seguros: alta de prêmios."
    assert picked(text) == [text]


def test_the_same_reason_in_two_documents_counts_once():
    evidence = [{"n": 1, "text": FX}, {"n": 2, "text": FX.replace("ganho com", "ganho da")}]  # fmt: skip
    assert [c.n for c in candidates(PROFIT, 2025, evidence)] == [1]


def chosen(claim="ganho com variação cambial", effect="raised", sentence=1, more=False):
    return Chosen(asks_more=more, chosen=[Reason(sentence=sentence, effect=effect, claim=claim)])  # fmt: skip


def told(reply, metric=PROFIT, text=FX, year=2025):
    evidence = [{"n": 4, "text": text}]
    options = candidates(metric, year, evidence)
    return checked_reasons(metric, reply, options, evidence, [])


def test_a_number_the_document_does_not_have_is_replaced_by_the_sentence():
    assert told(chosen())[0].text == "ganho com variação cambial"
    assert told(chosen("ganho de R$ 9,9 bilhões"))[0].text == f"“{FX[:-1]}”"


def test_a_sentence_that_was_not_sent_is_ignored():
    assert told(chosen(sentence=2)) == [] and told(chosen(sentence=0)) == []


def test_code_decides_the_effect_when_the_words_do():
    paid = "Em 2024 a companhia fez o pagamento de R$2,8 bilhões em dívida."
    assert told(chosen("dívida paga"), DEBT, paid, 2024)[0].effect == "lowered"
    affected = "Em 2025 o lucro líquido foi afetado por novas regras de imposto."
    assert told(chosen("novas regras"), text=affected)[0].effect == "unclear"


def ask(reply, outcomes=(NOW, BEFORE), text=FX, question=WHY, **more):
    state = {"question": question, "intent": "mixed", "numeric_results": list(outcomes), "evidence": [passage(1, "2025-12-31", text=text)], "evidence_ok": True, **more}  # fmt: skip
    llm = FakeLLM(reply)
    out = synthesize_node(llm)(state)
    return out, verify_node({**state, **out})["verdict"]["ok"], llm


def test_the_answer_has_both_values_and_the_reason_with_its_source():
    out, ok, _ = ask([chosen()])
    assert "prejuízo para lucro, de prejuízo de R$ 7,04 bilhões (2024) para R$ 13,44 bilhões (2025)" in out["draft"]  # fmt: skip
    assert out["draft"].endswith("Motivo, segundo os documentos: ganho com variação cambial [1].")  # fmt: skip
    assert [c["n"] for c in out["citations"]] == [1] and ok


def test_without_a_reason_the_answer_keeps_the_values_and_says_so():
    out, ok, _ = ask([Chosen(asks_more=False, chosen=[])])
    assert "R$ 13,44 bilhões (2025)" in out["draft"] and NO_REASON in out["draft"]
    assert out["citations"] == [] and out["status"] == "answered" and ok


@pytest.mark.parametrize(("effect", "words"), [("lowered", "lado contrário"), ("unclear", "sem dizer se explicam")])  # fmt: skip
def test_what_does_not_explain_the_direction_is_told_apart(effect, words):
    out, _, _ = ask([chosen(effect=effect)])
    assert NO_REASON in out["draft"] and words in out["draft"]
    assert "Motivo, segundo" not in out["draft"]


def test_a_failed_call_is_not_told_as_no_reason():
    class FailsOnce(FakeLLM):
        def parse(self, system, user, schema):
            if schema is Chosen:
                raise LLMOutputError("length")
            return super().parse(system, user, schema)

    answer = Answer(conclusive=True, answer=f"Subiu. {NOT_CHECKED}", citations=[])
    llm = FailsOnce([answer])
    state = {"question": WHY, "intent": "mixed", "numeric_results": [NOW, BEFORE], "evidence": [], "evidence_ok": False}  # fmt: skip
    assert NO_REASON not in synthesize_node(llm)(state)["draft"]
    assert NOT_CHECKED in llm.prompts[0] and NO_REASON not in llm.prompts[0]


def test_a_fourth_reason_is_not_shown_as_the_opposite():
    change = the_change([NOW, BEFORE], WHY)
    reasons = [Told(1, f"motivo {n}", "raised") for n in range(4)]
    text, _ = written_answer(change, "O lucro", "consolidado", "", reasons)
    assert "motivo 2" in text and "motivo 3" not in text and "contrário" not in text


def test_a_list_with_a_quarter_is_not_added_to_the_sentence():
    text = (
        "Em 2025 o lucro líquido cresceu, explicado por: No 4T25 houve venda de ativos."
    )
    assert picked(text) == ["Em 2025 o lucro líquido cresceu, explicado por:"]


def test_a_reply_cut_by_the_limit_is_an_unusable_output():
    class Completions:
        def parse(self, **kwargs):
            assert kwargs["max_completion_tokens"] == MAX_OUTPUT_TOKENS
            usage = SimpleNamespace(usage=None)
            raise LengthFinishReasonError(completion=usage)

    client = SimpleNamespace(chat=SimpleNamespace(completions=Completions()))
    with pytest.raises(LLMOutputError):
        OpenAILLM("m", client=client).parse("s", "u", Chosen)


def test_only_the_reason_of_a_change_reads_more_passages():
    assert passages_for(WHY) == 10
    assert passages_for("Qual foi o lucro em 2025?") == TOP_EVIDENCE


def test_when_more_is_asked_the_model_writes_with_the_checked_reasons():
    answer = Answer(conclusive=True, answer="Subiu pelo câmbio [1].", citations=[1])
    _, _, llm = ask([chosen(more=True), answer])
    assert "MOTIVOS CONFERIDOS" in llm.prompts[1]
    assert "- [1] ganho com variação cambial (efeito: fez subir)" in llm.prompts[1]


def test_a_refused_item_is_left_to_the_model_to_mention():
    answer = Answer(conclusive=True, answer="Subiu [1].", citations=[1])
    out, _, _ = ask([chosen(), answer], plan_rejected=[{"item": "x", "reason": "y"}])
    assert out["draft"].startswith("Subiu [1].")


def test_a_restated_value_is_told():
    now = {**NOW, "result": {**NOW["result"], "original_value": "12000000000"}}
    out, ok, _ = ask([chosen()], (now, BEFORE))
    assert "original publicado de 2025 era R$ 12,00 bilhões" in out["draft"] and ok


def test_only_a_simple_change_is_written_by_code():
    assert the_change([NOW, BEFORE], WHY)
    assert the_change([NOW], WHY) is None
    assert the_change([NOW, BEFORE], "Qual o lucro em 2025?") is None
    other = outcome("1", 2025)
    other = {**other, "request": {**other["request"], "cvm_code": 99}}
    assert the_change([NOW, BEFORE, other], WHY) is None
    assert the_change([outcome("5", 2025), outcome("5", 2024, auto=True)], WHY) is None
