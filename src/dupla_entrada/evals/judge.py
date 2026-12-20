"""LLM judge for faithfulness, and the agreement statistics that say whether to trust it (F3-13).

Pure parts only (no network): the rubric, the verdict schema, accuracy and Cohen's kappa.
"""

from collections import Counter

from pydantic import BaseModel

RUBRIC = """Você audita a fidelidade de uma RESPOSTA a um CONTEXTO (fatos de uma base de dados e trechos de documentos).
Uma resposta é FIEL (faithful=true) somente se TODA afirmação dela é sustentada pelo CONTEXTO fornecido:
números, anos, nomes, status (anunciado, concluído, previsto), direção (subiu, caiu) e causas.
É INFIEL (faithful=false) se tiver qualquer afirmação que o contexto não sustenta ou contradiz, incluindo:
número ou ano trocado, causa que o contexto não afirma, fato extra, comparação ou previsão que não está no contexto,
fonte atribuída a quem não aparece no contexto, ou negar algo que o contexto informa.
Dizer que o contexto não explica algo, quando de fato não explica, é FIEL.
Não use conhecimento próprio sobre as empresas: só o contexto conta.
unsupported: liste em frases curtas cada afirmação sem suporte (vazio se fiel)."""


class FaithfulnessVerdict(BaseModel):
    faithful: bool
    unsupported: list[str]


def user_prompt(question: str, contexts: list[str], answer: str) -> str:
    context = "\n".join(f"- {c}" for c in contexts)
    return f"PERGUNTA: {question}\n\nCONTEXTO:\n{context}\n\nRESPOSTA:\n{answer}"


def accuracy(a: list[bool], b: list[bool]) -> float:
    if len(a) != len(b) or not a:
        raise ValueError("need two non-empty lists of the same length")
    return sum(x == y for x, y in zip(a, b, strict=True)) / len(a)


def cohen_kappa(a: list[bool], b: list[bool]) -> float:
    """Agreement beyond chance between two raters. 1 = perfect, 0 = chance level, < 0 = worse than chance.

    Undefined (returned as 1.0 when they agree on everything, 0.0 otherwise) when chance agreement is 1,
    that is, when both raters used a single label for every item."""
    observed = accuracy(a, b)
    n = len(a)
    ca, cb = Counter(a), Counter(b)
    expected = sum((ca[label] / n) * (cb[label] / n) for label in (True, False))
    if expected == 1.0:
        return 1.0 if observed == 1.0 else 0.0
    return (observed - expected) / (1 - expected)
