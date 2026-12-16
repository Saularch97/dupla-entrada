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
from dupla_entrada.tools.schemas import (
    CompanyOption,
    MetricName,
    MetricResponse,
    NumericResult,
    PeriodInfo,
    PeriodsResponse,
    Provenance,
    ResolveResponse,
    Scope,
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
    conn: psycopg.Connection, cvm_code: int, fiscal_year: int
) -> date:
    """RN-05: "year X" is the fiscal year that ENDS in X, whatever month that is."""
    plan_type_of(conn, cvm_code)  # CompanyNotFound if unknown
    row = conn.execute(
        "SELECT max(ref_date) FROM v_current_dfp_document WHERE cvm_code = %s AND extract(year FROM ref_date) = %s",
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
        provenance=[_provenance(a) for a in value.sources],
    )  # fmt: skip


@safe_tool
def get_metric(
    conn: psycopg.Connection,
    cvm_code: int,
    metric: MetricName,
    fiscal_year: int,
    scope: Scope | None = None,
    base_metric: MetricName | None = None,
) -> MetricResponse:
    """A metric of a company for the fiscal year ending in `fiscal_year`, with provenance.

    `scope` None means consolidated, falling back to individual. `base_metric` only for yoy_growth.
    """
    ref_date = fiscal_year_end_of(conn, cvm_code, fiscal_year)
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
