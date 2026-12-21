"""calculate(): from (company, metric, fiscal year end, scope) to a MetricValue with provenance.

The arithmetic (`ratio`, `growth`) is pure. Only `load_accounts` and `resolve_scope` read the database,
and they only read the CURRENT version of each document (view v_current_dfp_document, RN-04).
D-06 (decision 53): the value of a fiscal year is the newest one published. The DFP of the next year carries
the year in its PENÚLTIMO column, possibly restated, so it wins over the ÚLTIMO column of the DFP of the year itself.
"""

from datetime import date
from decimal import Decimal

import psycopg

from dupla_entrada.metrics.definitions import (
    BASIC_METRICS,
    DEFINITIONS,
    DERIVED_PLAN_TYPES,
    DERIVED_RULES,
    SUGGESTIONS,
    MetricDef,
)
from dupla_entrada.metrics.model import (
    Account,
    CompanyNotFound,
    MetricError,
    MetricNotApplicable,
    MetricValue,
    PeriodNotFound,
    UndefinedMetric,
    UnknownMetric,
)

LATEST, PREVIOUS = "latest", "previous"

# ---------------------------------------------------------------------------
# Pure arithmetic
# ---------------------------------------------------------------------------


def ratio(numerator: Decimal, denominator: Decimal, what: str) -> Decimal:
    if denominator == 0:
        raise UndefinedMetric(f"{what}: the denominator is zero")
    return numerator / denominator


def growth(current: Decimal, previous: Decimal) -> Decimal:
    """(current - previous) / |previous|. |previous| keeps the sign meaningful when the base is negative."""
    if previous == 0:
        raise UndefinedMetric("yoy_growth: the previous value is zero")
    return (current - previous) / abs(previous)


# ---------------------------------------------------------------------------
# Database reads
# ---------------------------------------------------------------------------


def plan_type_of(conn: psycopg.Connection, cvm_code: int) -> str:
    """RN-08: 'bank' only when the registry says so; everything else is non_financial."""
    row = conn.execute(
        "SELECT plan_type FROM company WHERE cvm_code = %s", (cvm_code,)
    ).fetchone()
    if row is None:
        raise CompanyNotFound(f"cvm_code {cvm_code} is not in the database")
    return row[0] or "non_financial"


def resolve_scope(
    conn: psycopg.Connection, cvm_code: int, ref_date: date, scope: str | None
) -> str:
    """RN-06: consolidated by default, individual only when asked or when there is no consolidated."""
    rows = conn.execute(
        """SELECT DISTINCT a.scope FROM v_current_dfp_document d
           JOIN dfp_account a ON (a.cvm_code, a.ref_date, a.version) = (d.cvm_code, d.ref_date, d.version)
           WHERE d.cvm_code = %s AND a.fiscal_year_end = %s
             AND ((d.ref_date = %s AND a.period_order = %s) OR (d.ref_date > %s AND a.period_order = %s))""",
        (cvm_code, ref_date, ref_date, LATEST, ref_date, PREVIOUS),
    ).fetchall()
    available = {row[0] for row in rows}
    if scope is not None:
        if scope not in available:
            raise PeriodNotFound(f"no {scope} statements for {cvm_code} at {ref_date}")
        return scope
    for candidate in ("consolidated", "individual"):
        if candidate in available:
            return candidate
    raise PeriodNotFound(f"no statements for {cvm_code} at {ref_date}")


def load_accounts(
    conn: psycopg.Connection,
    cvm_code: int,
    ref_date: date,
    scope: str,
    statement: str,
    period: str = LATEST,
) -> list[Account]:
    rows = conn.execute(
        """SELECT d.doc_id, a.version, a.ref_date, a.fiscal_year_end, a.scope, a.statement,
                  a.account_code, a.account_name, a.value_brl, a.source_file
           FROM v_current_dfp_document d
           JOIN dfp_account a ON (a.cvm_code, a.ref_date, a.version) = (d.cvm_code, d.ref_date, d.version)
           WHERE d.cvm_code = %s AND d.ref_date = %s AND a.scope = %s AND a.statement = %s
             AND a.period_order = %s AND a.column_name = ''
           ORDER BY a.account_code""",
        (cvm_code, ref_date, scope, statement, period),
    ).fetchall()
    return [Account(*row) for row in rows]


def load_newest_accounts(
    conn: psycopg.Connection,
    cvm_code: int,
    fiscal_year_end: date,
    scope: str,
    statement: str,
) -> list[Account]:
    """D-06: the lines of `fiscal_year_end` from the newest current document that contains that year.

    Candidates: the DFP of the year itself (ÚLTIMO) and any later DFP (PENÚLTIMO of the fiscal year).
    The one with the highest ref_date wins; its lines are never mixed with another document's.
    """
    rows = conn.execute(
        """SELECT d.doc_id, a.version, a.ref_date, a.fiscal_year_end, a.scope, a.statement,
                  a.account_code, a.account_name, a.value_brl, a.source_file
           FROM v_current_dfp_document d
           JOIN dfp_account a ON (a.cvm_code, a.ref_date, a.version) = (d.cvm_code, d.ref_date, d.version)
           WHERE d.cvm_code = %s AND a.scope = %s AND a.statement = %s AND a.column_name = ''
             AND a.fiscal_year_end = %s
             AND ((d.ref_date = %s AND a.period_order = %s) OR (d.ref_date > %s AND a.period_order = %s))
           ORDER BY d.ref_date DESC, a.account_code""",
        (
            cvm_code,
            scope,
            statement,
            fiscal_year_end,
            fiscal_year_end,
            LATEST,
            fiscal_year_end,
            PREVIOUS,
        ),
    ).fetchall()
    if not rows:
        return []
    newest = rows[0][2]  # ref_date of the newest document
    return [Account(*row) for row in rows if row[2] == newest]


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def previous_fiscal_year_end(
    conn: psycopg.Connection, cvm_code: int, scope: str, fiscal_year_end: date
) -> date:
    """The fiscal year just before `fiscal_year_end` that the current documents hold (any column)."""
    row = conn.execute(
        """SELECT max(a.fiscal_year_end)
           FROM v_current_dfp_document d
           JOIN dfp_account a ON (a.cvm_code, a.ref_date, a.version) = (d.cvm_code, d.ref_date, d.version)
           WHERE d.cvm_code = %s AND a.scope = %s AND a.fiscal_year_end < %s""",
        (cvm_code, scope, fiscal_year_end),
    ).fetchone()
    if row is None or row[0] is None:
        raise PeriodNotFound(f"no fiscal year before {fiscal_year_end} for {cvm_code}")
    return row[0]


def _values_by_label(selected: tuple[Account, ...], combine: str) -> dict[str, Decimal]:
    if combine == "sum":
        return {"": sum((a.value for a in selected), Decimal(0))}
    return {a.account_name: a.value for a in selected}


def _original_values(
    conn: psycopg.Connection,
    cvm_code: int,
    ref_date: date,
    scope: str,
    definition: MetricDef,
) -> dict[str, Decimal]:
    """The same metric as first read from the year's own document (ÚLTIMO column), or {} if it cannot be read."""
    accounts = load_accounts(
        conn, cvm_code, ref_date, scope, definition.statement, LATEST
    )
    try:
        return _values_by_label(
            tuple(definition.selector(accounts)), definition.combine
        )
    except MetricError:
        return {}


def _definition(metric: str, plan_type: str) -> MetricDef:
    if (metric, plan_type) in DEFINITIONS:
        return DEFINITIONS[metric, plan_type]
    if metric in BASIC_METRICS:
        raise MetricNotApplicable(
            metric, plan_type, SUGGESTIONS.get((metric, plan_type))
        )
    raise UnknownMetric(metric)


def _basic(
    conn: psycopg.Connection,
    cvm_code: int,
    metric: str,
    ref_date: date,
    scope: str | None,
    period: str,
) -> list[MetricValue]:
    plan = plan_type_of(conn, cvm_code)
    definition = _definition(metric, plan)
    used_scope = resolve_scope(conn, cvm_code, ref_date, scope)
    if period == LATEST:
        accounts = load_newest_accounts(
            conn, cvm_code, ref_date, used_scope, definition.statement
        )
    else:
        accounts = load_accounts(
            conn, cvm_code, ref_date, used_scope, definition.statement, period
        )
    selected = definition.selector(
        accounts
    )  # raises AccountNotFound / AmbiguousAccount
    common = {
        "metric": metric, "unit": definition.unit, "cvm_code": cvm_code, "plan_type": plan,
        "rule_version": definition.rule_version, "scope": used_scope,
        "fiscal_year_end": selected[0].fiscal_year_end,
    }  # fmt: skip
    # D-06 flag: the value came from a later DFP; keep what the year's own DFP said when it differs.
    originals = (
        _original_values(conn, cvm_code, ref_date, used_scope, definition)
        if period == LATEST and selected[0].ref_date != ref_date
        else {}
    )

    def original_of(label: str, value: Decimal) -> Decimal | None:
        before = originals.get(label)
        return before if before is not None and before != value else None

    if definition.combine == "sum":
        total = sum((a.value for a in selected), Decimal(0))
        return [
            MetricValue(
                value=total,
                sources=selected,
                original_value=original_of("", total),
                **common,
            )
        ]
    return [
        MetricValue(
            value=a.value,
            sources=(a,),
            label=a.account_name,
            original_value=original_of(a.account_name, a.value),
            **common,
        )
        for a in selected
    ]


def calculate(
    conn: psycopg.Connection,
    cvm_code: int,
    metric: str,
    fiscal_year_end: date,
    scope: str | None = None,
    *,
    period: str = LATEST,
    base_metric: str | None = None,
) -> MetricValue:
    """One number with provenance. `scope=None` applies RN-06. EPS has one value per class: use calculate_eps.

    `base_metric` is only for yoy_growth: the basic metric whose growth you want.
    """
    plan = plan_type_of(conn, cvm_code)
    if metric in DERIVED_PLAN_TYPES:
        if plan not in DERIVED_PLAN_TYPES[metric]:
            raise MetricNotApplicable(metric, plan, SUGGESTIONS.get((metric, plan)))
        return _derived(
            conn, cvm_code, metric, fiscal_year_end, scope, base_metric, plan
        )
    if _definition(metric, plan).combine == "per_class":
        raise UnknownMetric(
            f"{metric} has one value per share class: use calculate_eps"
        )
    return _basic(conn, cvm_code, metric, fiscal_year_end, scope, period)[0]


def calculate_eps(
    conn: psycopg.Connection,
    cvm_code: int,
    fiscal_year_end: date,
    scope: str | None = None,
) -> list[MetricValue]:
    """Basic EPS, one MetricValue per share class (ON, PN...). Never a single merged number (F12)."""
    return _basic(conn, cvm_code, "eps", fiscal_year_end, scope, LATEST)


def _derived(
    conn: psycopg.Connection, cvm_code: int, metric: str, ref_date: date, scope: str | None,
    base_metric: str | None, plan: str,
) -> MetricValue:  # fmt: skip
    if metric == "yoy_growth":
        if (
            base_metric is None
            or base_metric not in BASIC_METRICS
            or base_metric == "eps"
        ):
            raise UnknownMetric("yoy_growth needs base_metric, a basic monetary metric")
        now = _basic(conn, cvm_code, base_metric, ref_date, scope, LATEST)[0]
        before_end = previous_fiscal_year_end(
            conn, cvm_code, now.scope, now.fiscal_year_end
        )
        before = _basic(conn, cvm_code, base_metric, before_end, now.scope, LATEST)[0]
        value, sources, unit = (
            growth(now.value, before.value),
            now.sources + before.sources,
            "ratio",
        )
    else:
        first = "net_income"
        second = "revenue" if metric == "net_margin" else "equity"
        top = _basic(conn, cvm_code, first, ref_date, scope, LATEST)[0]
        bottom = _basic(conn, cvm_code, second, ref_date, top.scope, LATEST)[0]
        if metric == "roe" and bottom.value <= 0:
            raise UndefinedMetric("roe: equity is not positive")
        value, sources, unit = (
            ratio(top.value, bottom.value, metric),
            top.sources + bottom.sources,
            "ratio",
        )
        now = top
    return MetricValue(
        metric=metric, value=value, unit=unit, cvm_code=cvm_code, plan_type=plan, rule_version=1,
        scope=now.scope, fiscal_year_end=now.fiscal_year_end, sources=sources,
    )  # fmt: skip


# ---------------------------------------------------------------------------
# metric_definition table
# ---------------------------------------------------------------------------


def sync_definitions(conn: psycopg.Connection) -> int:
    """Copy the code registry into metric_definition. Idempotent. Returns the number of rules written."""
    rows = [
        (d.name, d.plan_type, d.rule_version, d.statement, d.rule, d.notes)
        for d in DEFINITIONS.values()
    ]
    rows += [
        (name, plan, 1, "DERIVED", DERIVED_RULES[name], "")
        for name, plans in DERIVED_PLAN_TYPES.items()
        for plan in plans
    ]
    with conn.transaction(), conn.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO metric_definition (metric, plan_type, rule_version, statement, selection_rule, notes)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (metric, plan_type, rule_version) DO UPDATE
               SET statement = EXCLUDED.statement, selection_rule = EXCLUDED.selection_rule, notes = EXCLUDED.notes""",
            rows,
        )
    return len(rows)


def main() -> None:
    from dupla_entrada.config import settings
    from dupla_entrada.db.conn import get_conn

    with get_conn(settings.database_url) as conn:
        print(f"metric rules synced: {sync_definitions(conn)}")


if __name__ == "__main__":
    main()
