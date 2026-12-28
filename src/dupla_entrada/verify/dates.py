"""A payment date in an answer must be a payment date in a cited passage (case j31).

The number verifier checks digits, not what a date means: "data de corte: 7 de março" became
"pagamento em março" in the answer. The prompt cannot prevent it reliably (measured: still 1 to 3
in 30 runs at temperature 0), so code checks this one role.

Narrow on purpose. It only sees payment claims written with a month name ("pago em março de 2025"),
not "03/2025", and no other role (approval, record date). Extend it when a case shows the need.
"""

import re
from collections.abc import Sequence

_MONTHS = [
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
]
_DATE = (
    r"(?:(?P<day>\d{1,2})º? de )?(?P<month>"
    + "|".join(_MONTHS)
    + r")(?: de (?P<year>20\d\d))?"
)
_PAY = r"\b(?:pagamentos?|pag[ao]s?|pagar\w*)\b"
_CLAIM = re.compile(_PAY + r"(?P<gap>[^.;]{0,60}?)\b" + _DATE, re.IGNORECASE)
# between "pagamento" and the date, these say the date is about something else
_OTHER_ROLE = re.compile(
    r"data de corte|record date|ex-dividendo|aprovad|deliberad|anunci|balanço|comunica|declar|informa",
    re.IGNORECASE,
)
_RECORD_BEFORE = re.compile(
    r"(?:data de corte|record date)(?: para)?(?: o)? $", re.IGNORECASE
)
_NOT_PAYMENT = re.compile(r"data de corte|record date", re.IGNORECASE)


# "18 de mar. de 2026": filings abbreviate the month, and the dot would also end the sentence
_SHORT_MONTH = re.compile(
    r"(?<=\d de )(" + "|".join(m[:3] for m in _MONTHS) + r")\b\.?", re.IGNORECASE
)


def _full_months(text: str) -> str:
    full = {m[:3]: m for m in _MONTHS}
    return _SHORT_MONTH.sub(lambda found: full[found[1].lower()], text)


def _sentences(text: str) -> list[str]:
    return re.split(r"(?<=[.;])\s", _full_months(re.sub(r"\s+", " ", text)))


def _supports(sentence: str, day: str | None, month: str, year: str | None) -> bool:
    if not re.search(_PAY, sentence, re.IGNORECASE) or _NOT_PAYMENT.search(sentence):
        return False
    number = _MONTHS.index(month) + 1
    numeric = rf"\b0?{int(day) if day else r'\d{1,2}'}/0?{number}/{year or r'20\d\d'}\b"
    if re.search(numeric, sentence):
        return True
    for found in re.finditer(_DATE, sentence, re.IGNORECASE):
        if (
            found["month"].lower() == month
            and (day is None or found["day"] is None or int(found["day"]) == int(day))
            and (year is None or found["year"] is None or found["year"] == year)
        ):
            return True
    return False


def unsupported_payment_dates(answer: str, cited_texts: Sequence[str]) -> list[str]:
    """The payment claims of `answer` that no cited passage states as a payment."""
    sentences = [s for text in cited_texts for s in _sentences(text)]
    bad = []
    text = re.sub(r"\s+", " ", answer)
    for claim in _CLAIM.finditer(text):
        # "data de corte para pagamento em ..." names the record date, not a payment
        before = text[max(0, claim.start() - 40) : claim.start()]
        if _OTHER_ROLE.search(claim["gap"]) or _RECORD_BEFORE.search(before):
            continue
        day, month, year = claim["day"], claim["month"].lower(), claim["year"]
        if not any(_supports(s, day, month, year) for s in sentences):
            bad.append(claim.group(0))
    return bad
