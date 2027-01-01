"""The numeric tools as plain functions: `resolve_company`, `get_metric`, `list_periods`.

Each takes a connection and validated inputs and returns a JSON-ready dict. A failure never raises:
it returns a ToolError dict ({"error", "type"}). The LangChain wrappers are in tools/lc.py.
"""

from collections.abc import Callable
from datetime import date
from functools import wraps
from typing import Any

import psycopg

from dupla_entrada.entities.resolve import Ambiguous, NotFound, Resolved, resolve
from dupla_entrada.metrics.model import (
    Account,
    CompanyNotFound,
    MetricError,
    MetricNotApplicable,
    MetricValue,
    PeriodNotFound,
)
from dupla_entrada.metrics.service import calculate, calculate_eps, plan_type_of
from dupla_entrada.rag.embed import Embedder
from dupla_entrada.rag.filters import Filters
from dupla_entrada.rag.rerank import Reranker
from dupla_entrada.tools.schemas import (
    AuditOpinion,
    AuditReportResponse,
    CompanyOption,
    MetricName,
    MetricResponse,
    NumericResult,
    Passage,
    PeriodInfo,
    PeriodsResponse,
    Provenance,
    ResolveResponse,
    Scope,
    SearchPassage,
    SearchResponse,
    ToolError,
)


def _json(model: Any) -> dict:
    return model.model_dump(mode="json")  # Decimal -> string, date -> ISO string


def safe_tool(function: Callable[..., Any]) -> Callable[..., dict]:
    """Turn the metrics layer's typed errors into a ToolError dict. Unexpected bugs still raise."""

    @wraps(function)
    def wrapper(*args: Any, **kwargs: Any) -> dict:
        try:
            return _json(function(*args, **kwargs))
        except MetricNotApplicable as error:
            return _json(
                ToolError(
                    error=str(error),
                    type=type(error).__name__,
                    suggestion=error.suggestion,
                )
            )
        except MetricError as error:
            return _json(ToolError(error=str(error), type=type(error).__name__))

    return wrapper


def _option(candidate) -> CompanyOption:
    return CompanyOption(
        cvm_code=candidate.cvm_code,
        name=candidate.name,
        is_active=candidate.is_active,
        score=round(candidate.score, 3),
    )


@safe_tool
def resolve_company(conn: psycopg.Connection, text: str) -> ResolveResponse:
    """Find the company a user means. Ambiguous answers list the options: ask the user, never pick."""
    decision = resolve(conn, text)
    if isinstance(decision, Resolved):
        return ResolveResponse(decision="resolved", company=_option(decision.candidate))
    if isinstance(decision, Ambiguous):
        return ResolveResponse(
            decision="ambiguous", options=[_option(c) for c in decision.candidates]
        )
    assert isinstance(decision, NotFound)
    return ResolveResponse(decision="not_found")


def fiscal_year_end_of(
    conn: psycopg.Connection,
    cvm_code: int,
    fiscal_year: int,
    previous_column: bool = False,
) -> date:
    """RN-05: "year X" is the fiscal year that ENDS in X, whatever month that is.

    `previous_column`: also accept a year with no filing of its own, which the next filing carries."""
    plan_type_of(conn, cvm_code)  # CompanyNotFound if unknown
    row = conn.execute(
        "SELECT max(ref_date) FROM v_current_dfp_document WHERE cvm_code = %s AND extract(year FROM ref_date) = %s",
        (cvm_code, fiscal_year),
    ).fetchone()
    if previous_column and (row is None or row[0] is None):
        row = conn.execute(
            """SELECT max(a.fiscal_year_end) FROM v_current_dfp_document d
               JOIN dfp_account a ON (a.cvm_code, a.ref_date, a.version) = (d.cvm_code, d.ref_date, d.version)
               WHERE d.cvm_code = %s AND a.period_order = 'previous' AND extract(year FROM a.fiscal_year_end) = %s""",
            (cvm_code, fiscal_year),
        ).fetchone()
    if row is None or row[0] is None:
        raise PeriodNotFound(
            f"no fiscal year ending in {fiscal_year} for cvm_code {cvm_code}"
        )
    return row[0]


def _provenance(account: Account) -> Provenance:
    return Provenance(
        doc_id=account.doc_id, version=account.version, ref_date=account.ref_date, fiscal_year_end=account.fiscal_year_end,
        scope=Scope(account.scope), statement=account.statement, account_code=account.account_code,
        account_name=account.account_name, source_file=account.source_file,
    )  # fmt: skip


def _result(conn: psycopg.Connection, value: MetricValue) -> NumericResult:
    name = conn.execute(
        "SELECT legal_name FROM company WHERE cvm_code = %s", (value.cvm_code,)
    ).fetchone()[0]  # type: ignore[index]
    return NumericResult(
        metric=MetricName(value.metric), value=value.value, unit=value.unit, label=value.label, cvm_code=value.cvm_code,
        company_name=name, plan_type=value.plan_type, rule_version=value.rule_version, scope=Scope(value.scope),
        fiscal_year_end=value.fiscal_year_end, doc_id=value.doc_id, version=value.version,
        provenance=[_provenance(a) for a in value.sources], original_value=value.original_value,
    )  # fmt: skip


@safe_tool
def get_metric(
    conn: psycopg.Connection,
    cvm_code: int,
    metric: MetricName,
    fiscal_year: int,
    scope: Scope | None = None,
    base_metric: MetricName | None = None,
    previous_column: bool = False,
) -> MetricResponse:
    """A metric of a company for the fiscal year ending in `fiscal_year`, with provenance.

    `scope` None means consolidated, falling back to individual. `base_metric` only for yoy_growth.
    `previous_column`: see `fiscal_year_end_of`; for comparisons, not for a year the user asks about.
    """
    ref_date = fiscal_year_end_of(conn, cvm_code, fiscal_year, previous_column)
    scope_value = scope.value if scope else None
    if metric is MetricName.EPS:
        values = calculate_eps(conn, cvm_code, ref_date, scope_value)
    else:
        values = [
            calculate(
                conn,
                cvm_code,
                metric.value,
                ref_date,
                scope_value,
                base_metric=base_metric.value if base_metric else None,
            )
        ]
    return MetricResponse(results=[_result(conn, v) for v in values])


@safe_tool
def list_periods(conn: psycopg.Connection, cvm_code: int) -> PeriodsResponse:
    """The fiscal years with data for a company: the current version and the scopes available."""
    row = conn.execute(
        "SELECT legal_name FROM company WHERE cvm_code = %s", (cvm_code,)
    ).fetchone()
    if row is None:
        raise CompanyNotFound(f"cvm_code {cvm_code} is not in the database")
    rows = conn.execute(
        """SELECT d.ref_date, d.version, d.is_restated, d.doc_id,
                  array_agg(DISTINCT a.scope ORDER BY a.scope) AS scopes
           FROM v_current_dfp_document d
           JOIN dfp_account a ON (a.cvm_code, a.ref_date, a.version) = (d.cvm_code, d.ref_date, d.version)
           WHERE d.cvm_code = %s GROUP BY d.ref_date, d.version, d.is_restated, d.doc_id ORDER BY d.ref_date DESC""",
        (cvm_code,),
    ).fetchall()
    periods = [
        PeriodInfo(
            fiscal_year_end=r[0],
            version=r[1],
            is_restated=r[2],
            doc_id=r[3],
            scopes=[Scope(s) for s in r[4]],
        )
        for r in rows
    ]
    return PeriodsResponse(cvm_code=cvm_code, company_name=row[0], periods=periods)


Explainer = Callable[
    [int, date], list[Passage]
]  # (cvm_code, ref_date) -> cited passages


@safe_tool
def get_audit_report(
    conn: psycopg.Connection,
    cvm_code: int,
    fiscal_year: int,
    explainer: Explainer | None = None,
) -> AuditReportResponse:
    """The class of the auditor's opinion for a fiscal year, straight from `TP_RELAT_AUD`.

    The class is SQL, not RAG. Only when the opinion is modified and an `explainer` is given, the
    passages that state the reason come with it (cited by chunk id and section).
    """
    company = conn.execute(
        "SELECT legal_name FROM company WHERE cvm_code = %s", (cvm_code,)
    ).fetchone()
    if company is None:
        raise CompanyNotFound(f"cvm_code {cvm_code} is not in the database")
    row = conn.execute(
        """SELECT ref_date, version, audit_opinion_type FROM v_current_audit_opinion
           WHERE cvm_code = %s AND EXTRACT(year FROM ref_date) = %s
           ORDER BY ref_date DESC LIMIT 1""",
        (cvm_code, fiscal_year),
    ).fetchone()
    if row is None:
        raise PeriodNotFound(
            f"no auditor's report for {company[0]} in the fiscal year ending in {fiscal_year}"
        )
    ref_date, version, opinion = row
    modified = opinion != AuditOpinion.UNQUALIFIED
    passages = explainer(cvm_code, ref_date) if modified and explainer else []
    return AuditReportResponse(
        cvm_code=cvm_code,
        company_name=company[0],
        ref_date=ref_date,
        version=version,
        opinion=AuditOpinion(opinion),
        is_modified=modified,
        passages=passages,
    )


@safe_tool
def search_documents(
    conn: psycopg.Connection,
    embedder: Embedder,
    reranker: Reranker,
    query: str,
    cvm_code: int | None = None,
    category: str | None = None,
    top: int = 5,
) -> SearchResponse:
    """Hybrid search (vector + Portuguese full-text, RRF) reranked, filtered by company/category.

    Returns numbered passages with the PDF link. `sufficient` is False when the best score is under
    the calibrated threshold (decision 36): the caller must answer "inconclusivo".
    """
    from dupla_entrada.rag.generate import build_evidence, is_sufficient
    from dupla_entrada.rag.search import search

    filters = Filters(cvm_code=cvm_code, category=category)
    ranked = search(conn, embedder, reranker, query, filters, top)
    evidence = build_evidence(ranked, top)
    passages = [
        SearchPassage(
            n=e.n,
            chunk_id=e.chunk_id,
            label=e.label,
            link=e.link,
            text=e.text,
            score=round(r.score, 4),
        )
        for e, r in zip(evidence, ranked, strict=False)
    ]
    return SearchResponse(passages=passages, sufficient=is_sufficient(ranked))
