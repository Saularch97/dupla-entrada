"""The `coverage` node: which companies can be asked about, and for which years.

The list and the years are read from the database and formatted by code, so the model never
writes a company name or a year from memory. No LLM call happens here, so there is nothing to verify.
"""

from collections.abc import Callable
from dataclasses import dataclass

import psycopg

from dupla_entrada.graph.answer import SOURCE, line_of
from dupla_entrada.graph.state import State

Years = tuple[int, int] | None  # first and last; None when nothing is loaded


@dataclass(frozen=True)
class Coverage:
    names: list[str]
    statement_years: Years = None  # fiscal years with figures
    document_years: Years = (
        None  # years in which the searchable documents were delivered
    )


CoverageReader = Callable[[], Coverage]

COMPANIES_LIST_QUERY = """
SELECT c.legal_name
FROM company c
JOIN universe_company u USING (cvm_code)
ORDER BY c.legal_name
"""


STATEMENT_YEARS_QUERY = """
SELECT extract(year FROM min(d.ref_date))::int, extract(year FROM max(d.ref_date))::int
FROM v_current_dfp_document d
JOIN universe_company u USING (cvm_code)
"""

DOCUMENT_YEARS_QUERY = """
SELECT extract(year FROM min(delivered_at))::int, extract(year FROM max(delivered_at))::int
FROM v_corpus_candidate
"""


def db_coverage_reader(database_url: str) -> CoverageReader:
    """The real reader: one short connection per call."""

    def read() -> Coverage:
        with psycopg.connect(database_url) as conn:

            def years(query: str) -> Years:
                first, last = conn.execute(query).fetchone()
                return None if first is None else (first, last)

            return Coverage(
                [name for (name,) in conn.execute(COMPANIES_LIST_QUERY)],
                years(STATEMENT_YEARS_QUERY),
                years(DOCUMENT_YEARS_QUERY),
            )

    return read


def format_years(years: tuple[int, int]) -> str:
    first, last = years
    return str(first) if first == last else f"{first} a {last}"


def format_coverage(covered: Coverage) -> str:
    """The answer shown to the user. Pure: tested without a database."""
    if not covered.names:
        return "Ainda não há empresas carregadas na base."
    periods = []
    if covered.statement_years:
        periods.append(
            f"- Números das demonstrações financeiras: exercícios de {format_years(covered.statement_years)}."
        )
    if covered.document_years:
        periods.append(
            f"- Documentos (fatos relevantes, comunicados e outros): entregues de {format_years(covered.document_years)}."
        )
    head = "Período coberto:\n\n" + "\n".join(periods) + "\n\n" if periods else ""
    lines = "\n".join(f"- {name}" for name in covered.names)
    return f"{head}Empresas sobre as quais posso responder ({len(covered.names)}):\n\n{lines}"


def coverage_node(
    reader: CoverageReader, source_line: "str | Callable[[], str]" = SOURCE
) -> Callable[[State], dict]:
    def coverage(state: State) -> dict:
        answer = format_coverage(reader())
        return {"status": "answered", "answer": f"{answer}\n\n{line_of(source_line)}"}

    return coverage
