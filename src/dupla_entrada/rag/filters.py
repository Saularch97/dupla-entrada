"""Metadata filters shared by the vector, lexical and hybrid searches (RN-23, RN-24).

Pure: turns a `Filters` into a SQL fragment and bound parameters (values are never glued into
the SQL). The fragment only uses fixed text, so it is safe to splice into a query.
"""

import json
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Filters:
    """`None` means no filter. Dates apply to the document's reference date (`ref_date`)."""

    cvm_code: int | None = None
    category: str | None = None
    ref_date_from: date | None = None
    ref_date_to: date | None = None  # inclusive

    def equality(self) -> dict[str, int | str]:
        return {
            key: value
            for key, value in (
                ("cvm_code", self.cvm_code),
                ("category", self.category),
            )
            if value is not None
        }


def where_clause(filters: Filters | None) -> tuple[str, dict]:
    """SQL condition on `chunk` (always valid, `TRUE` when empty) and its parameters."""
    filters = filters or Filters()
    conditions = ["metadata @> %(f_eq)s::jsonb"]
    params: dict = {"f_eq": json.dumps(filters.equality())}
    if filters.ref_date_from is not None:
        conditions.append("(metadata->>'ref_date')::date >= %(f_from)s")
        params["f_from"] = filters.ref_date_from
    if filters.ref_date_to is not None:
        conditions.append("(metadata->>'ref_date')::date <= %(f_to)s")
        params["f_to"] = filters.ref_date_to
    return " AND ".join(conditions), params
