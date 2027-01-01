"""The numeric branch: plan, validate, fan out, fetch, sanity check (card F3-04, RN-10, RN-11).

    plan_metrics   LLM proposes {company, metrics, years}; CODE expands it into items and validates
                   every item (known metric, applicable to the company's plan type, known company,
                   sane year) BEFORE any tool runs. A refused item keeps its reason and the RN-10
                   suggestion, it is not silently dropped. "Why did it change?" also gets the
                   year before (`graph/change.py`).
    get_metric     one task per item (a `Send`), each with its own connection. A failure comes back
                   as a typed error for THAT item; the other tasks are unaffected.
    sanity_check   flags (never edits) a wrong sign or an absurd order of magnitude.

The LLM never sees the database and never writes a number: it only chooses what to fetch.
"""

import re
from collections.abc import Callable
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field

from dupla_entrada.graph.change import add_comparison
from dupla_entrada.graph.change_parts import add_parts
from dupla_entrada.graph.state import MetricOutcome, PlanItem, State
from dupla_entrada.metrics.definitions import (
    DEFINITIONS,
    DERIVED_PLAN_TYPES,
    SUGGESTIONS,
)

METRIC_HELP = """Métricas disponíveis (use exatamente estes nomes):
- net_income: lucro líquido | revenue: receita líquida (não financeiras) | financial_intermediation_income: receita de intermediação financeira (bancos)
- gross_profit: lucro bruto | total_assets: ativo total | total_liabilities: passivo total | equity: patrimônio líquido
- cash: caixa e equivalentes | gross_debt: dívida bruta | eps: lucro por ação
- net_margin: margem líquida | roe: retorno sobre o patrimônio | yoy_growth: crescimento anual de outra métrica (preencha base_metric)"""

PLAN_SYSTEM = (
    "Você planeja consultas numéricas sobre demonstrações financeiras de empresas listadas. "
    "Receba a pergunta, as empresas já identificadas (cvm_code) e os anos citados. Devolva uma lista de "
    "itens: cada item tem um cvm_code (apenas dos listados), as métricas e os anos desejados. "
    "Se a pergunta não cita ano, deixe fiscal_years vazio. Nunca invente empresas nem números.\n\n"
    + METRIC_HELP
)

ALL_METRICS = {name for name, _ in DEFINITIONS} | set(DERIVED_PLAN_TYPES)
MIN_YEAR = 2010


class PlanSpec(BaseModel):
    cvm_code: int
    metrics: list[str]
    fiscal_years: list[int] = Field(default_factory=list)
    base_metric: str | None = Field(default=None, description="só para yoy_growth")


class Plan(BaseModel):
    items: list[PlanSpec]


# --- pure logic -----------------------------------------------------------------


def applicable(metric: str, plan_type: str) -> bool:
    return (metric, plan_type) in DEFINITIONS or plan_type in DERIVED_PLAN_TYPES.get(
        metric, ()
    )


# "de 2024 para 2025", "entre 2024 e 2025"; not "de 2024 e 2025", which lists two years
_SPAN = re.compile(
    r"\b(?:de\s+(20\d\d)\s+(?:para|a|até)|entre\s+(20\d\d)\s+e)\s+(20\d\d)\b",
    re.IGNORECASE,
)


def base_years(question: str) -> set[int]:
    """The years a question names as the start, and never the end, of a one-year growth."""
    spans = [(int(a or b), int(end)) for a, b, end in _SPAN.findall(question)]
    one_year = {start for start, end in spans if end == start + 1}
    return one_year - {end for _, end in spans}


def expand(
    plan: Plan, default_years: dict[int, int], question: str = ""
) -> list[PlanItem]:
    """One PlanItem per (company, metric, year). No year given: the company's latest (`default_years`)."""
    items: list[PlanItem] = []
    bases = base_years(question)
    for spec in plan.items:
        years = spec.fiscal_years or (
            [default_years[spec.cvm_code]] if spec.cvm_code in default_years else []
        )
        for metric in spec.metrics:
            wanted = years
            if metric == "yoy_growth":
                # a base year is dropped only if the growth it is the base of is in this spec
                wanted = [y for y in years if not (y in bases and y + 1 in years)]
            for year in wanted:
                item: PlanItem = {
                    "cvm_code": spec.cvm_code,
                    "metric": metric,
                    "fiscal_year": year,
                }
                if metric == "yoy_growth":
                    item["base_metric"] = spec.base_metric or ""
                items.append(item)
    return items


def validate_plan(
    items: list[PlanItem],
    allowed_codes: set[int],
    plan_types: dict[int, str],
    this_year: int | None = None,
) -> tuple[list[PlanItem], list[dict]]:
    """Split into (valid, rejected). Rejected entries: {"item", "reason", "suggestion"}."""
    this_year = this_year or date.today().year
    valid: list[PlanItem] = []
    rejected: list[dict] = []
    seen: set[tuple] = set()

    def reject(item: PlanItem, reason: str, suggestion: str | None = None) -> None:
        rejected.append(
            {"item": dict(item), "reason": reason, "suggestion": suggestion}
        )

    for item in items:
        metric, code, year = item["metric"], item["cvm_code"], item["fiscal_year"]
        if code not in allowed_codes:
            reject(item, f"empresa {code} não foi identificada na pergunta")
        elif metric not in ALL_METRICS:
            reject(item, f"métrica desconhecida: {metric}")
        elif not MIN_YEAR <= year <= this_year:
            reject(item, f"ano fora do intervalo ({year})")
        elif not applicable(metric, plan_types.get(code, "non_financial")):
            suggestion = SUGGESTIONS.get(
                (metric, plan_types.get(code, "non_financial"))
            )
            reject(
                item,
                f"{metric} não se aplica ao tipo de plano {plan_types.get(code)}",
                suggestion,
            )
        elif metric == "yoy_growth" and item.get("base_metric") not in ALL_METRICS - {
            "yoy_growth"
        }:
            reject(item, "yoy_growth precisa de uma métrica-base válida")
        else:
            key = (code, metric, year, item.get("base_metric"))
            if key not in seen:  # the LLM may repeat an item
                seen.add(key)
                valid.append(item)
    return valid, rejected


_POSITIVE = {
    "revenue",
    "financial_intermediation_income",
    "total_assets",
    "total_liabilities",
}
MAX_BRL = Decimal(
    "5e13"
)  # R$ 50 trillion: far above any listed company (Petrobras is ~R$ 1.2e12)
MAX_RATIO = Decimal(10)  # 1000%


def sanity_warnings(outcomes: list[MetricOutcome]) -> list[str]:
    """Flags only: a wrong sign or an absurd magnitude is shown to the user, never "fixed"."""
    warnings: list[str] = []
    for outcome in outcomes:
        result = outcome.get("result")
        if not result or "value" not in result:
            continue
        metric, value, unit = result["metric"], Decimal(result["value"]), result["unit"]
        who = f"{result['company_name']} {metric} {result['fiscal_year_end'][:4]}"
        if metric in _POSITIVE and value <= 0:
            warnings.append(f"{who}: valor não positivo ({value})")
        if unit == "BRL" and abs(value) > MAX_BRL:
            warnings.append(f"{who}: ordem de grandeza suspeita ({value})")
        if unit == "ratio" and abs(value) > MAX_RATIO:
            warnings.append(f"{who}: razão fora do esperado ({value})")
    return warnings


# --- nodes (built around their dependencies) --------------------------------------


def plan_node(
    llm,
    plan_types: Callable[[list[int]], dict[int, str]],
    latest_year: Callable[[int], int | None],
):
    def plan_metrics(state: State) -> dict:
        entities = state.get("entities", [])
        codes = {e["cvm_code"] for e in entities}
        names = "; ".join(f"{e['name']} (cvm_code {e['cvm_code']})" for e in entities)
        user = f"Pergunta: {state['question']}\nEmpresas: {names}\nAnos citados: {state.get('fiscal_years') or 'nenhum'}"
        plan = llm.parse(PLAN_SYSTEM, user, Plan)
        defaults = {c: y for c in codes if (y := latest_year(c)) is not None}
        types = plan_types(sorted(codes))
        valid, rejected = validate_plan(
            expand(plan, defaults, state["question"]), codes, types
        )
        # the user did not ask for these: one that does not apply is dropped without a reason
        added = add_comparison(valid, state["question"])
        added += add_parts(valid, state["question"])
        extra, _ = validate_plan(added, codes, types)
        valid += extra
        return {"plan": valid, "plan_rejected": rejected}

    return plan_metrics


def get_metric_node(run_tool: Callable[..., dict]):
    """`run_tool(cvm_code, metric, fiscal_year, base_metric)` returns the tool JSON (result or ToolError).
    An `auto` item also passes `previous_column=True`."""

    def get_metric(payload: dict) -> dict:
        request = payload["request"]
        if request is None:
            return {
                "numeric_results": [
                    {
                        "request": None,
                        "result": None,
                        "error": {
                            "type": "EmptyPlan",
                            "error": "nenhuma consulta válida no plano",
                        },
                    }
                ]
            }
        # the year before the first filing exists only in that filing's previous-year column
        extra = {"previous_column": True} if request.get("auto") else {}
        try:
            out = run_tool(
                request["cvm_code"],
                request["metric"],
                request["fiscal_year"],
                request.get("base_metric"),
                **extra,
            )
        except Exception as error:  # noqa: BLE001  one item must never take the others down
            out = {"error": str(error), "type": type(error).__name__}
        if "error" in out:
            return {
                "numeric_results": [{"request": request, "result": None, "error": out}]
            }
        results = out["results"]  # EPS may return one per share class
        return {
            "numeric_results": [
                {"request": request, "result": r, "error": None} for r in results
            ]
        }

    return get_metric


def sanity_node(state: State) -> dict:
    return {"sanity_warnings": sanity_warnings(state.get("numeric_results", []))}


def db_tools(database_url: str):
    """Real dependencies on the database: tool runner, plan types, latest fiscal year."""
    import psycopg

    from dupla_entrada.tools.core import get_metric as tool
    from dupla_entrada.tools.schemas import MetricName

    def run_tool(
        cvm_code: int,
        metric: str,
        fiscal_year: int,
        base_metric: str | None,
        previous_column: bool = False,
    ) -> dict:
        with psycopg.connect(database_url) as conn:
            return tool(
                conn,
                cvm_code,
                MetricName(metric),
                fiscal_year,
                None,
                MetricName(base_metric) if base_metric else None,
                previous_column,
            )

    def plan_types(codes: list[int]) -> dict[int, str]:
        with psycopg.connect(database_url) as conn:
            rows = conn.execute(
                "SELECT cvm_code, plan_type FROM company WHERE cvm_code = ANY(%s)",
                (codes,),
            ).fetchall()
        return {c: p or "non_financial" for c, p in rows}

    def latest_year(cvm_code: int) -> int | None:
        with psycopg.connect(database_url) as conn:
            row = conn.execute(
                "SELECT max(extract(year FROM ref_date))::int FROM v_current_dfp_document WHERE cvm_code = %s",
                (cvm_code,),
            ).fetchone()
        return row[0] if row else None

    return run_tool, plan_types, latest_year
