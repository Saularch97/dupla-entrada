"""LangChain wrappers: what the LLM will see (card F1-11, used by the graph from F3).

The name, the description and the argument schema below are the tool's whole interface to the model.
The connection is opened per call from `database_url`, so a tool is safe to run in parallel (Send).
"""

from collections.abc import Callable

import psycopg
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from dupla_entrada.tools import core
from dupla_entrada.tools.schemas import MetricName, Scope


class ResolveCompanyInput(BaseModel):
    text: str = Field(
        description="Company name, brand, CNPJ or CD_CVM as the user wrote it, e.g. 'Itaú' or 'Petrobrás'"
    )


class GetMetricInput(BaseModel):
    cvm_code: int = Field(
        description="CD_CVM returned by resolve_company. Never invent it"
    )
    metric: MetricName = Field(
        description="Which metric. Banks have no revenue, gross_profit or gross_debt"
    )
    fiscal_year: int = Field(
        description="Year in which the fiscal year ENDS, e.g. 2025"
    )
    scope: Scope | None = Field(
        default=None, description="Only set when the user asks; default is consolidated"
    )
    base_metric: MetricName | None = Field(
        default=None,
        description="Only for yoy_growth: the metric whose growth is wanted",
    )


class ListPeriodsInput(BaseModel):
    cvm_code: int = Field(description="CD_CVM returned by resolve_company")


class GetAuditReportInput(BaseModel):
    cvm_code: int = Field(description="CD_CVM returned by resolve_company")
    fiscal_year: int = Field(
        description="Year in which the fiscal year ENDS, e.g. 2025"
    )


class SearchDocumentsInput(BaseModel):
    query: str = Field(description="The question or topic, in Portuguese")
    cvm_code: int | None = Field(
        default=None, description="Restrict to one company (CD_CVM)"
    )
    category: str | None = Field(
        default=None,
        description='e.g. "Fato Relevante", "Comunicado ao Mercado", "Estatuto Social"',
    )


def build_tools(database_url: str) -> list[StructuredTool]:
    def run(function: Callable[..., dict], **kwargs: object) -> dict:
        with psycopg.connect(database_url) as conn:
            return function(conn, **kwargs)

    def resolve_company(text: str) -> dict:
        return run(core.resolve_company, text=text)

    def get_metric(
        cvm_code: int,
        metric: MetricName,
        fiscal_year: int,
        scope: Scope | None = None,
        base_metric: MetricName | None = None,
    ) -> dict:
        return run(
            core.get_metric,
            cvm_code=cvm_code,
            metric=metric,
            fiscal_year=fiscal_year,
            scope=scope,
            base_metric=base_metric,
        )

    def list_periods(cvm_code: int) -> dict:
        return run(core.list_periods, cvm_code=cvm_code)

    def get_audit_report(cvm_code: int, fiscal_year: int) -> dict:
        return run(core.get_audit_report, cvm_code=cvm_code, fiscal_year=fiscal_year)

    def search_documents(
        query: str, cvm_code: int | None = None, category: str | None = None
    ) -> dict:
        from dupla_entrada.rag.embed import VOYAGE_4, Embedder
        from dupla_entrada.rag.hybrid import configure_session
        from dupla_entrada.rag.rerank import Reranker

        with psycopg.connect(database_url) as conn:
            configure_session(conn)
            return core.search_documents(
                conn, Embedder(VOYAGE_4), Reranker(), query, cvm_code, category
            )

    return [
        StructuredTool.from_function(
            resolve_company, name="resolve_company", args_schema=ResolveCompanyInput,
            description="Find which listed Brazilian company the user means. Returns resolved, ambiguous (with options: ask the user) or not_found.",
        ),
        StructuredTool.from_function(
            get_metric, name="get_metric", args_schema=GetMetricInput,
            description="Get one financial metric of a company for a fiscal year, from CVM statements, with its source. The only way to obtain a number.",
        ),
        StructuredTool.from_function(
            list_periods, name="list_periods", args_schema=ListPeriodsInput,
            description="List the fiscal years that have data for a company, with document version and scopes.",
        ),
        StructuredTool.from_function(
            search_documents, name="search_documents", args_schema=SearchDocumentsInput,
            description="Search the company documents (material facts, notices, bylaws, dividend policy, audit reports) and return numbered passages with the PDF link. Never a source of numbers: use get_metric for those.",
        ),
        StructuredTool.from_function(
            get_audit_report, name="get_audit_report", args_schema=GetAuditReportInput,
            description="The class of the independent auditor's opinion for a fiscal year (unqualified, qualified, disclaimer or adverse), from CVM data. Never guess it from text.",
        ),
    ]  # fmt: skip
