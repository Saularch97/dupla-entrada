"""The `classify` node: one structured LLM call decides the intent (card F3-02, E10).

The LLM only LABELS the question (intent, which companies and years it names). Everything that
follows is code: `after_classify` and `route` in `build.py` are pure functions of the label. An
`out_of_scope` question never reaches a tool. Two prompt wordings exist so the choice is measured
(`scripts/eval_routing.py`), not assumed. With a `gate` (graph/gate.py), Jev runs in parallel
and may refuse first (`scripts/eval_gate.py`).
"""

from typing import Literal

from pydantic import BaseModel, Field

from dupla_entrada.graph.gate import Gate, run_gated
from dupla_entrada.graph.state import State

Reason = Literal["investment_advice", "quote", "other"]


class Classification(BaseModel):
    intent: Literal["numeric", "textual", "mixed", "out_of_scope", "company_list"]
    refusal_reason: Reason | None = Field(
        default=None, description="só quando intent=out_of_scope"
    )
    company_texts: list[str] = Field(
        default_factory=list,
        description="cada empresa citada, exatamente como o usuário escreveu",
    )
    fiscal_years: list[int] = Field(
        default_factory=list, description="anos citados; vazio se nenhum"
    )


INTENT_RULES = """Intenções:
- numeric: pede números das demonstrações financeiras de empresas (lucro, receita, patrimônio, ativo, passivo, caixa, dívida, lucro por ação, margem, ROE, crescimento), inclusive comparações entre empresas ou anos.
- textual: pergunta sobre o CONTEÚDO de documentos: fatos relevantes, comunicados ao mercado, política de dividendos, estatuto social, parecer ou ressalva do auditor.
- mixed: precisa dos dois: um número verificado E o motivo ou contexto nos documentos (ex.: "por que o lucro caiu?").
- company_list: pede a lista das empresas cobertas por este projeto, ou quais anos ou períodos elas cobrem (ex.: "Sobre quais companhias posso obter informações?", "Quais anos você tem sobre as empresas?").
- out_of_scope: recomendação de investimento, preço ou cotação de ativos e câmbio, previsões do futuro, ou qualquer assunto que não seja informação divulgada por empresas listadas.
Se out_of_scope, preencha refusal_reason: investment_advice (comprar, vender, vale a pena investir), quote (preço, cotação, valor de mercado hoje) ou other."""

PROMPTS = {
    "v1": (
        "Você classifica perguntas de usuários sobre empresas listadas na bolsa brasileira. "
        "Devolva a intenção, as empresas citadas (como escritas) e os anos citados.\n\n"
        + INTENT_RULES
    ),
    "v2": (
        "Tarefa: rotular uma pergunta. Pense assim: (1) a pergunta é sobre empresas listadas e "
        "sobre o que elas divulgaram? Se não, out_of_scope. (2) Ela quer um número? (3) Ela quer "
        "entender conteúdo de documentos ou um motivo? Número sem motivo = numeric; motivo ou "
        "conteúdo sem número = textual; os dois = mixed. Lucro por ação é numeric, não é cotação. "
        "Liste as empresas e os anos exatamente como aparecem.\n\n" + INTENT_RULES
    ),
}
DEFAULT_PROMPT = "v1"


def user_text(state: State) -> str:
    """What is sent to the model (and to the gate): the question, plus who was discussed."""
    previous = state.get("last_entities") or []
    user = state["question"]
    if previous:  # a follow-up like "e o patrimônio?" names no company: tell the model who was discussed
        names = ", ".join(e["name"] for e in previous)
        user += f"\n\n(Contexto da conversa: empresas anteriores: {names}; anos: {state.get('last_fiscal_years') or 'nenhum'}.)"
    return user


def classify_node(
    llm, prompt: str = DEFAULT_PROMPT, gate: Gate | None = None, threshold: float = 0.9
):
    system = PROMPTS[prompt]

    def classify(state: State) -> dict:
        user = user_text(state)
        if gate is None:
            result = llm.parse(system, user, Classification)
        else:
            result, refused = run_gated(
                lambda: llm.parse(system, user, Classification), gate, user, threshold
            )
            if refused:  # companies and years are never read on a refusal
                return {
                    "intent": "out_of_scope",
                    "refusal_reason": refused.refusal_reason,
                    "company_texts": [],
                    "fiscal_years": [],
                }
        return {
            "intent": result.intent,
            "refusal_reason": result.refusal_reason
            if result.intent == "out_of_scope"
            else None,
            "company_texts": result.company_texts,
            "fiscal_years": result.fiscal_years,
        }

    return classify
