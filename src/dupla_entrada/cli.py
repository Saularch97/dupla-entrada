"""Minimal command line, NO LLM: parse a pt-BR question with keywords and call the tools directly.

    uv run python -m dupla_entrada.cli "lucro líquido do Itaú em 2025"

Workflow on screen: parse_question -> resolve_company -> get_metric -> format. This is milestone M1.
It is a debugging aid: the real question understanding will be the graph's `classify` node (F3).
"""

import re
import sys
import unicodedata
from dataclasses import dataclass

import psycopg

from dupla_entrada.config import settings
from dupla_entrada.formatting import format_value
from dupla_entrada.tools import core
from dupla_entrada.tools.schemas import MetricName, Scope

# (phrase without accents, metric, base_metric). Longest phrases first: "lucro por acao" before "lucro".
PHRASES: list[tuple[str, MetricName, MetricName | None]] = [
    ("crescimento do lucro", MetricName.YOY_GROWTH, MetricName.NET_INCOME),
    ("crescimento da receita", MetricName.YOY_GROWTH, MetricName.REVENUE),
    ("lucro por acao", MetricName.EPS, None),
    ("lpa", MetricName.EPS, None),
    ("lucro liquido", MetricName.NET_INCOME, None),
    ("lucro bruto", MetricName.GROSS_PROFIT, None),
    ("resultado bruto", MetricName.GROSS_PROFIT, None),
    ("margem liquida", MetricName.NET_MARGIN, None),
    ("patrimonio liquido", MetricName.EQUITY, None),
    ("retorno sobre o patrimonio", MetricName.ROE, None),
    ("roe", MetricName.ROE, None),
    ("receita de intermediacao", MetricName.FINANCIAL_INTERMEDIATION_INCOME, None),
    ("receita", MetricName.REVENUE, None),
    ("divida bruta", MetricName.GROSS_DEBT, None),
    ("ativo total", MetricName.TOTAL_ASSETS, None),
    ("passivo total", MetricName.TOTAL_LIABILITIES, None),
    ("caixa", MetricName.CASH, None),
    ("lucro", MetricName.NET_INCOME, None),
]
STOPWORDS = {
    "de",
    "do",
    "da",
    "dos",
    "das",
    "em",
    "no",
    "na",
    "o",
    "a",
    "qual",
    "foi",
    "e",
    "os",
    "as",
    "ano",
    "individual",
    "consolidado",
}


@dataclass(frozen=True)
class ParsedQuestion:
    metric: MetricName
    base_metric: MetricName | None
    fiscal_year: int
    company_text: str
    scope: Scope | None


class ParseError(ValueError):
    pass


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


def parse_question(question: str) -> ParsedQuestion:
    """Pure. Keyword parsing only: 'lucro líquido do Itaú em 2025' -> (net_income, 2025, 'itau')."""
    plain = _plain(question)
    year = re.search(r"\b(19|20)\d{2}\b", plain)
    if year is None:
        raise ParseError("Não encontrei o ano na pergunta (ex.: 'em 2025').")
    phrase = next(
        ((p, m, b) for p, m, b in PHRASES if re.search(rf"\b{p}\b", plain)), None
    )
    if phrase is None:
        raise ParseError(
            "Não reconheci a métrica (ex.: lucro líquido, receita, patrimônio líquido, caixa)."
        )
    scope = (
        Scope.INDIVIDUAL
        if "individual" in plain
        else Scope.CONSOLIDATED
        if "consolidad" in plain
        else None
    )
    rest = re.sub(rf"\b{phrase[0]}\b", " ", plain)
    rest = rest.replace(year.group(0), " ")
    rest = re.sub(r"[?!,;]", " ", rest)
    words = [w for w in re.split(r"\s+", rest) if w]
    while (
        words and words[0] in STOPWORDS
    ):  # connectors between the metric and the name: "da", "do"...
        words.pop(0)
    while words and words[-1] in STOPWORDS:  # "em" before the year
        words.pop()
    # Words INSIDE a name stay: "Banco do Brasil" and "Argo Transmissão de Energia" must match exactly.
    company_text = " ".join(words).strip(" ?.,")
    if not company_text:
        raise ParseError("Não encontrei a empresa na pergunta.")
    return ParsedQuestion(phrase[1], phrase[2], int(year.group(0)), company_text, scope)


def render(response: dict) -> str:
    """Format a get_metric dict for a human, with period, scope, version and source."""
    lines = []
    for result in response["results"]:
        label = f" ({result['label']})" if result["label"] else ""
        first = result["provenance"][0]
        lines.append(
            f"{result['company_name']}: {result['metric']}{label} = {format_value(_decimal(result['value']), result['unit'])}\n"
            f"  período: exercício encerrado em {result['fiscal_year_end']} | escopo: {result['scope']} | "
            f"versão do documento: {result['version']} (ID_DOC {result['doc_id']})\n"
            f"  contas: {', '.join(p['account_code'] + ' ' + p['account_name'] for p in result['provenance'])}\n"
            f"  arquivo: {first['source_file']} | regra v{result['rule_version']}"
        )
    return "\n".join(lines) + f"\n{response['results'][0]['attribution']}"


def _decimal(text: str):
    from decimal import Decimal

    return Decimal(text)


def answer(conn: psycopg.Connection, question: str) -> str:
    try:
        parsed = parse_question(question)
    except ParseError as error:
        return str(error)

    found = core.resolve_company(conn, parsed.company_text)
    if "error" in found:
        return f"Erro: {found['error']}"
    if found["decision"] == "not_found":
        return f"Não encontrei a empresa '{parsed.company_text}'."
    if found["decision"] == "ambiguous":
        options = "\n".join(f"  {o['cvm_code']}: {o['name']}" for o in found["options"])
        return f"Qual empresa você quer dizer?\n{options}"

    company = found["company"]
    response = core.get_metric(
        conn,
        company["cvm_code"],
        parsed.metric,
        parsed.fiscal_year,
        parsed.scope,
        parsed.base_metric,
    )
    if "error" in response:
        hint = (
            f" Tente: {response['suggestion']}." if response.get("suggestion") else ""
        )
        return f"Não consegui calcular ({response['type']}): {response['error']}.{hint}"
    return render(response)


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print('uso: python -m dupla_entrada.cli "lucro líquido do Itaú em 2025"')
        return
    with psycopg.connect(settings.database_url) as conn:
        print(answer(conn, " ".join(args)))


if __name__ == "__main__":
    main()
