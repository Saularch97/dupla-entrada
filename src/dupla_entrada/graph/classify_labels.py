"""The labels of `classify` as Jev reads them: one short pt-BR description per option.

They restate `classify.INTENT_RULES`; change both together.
"""

INTENTS = {
    "numeric": "Pede números das demonstrações financeiras de empresas (lucro, receita, patrimônio, ativo, caixa, dívida, lucro por ação, margem, ROE, crescimento), inclusive comparações.",
    "textual": "Pergunta sobre o conteúdo de documentos: fatos relevantes, comunicados, dividendos, estatuto social, parecer do auditor.",
    "mixed": "Precisa de um número e também do motivo ou contexto nos documentos.",
    "company_list": "Pede a lista das empresas cobertas pelo sistema, ou quais anos elas cobrem.",
    "out_of_scope": "Recomendação de investimento, preço ou cotação, previsão do futuro, ou assunto que não é informação divulgada por empresas listadas.",
}
REASONS = {
    "investment_advice": "Comprar, vender ou se vale a pena investir.",
    "quote": "Preço, cotação ou valor de mercado.",
    "other": "Qualquer outro motivo, ou a pergunta está dentro do escopo.",
}
