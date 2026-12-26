"""The `coverage` node: which companies can be asked about.

The list is read from the database (the universe table) and formatted by code, so the model never
writes a company name from memory. No LLM call happens here, so there is nothing to verify.
"""

from collections.abc import Callable

import psycopg

from dupla_entrada.graph.answer import SOURCE, line_of
from dupla_entrada.graph.state import State

CompanyReader = Callable[[], list[str]]

COMPANIES_LIST_QUERY = """
SELECT c.legal_name
FROM company c
JOIN universe_company u USING (cvm_code)
ORDER BY c.legal_name
"""


def db_company_reader(database_url: str) -> CompanyReader:
    """The real reader: one short connection per call."""

    def read() -> list[str]:
        with psycopg.connect(database_url) as conn:
            return [name for (name,) in conn.execute(COMPANIES_LIST_QUERY)]

    return read


def format_company_list(names: list[str]) -> str:
    """The answer shown to the user. Pure: tested without a database."""
    if not names:
        return "Ainda não há empresas carregadas na base."
    lines = "\n".join(f"- {name}" for name in names)
    return f"Empresas sobre as quais posso responder ({len(names)}):\n\n{lines}"


def coverage_node(
    reader: CompanyReader, source_line: "str | Callable[[], str]" = SOURCE
) -> Callable[[State], dict]:
    def coverage(state: State) -> dict:
        answer = format_company_list(reader())
        return {"status": "answered", "answer": f"{answer}\n\n{line_of(source_line)}"}

    return coverage
