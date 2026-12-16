"""E8: break a correct answer on purpose and see whether the verifier notices (mutation testing).

Five kinds of mutant, each one a way an LLM could get a number wrong:
  digit    the last digit of a number changes by one unit
  scale    millions <-> billions
  sign     a minus appears in front of a positive number
  year     2025 -> 2024
  invent   a number that no tool returned is added
"""

import re
from dataclasses import dataclass

from dupla_entrada.verify.numbers import extract_numbers

SCALE_SWAPS = {
    "bilhões": "milhões",
    "bilhão": "milhão",
    "milhões": "bilhões",
    "milhão": "bilhão",
    "mil": "milhões",
}
INVENTED = " Além disso, a margem foi de 37,41% e a dívida de R$ 7,77 bilhões."


@dataclass(frozen=True)
class Mutant:
    kind: str
    text: str


def _replace(text: str, start: int, end: int, new: str) -> str:
    return text[:start] + new + text[end:]


def mutate(text: str) -> list[Mutant]:
    """All mutants of one correct answer (one change each). Pure."""
    extraction = extract_numbers(text)
    mutants: list[Mutant] = []
    for number in extraction.numbers:
        start, end = number.span
        span_text = text[start:end]
        digit_positions = [i for i, c in enumerate(span_text) if c.isdigit()]
        if digit_positions:
            last = start + digit_positions[-1]
            changed = str((int(text[last]) + 1) % 10)
            mutants.append(Mutant("digit", _replace(text, last, last + 1, changed)))
        scale = re.search(r"(bilhões|bilhão|milhões|milhão|mil)\b", span_text)
        if scale and scale.group(1) in SCALE_SWAPS:
            s, e = start + scale.start(1), start + scale.end(1)
            mutants.append(
                Mutant("scale", _replace(text, s, e, SCALE_SWAPS[scale.group(1)]))
            )
        if not number.negative:
            mutants.append(Mutant("sign", _replace(text, start, start, "-")))
    for match in re.finditer(r"\b(?:19|20)\d{2}\b", text):
        year = int(match.group(0))
        mutants.append(
            Mutant("year", _replace(text, match.start(), match.end(), str(year - 1)))
        )
    mutants.append(Mutant("invent", text.rstrip() + INVENTED))
    return mutants
