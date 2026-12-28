"""Verification of a whole answer: SQL numbers plus numbers quoted from cited documents (RN-12).

`verify.numbers.verify` checks every number against the tool results. A textual answer may also
quote a number a document states ("R$ 13,45 bilhões de proventos"): that number is not a tool
result, so it is accepted only if the SAME digits appear in one of the passages the answer cites
(and, for a year, in the question or a cited passage). Everything else is unverified.
"""

import re
from collections.abc import Sequence

from dupla_entrada.tools.schemas import NumericResult
from dupla_entrada.verify.numbers import CitedNumber, Verdict, verify

_DIGITS = re.compile(r"\d[\d.,]*\d|\d")


def _squash(text: str) -> str:
    # slide PDFs sometimes set a zero as the letter O: "O,76x" means 0,76x
    return re.sub(r"\s+", " ", re.sub(r"\bO(?=,\d)", "0", text))


def quoted_in(number: CitedNumber, texts: Sequence[str]) -> bool:
    """The digits of the cited number appear verbatim in one of the texts."""
    match = _DIGITS.search(number.excerpt)
    if not match:
        return False
    token = match.group(0).rstrip(".,")
    return any(token in _squash(t) for t in texts)


def verify_answer(
    text: str,
    results: Sequence[NumericResult],
    cited_texts: Sequence[str] = (),
    question: str = "",
) -> Verdict:
    base = verify(text, results)
    still_bad = tuple(n for n in base.unverified if not quoted_in(n, cited_texts))
    pool = [question, *cited_texts]
    bad_years = tuple(
        y for y in base.unverified_years if not any(str(y) in t for t in pool)
    )
    return Verdict(
        ok=not still_bad and not bad_years,
        unverified=still_bad,
        unverified_years=bad_years,
    )
