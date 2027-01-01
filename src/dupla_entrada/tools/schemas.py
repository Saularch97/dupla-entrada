"""Input and output models of the numeric tools (card F1-11, RN-11).

The LLM only sees what is declared here: names, types, enums and descriptions are the tool's contract.
Money is `Decimal` and goes to JSON as a string, never as a float.
"""

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field

ATTRIBUTION = "Fonte: CVM"


class MetricName(StrEnum):
    NET_INCOME = "net_income"
    REVENUE = "revenue"
    FINANCIAL_INTERMEDIATION_INCOME = "financial_intermediation_income"
    GROSS_PROFIT = "gross_profit"
    OPERATING_RESULT = "operating_result"
    FINANCIAL_RESULT = "financial_result"
    INCOME_TAX = "income_tax"
    DISCONTINUED_OPERATIONS = "discontinued_operations"
    INTERMEDIATION_RESULT = "intermediation_result"
    OTHER_OPERATING_RESULT = "other_operating_result"
    DEBT_LOCAL_CURRENCY = "debt_local_currency"
    DEBT_FOREIGN_CURRENCY = "debt_foreign_currency"
    DEBT_LOANS = "debt_loans"
    DEBT_DEBENTURES = "debt_debentures"
    DEBT_LEASES = "debt_leases"
    DEBT_CURRENT = "debt_current"
    DEBT_NON_CURRENT = "debt_non_current"
    TOTAL_ASSETS = "total_assets"
    TOTAL_LIABILITIES = "total_liabilities"
    EQUITY = "equity"
    CASH = "cash"
    GROSS_DEBT = "gross_debt"
    EPS = "eps"
    NET_MARGIN = "net_margin"
    ROE = "roe"
    YOY_GROWTH = "yoy_growth"


class Scope(StrEnum):
    CONSOLIDATED = "consolidated"
    INDIVIDUAL = "individual"


class Provenance(BaseModel):
    """One statement line a number was built from (RN-11)."""

    doc_id: int
    version: int = Field(
        description="VERSAO of the document: the highest one is the current value"
    )
    ref_date: date
    fiscal_year_end: date
    scope: Scope
    statement: str
    account_code: str
    account_name: str
    source_file: str


class NumericResult(BaseModel):
    """A number with everything needed to cite it. `value` is the only number the answer may use."""

    metric: MetricName
    value: Decimal
    unit: str = Field(description="BRL, BRL_per_share, or ratio (0.25 means 25%)")
    label: str = Field(
        default="", description="Share class for EPS (ON, PN...), empty otherwise"
    )
    cvm_code: int
    company_name: str
    plan_type: str
    rule_version: int
    scope: Scope
    fiscal_year_end: date
    doc_id: int
    version: int
    provenance: list[Provenance]
    original_value: Decimal | None = Field(
        default=None,
        description="Set only when the value was restated: what the first DFP of that year said (D-06)",
    )
    attribution: str = ATTRIBUTION


class MetricResponse(BaseModel):
    results: list[NumericResult] = Field(
        description="One result, except EPS: one per share class"
    )


class ToolError(BaseModel):
    """What a tool returns instead of raising: the LLM can read it, a stack trace would be useless."""

    error: str
    type: str
    suggestion: str | None = None
    options: list[dict] | None = None


class CompanyOption(BaseModel):
    cvm_code: int
    name: str
    is_active: bool
    score: float


class ResolveResponse(BaseModel):
    decision: str = Field(description="resolved, ambiguous or not_found")
    company: CompanyOption | None = None
    options: list[CompanyOption] = []


class PeriodInfo(BaseModel):
    fiscal_year_end: date
    version: int
    is_restated: bool
    scopes: list[Scope]
    doc_id: int


class PeriodsResponse(BaseModel):
    cvm_code: int
    company_name: str
    periods: list[PeriodInfo]
    attribution: str = ATTRIBUTION


class AuditOpinion(StrEnum):
    """Class of the auditor's opinion, from `TP_RELAT_AUD` (never inferred from the text)."""

    UNQUALIFIED = "unqualified"  # Sem Ressalva
    QUALIFIED = "qualified"  # Com Ressalva
    DISCLAIMER = "disclaimer"  # Negativa de Opinião
    ADVERSE = "adverse"  # Adverso


class Passage(BaseModel):
    """A cited passage of the auditor's report: which chunk, which section, what it says."""

    chunk_id: str
    origin: str
    section: str
    text: str
    score: float


class AuditReportResponse(BaseModel):
    cvm_code: int
    company_name: str
    ref_date: date
    version: int
    opinion: AuditOpinion
    is_modified: bool
    passages: list[Passage] = Field(
        default=[],
        description="Why, for a modified opinion, when an explainer was given",
    )
    attribution: str = ATTRIBUTION


class SearchPassage(BaseModel):
    """A retrieved passage with what a citation needs (RN-23, RN-25)."""

    n: int = Field(description="Number to cite as [n]")
    chunk_id: str
    label: str = Field(description="Company, category and date")
    link: str = Field(description="PDF link; empty for audit reports")
    text: str
    score: float = Field(description="Cross-encoder relevance, 0 to 1")


class SearchResponse(BaseModel):
    passages: list[SearchPassage]
    sufficient: bool = Field(
        description="False when even the best passage scores under the threshold: say inconclusive"
    )
    attribution: str = ATTRIBUTION
