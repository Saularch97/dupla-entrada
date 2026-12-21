"""RN-12: every number in an answer must come from a tool result.

    extract_numbers(text) -> numbers the text cites (pt-BR format, pure)
    verify(text, results) -> Verdict(ok, unverified numbers, unverified years)

Rules:
  * Tolerance is half a unit of the LAST digit shown: "R$ 45,85 bilhões" accepts 45.845e9 to 45.855e9.
  * Years and dates are not values, but they are CHECKED against the periods of the results
    (a number from the wrong year is a classic error), so changing 2025 to 2024 is caught.
  * Ignored on purpose: account codes (3.11, 2.01.04), list numbering, version/ID words, letters+digits (B3).
  * An unsigned number matches the absolute value ("prejuízo de R$ 2 bi"); a number with an explicit minus
    must match the signed value.
Limit: this checks that a number EXISTS in the results, not that it is attached to the right company,
metric or period in the sentence.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from dupla_entrada.tools.schemas import NumericResult

SCALE_FACTORS = {
    "mil": Decimal(10) ** 3,
    "mi": Decimal(10) ** 6, "milhão": Decimal(10) ** 6, "milhões": Decimal(10) ** 6,
    "bi": Decimal(10) ** 9, "bilhão": Decimal(10) ** 9, "bilhões": Decimal(10) ** 9,
    "tri": Decimal(10) ** 12, "trilhão": Decimal(10) ** 12, "trilhões": Decimal(10) ** 12,
}  # fmt: skip
MINUS = "-−–"

_DATES = [
    re.compile(r"\b\d{1,2}/\d{1,2}/(?P<year>\d{4})\b"),
    re.compile(r"\b(?P<year>\d{4})-\d{2}-\d{2}\b"),
    re.compile(r"\b\d{1,2} de [a-zçãé]+ de (?P<year>\d{4})\b", re.IGNORECASE),
]
_ACCOUNT_CODE = re.compile(r"(?<![\w.])\d(?:\.\d{2})+(?![\w.])")
_LIST_NUMBER = re.compile(r"(?m)^\s*\d+[.)]\s")
_ID_WORDS = re.compile(
    r"(?i)\b(?:versões|versão|versao|id_doc|cd_cvm|cvm|código|codigo|conta|contas|regra)\b[\s:.#]*v?\d+"
)
_NUMBER = re.compile(
    rf"""(?<![\w,.])
    (?P<sign>[{MINUS}])?\s?
    (?P<cur>R\$\s?)?
    (?P<sign2>[{MINUS}])?
    (?P<num>\d{{1,3}}(?:\.\d{{3}})+(?:,\d+)?|\d+(?:,\d+)?)
    (?P<pct>\s?%)?
    (?:\s(?P<scale>trilhões|trilhão|bilhões|bilhão|milhões|milhão|tri|bi|mi|mil)\b)?""",
    re.VERBOSE | re.IGNORECASE,
)  # fmt: skip
_YEAR = re.compile(r"^(?:19|20)\d{2}$")


@dataclass(frozen=True)
class CitedNumber:
    value: Decimal  # BRL as written ("2,5 bilhões" -> 2500000000); percent in points (12,5% -> 12.5)
    kind: str  # 'brl', 'percent' or 'number'
    tolerance: (
        Decimal  # half a unit of the last digit shown, in the same scale as `value`
    )
    negative: bool
    excerpt: str
    span: tuple[int, int]


@dataclass(frozen=True)
class Extraction:
    numbers: tuple[CitedNumber, ...]
    years: tuple[int, ...]


@dataclass(frozen=True)
class Verdict:
    ok: bool
    unverified: tuple[CitedNumber, ...]
    unverified_years: tuple[int, ...]


def _blank(text: str, pattern: re.Pattern[str], years: list[int] | None = None) -> str:
    def replace(match: re.Match[str]) -> str:
        if years is not None and "year" in match.groupdict():
            years.append(int(match["year"]))
        return " " * len(match.group(0))  # keep offsets stable

    return pattern.sub(replace, text)


def extract_numbers(text: str) -> Extraction:
    """Pure. Find the numbers and the years a pt-BR text cites. Spans refer to the original text."""
    years: list[int] = []
    cleaned = text
    for pattern in _DATES:
        cleaned = _blank(cleaned, pattern, years)
    for pattern in (_ACCOUNT_CODE, _LIST_NUMBER, _ID_WORDS):
        cleaned = _blank(cleaned, pattern)

    numbers: list[CitedNumber] = []
    for match in _NUMBER.finditer(cleaned):
        raw = match["num"]
        if _YEAR.match(raw) and not (match["cur"] or match["pct"] or match["scale"]):
            years.append(int(raw))
            continue
        digits = raw.replace(".", "").replace(",", ".")
        decimals = len(raw.split(",")[1]) if "," in raw else 0
        factor = SCALE_FACTORS[match["scale"].lower()] if match["scale"] else Decimal(1)
        kind = (
            "percent"
            if match["pct"]
            else "brl"
            if (match["cur"] or match["scale"])
            else "number"
        )
        numbers.append(
            CitedNumber(
                value=Decimal(digits) * factor,
                kind=kind,
                tolerance=Decimal("0.5") * Decimal(10) ** -decimals * factor,
                negative=bool(match["sign"] or match["sign2"]),
                excerpt=match.group(0).strip(),
                span=(match.start("num"), match.end()),
            )
        )
    return Extraction(tuple(numbers), tuple(years))


def _candidates(result: NumericResult, kind: str) -> list[Decimal]:
    """The values of a result a cited number of this kind may refer to."""
    if kind == "percent":
        return [result.value * 100] if result.unit == "ratio" else []
    if kind == "brl":
        return [result.value] if result.unit != "ratio" else []
    return (
        [result.value, result.value * 100] if result.unit == "ratio" else [result.value]
    )


def _matches(cited: CitedNumber, results: Sequence[NumericResult]) -> bool:
    for result in results:
        pool = _candidates(result, cited.kind)
        if (
            result.original_value is not None
        ):  # a restated value may be quoted next to its original
            pool += _candidates(
                result.model_copy(update={"value": result.original_value}), cited.kind
            )
        for actual in pool:
            target = actual if cited.negative else abs(actual)
            cited_value = -cited.value if cited.negative else cited.value
            if abs(cited_value - target) <= cited.tolerance:
                return True
    return False


def allowed_years(results: Sequence[NumericResult]) -> set[int]:
    years = {r.fiscal_year_end.year for r in results}
    for result in results:
        years |= {p.fiscal_year_end.year for p in result.provenance} | {
            p.ref_date.year for p in result.provenance
        }
    return years


def verify(text: str, results: Sequence[NumericResult]) -> Verdict:
    """Every number must match a result within tolerance, and every year must be a period of the results."""
    extraction = extract_numbers(text)
    unverified = tuple(n for n in extraction.numbers if not _matches(n, results))
    allowed = allowed_years(results)
    bad_years = tuple(sorted({y for y in extraction.years if y not in allowed}))
    return Verdict(
        ok=not unverified and not bad_years,
        unverified=unverified,
        unverified_years=bad_years,
    )
