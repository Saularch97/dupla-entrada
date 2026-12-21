"""Plain data and errors of the metrics layer (card F1-10). No database, no I/O."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


class MetricError(Exception):
    """Base class: every failure of the metrics layer is explicit, never a silent None."""


class UnknownMetric(MetricError):
    pass


class CompanyNotFound(MetricError):
    pass


class PeriodNotFound(MetricError):
    """No statements for this company, fiscal year end and scope."""


class AccountNotFound(MetricError):
    """The rule found no account in this company's statements (the rule failed or the data is missing)."""


class AmbiguousAccount(MetricError):
    """The rule matched more than one account: refuse to guess."""


class UndefinedMetric(MetricError):
    """The metric exists but the arithmetic is not defined (division by zero, negative equity...)."""


class MetricNotApplicable(MetricError):
    """RN-10: the metric does not apply to this plan type. `suggestion` is the equivalent, if any."""

    def __init__(
        self, metric: str, plan_type: str, suggestion: str | None = None
    ) -> None:
        self.metric, self.plan_type, self.suggestion = metric, plan_type, suggestion
        hint = f"; try {suggestion}" if suggestion else ""
        super().__init__(f"{metric} does not apply to plan type {plan_type}{hint}")


@dataclass(frozen=True)
class Account:
    """One statement line of the current version of a document (a row of dfp_account)."""

    doc_id: int
    version: int
    ref_date: date
    fiscal_year_end: date
    scope: str
    statement: str
    account_code: str
    account_name: str
    value: Decimal  # in reais (RN-07)
    source_file: str


@dataclass(frozen=True)
class MetricValue:
    """RN-11: a number and where it came from. `sources` are the accounts it was built from."""

    metric: str
    value: Decimal
    unit: str  # 'BRL', 'BRL_per_share' or 'ratio'
    cvm_code: int
    plan_type: str
    rule_version: int
    scope: str
    fiscal_year_end: date
    sources: tuple[Account, ...]
    label: str = ""  # EPS: the share class (ON, PN...)
    original_value: Decimal | None = (
        None  # D-06: what the year's own DFP said, only when it differs (restated)
    )

    @property
    def doc_id(self) -> int:
        return self.sources[0].doc_id

    @property
    def version(self) -> int:
        return self.sources[0].version

    @property
    def account_codes(self) -> str:
        return "+".join(a.account_code for a in self.sources)
