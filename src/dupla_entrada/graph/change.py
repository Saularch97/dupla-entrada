"""Questions about a CHANGE ("por que o lucro mudou em 2025?") need two years, not one.

    asks_change(question)        is it a "why / how did it change" question? (pure, a regex)
    add_comparison(items, ...)   plan_metrics: adds the year before, and the growth, as `auto` items
    visible(outcomes)            what synthesize shows: an `auto` item that failed is not reported
    the_change(outcomes)         the one change a simple question asks about, for `graph/reasons.py`
    change_lines(outcomes)       the direction, decided by code and given to the model as a fact
    year_evidence(evidence, ...) drops the results of a quarter: they do not explain the year
    without_quarters(text)       the same inside annual results, which also report the 4th quarter

Without this the model got one value and a few quarterly passages, and guessed the direction: it
said Suzano's 2025 profit was "impacted negatively" when it went from a loss to a profit.

The growth is fetched too because the first year loaded has no statement before it, but its filing
carries the previous year's column: the level is missing, the direction is not.
"""

import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from dupla_entrada.formatting import format_value
from dupla_entrada.graph.state import MetricOutcome, PlanItem

# Sent only with the lines it talks about: in the system prompt it made the model quote the year
# before in answers to other questions.
CHANGE_RULES = """VARIAÇÕES (direção já calculada; valem estas regras):
- A primeira frase diz a direção e os valores dos dois exercícios abaixo, mesmo que a pergunta cite só um ano. Se a pergunta supõe a direção errada, comece corrigindo.
- Só apresente uma causa se uma evidência a ligar à mudança do ANO. Números de trimestre (1T, 2T, 3T, 4T) não explicam o ano: nesse caso escreva que os documentos consultados não explicam a mudança do ano, cite-os no formato [1][2] e termine a resposta aí.
- Um efeito negativo não explica um aumento, nem um efeito positivo explica uma queda."""
# After the passages: with only the rule above them, the model sometimes said just "the documents do
# not explain it", without the direction or the values.
CHANGE_REMINDER = "LEMBRETE: comece a resposta pela direção e pelos valores de VARIAÇÕES, mesmo que os documentos não expliquem a mudança."

_WHY = re.compile(
    r"\bpor\s*qu[eê]\b|\bpq\b|\bmotivos?\b|\braz(?:ão|ao|ões|oes)\b|\bcomo\b"
    r"|\bo que (?:explica|explicou|causou|levou|fez)\b",
    re.IGNORECASE,
)
_CHANGE = re.compile(
    r"\b(?:mud(?:ou|aram|ar|ança)|ca(?:iu|íram|iram|ir)|quedas?|sub(?:iu|iram|ir|ida)"
    r"|cresc\w+|vari(?:ou|aram|ar|ação|acao)|aument\w+|redu(?:z\w+|ção|cao)|diminu\w+"
    r"|pior(?:ou|aram|ar)|melhor(?:ou|aram|ar)|evolu\w+|recu(?:ou|aram|ar|o)|encolh\w+"
    r"|dispar(?:ou|aram)|despenc\w+)\b",
    re.IGNORECASE,
)


_QUARTER = re.compile(
    r"\b[1-4]\s?[TQ]\s?(?:20)?\d\d\b|\btrimestr\w+|\bsemestr\w+", re.IGNORECASE
)
_QUARTER_PERIOD = re.compile(
    # "quarto trimestre de 2025", "trimestre do ano": the year belongs to the quarter
    rf"(?:{_QUARTER.pattern})(?:\s+(?:de\s+20\d\d|do\s+ano(?:\s+de\s+20\d\d)?))?"
    r"|\bmesmo per[ií]odo d[eo]\s+(?:ano anterior|20\d\d)"
    # a closing date or a month is not the year: "31 de dezembro de 2025", "31/12/2025"
    r"|\b(?:janeiro|fevereiro|março|abril|maio|junho|julho|agosto|setembro|outubro|novembro"
    r"|dezembro)\s+de\s+20\d\d|\b\d{1,2}/\d{1,2}/20\d\d",
    re.IGNORECASE,
)
# A year number alone is not enough: in two-column PDFs a stray "2025" lands in any sentence, and a
# 4th-quarter figure of Copel then lost its quarter and was shown as the year's.
_YEAR_PERIOD = re.compile(
    r"\b(?:em|de|a|e|x|vs\.?|versus|ante|contra|para)\s+20\d\d\b|\b20\d\d\s+(?:[xX]\s+)?20\d\d\b|\b12M\d\d\b|\b(?:no|do|ao|o|neste) ano\b(?! anterior)|\banua(?:l|is)\b"
    r"|\b(?:12|doze) meses\b|\bexerc[ií]cios?\b",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"(?<=[.;:])\s+(?=[A-ZÀ-Ú0-9(▪•])|\n\s*\n")
# "Resultados 4T25 | 9": a short line with a bar is a page header or footer. On 40 annual passages of
# the dev questions, 80 to 200 give the same text; 40 changes 1 passage and 0 changes 2.
_PAGE_MARK = 80
# Less than this left of a passage is a heading, not evidence. On the same passages 1 to 150 keep the
# same 31; 9 were only about a quarter and are left empty.
_MIN_TEXT = 100
_AMOUNT = r"[^.;%]{0,60}?(?<![A-Z])R\$\s?\(?-?(\d[\d.]*(?:,\d+)?)\)?\s*(mil milh[õo]es|mil|milh\w+|mi|bilh\w+|bi)\b"
_STATED = {
    "net_income": re.compile(r"(?:lucro|preju[ií]zo|resultado) l[ií]quid\w*" + _AMOUNT, re.IGNORECASE),
    "revenue": re.compile(r"receita(?: operacional)?(?: l[ií]quida| total)" + _AMOUNT, re.IGNORECASE),
}  # fmt: skip
# an adjusted or recurring profit differs from ours by less than this; a small subsidiary by more
_SAME_COMPANY = 10
RESULTS_CATEGORY = "Dados Econômico-Financeiros"


def asks_change(question: str) -> bool:
    return bool(_WHY.search(question) and _CHANGE.search(question))


def asks_about_the_year(question: str) -> bool:
    """A change of a whole year: a question that names a quarter wants the quarter's passages."""
    return asks_change(question) and not _QUARTER.search(question)


def _target(item: PlanItem) -> tuple[int, str]:
    """(company, metric whose change is asked): the growth of revenue is a change of revenue."""
    metric = item["metric"]
    if metric == "yoy_growth":
        metric = item.get("base_metric") or metric
    return item["cvm_code"], metric


def _years_by_target(items: list[PlanItem]) -> dict[tuple[int, str], set[int]]:
    years: dict[tuple[int, str], set[int]] = {}
    for item in items:
        years.setdefault(_target(item), set()).add(item["fiscal_year"])
    return years


def add_comparison(items: list[PlanItem], question: str) -> list[PlanItem]:
    """The extra items, marked `auto`. None when the user already named two or more years."""
    if not asks_change(question):
        return []
    planned = {(i["cvm_code"], i["metric"], i["fiscal_year"]) for i in items}
    extra: list[PlanItem] = []
    for (code, metric), years in _years_by_target(items).items():
        if len(years) != 1:
            continue
        (year,) = years
        for level_year in (year, year - 1):
            if (code, metric, level_year) not in planned:
                extra.append(
                    {"cvm_code": code, "metric": metric, "fiscal_year": level_year, "auto": True}
                )  # fmt: skip
        if (code, "yoy_growth", year) not in planned:
            extra.append(
                {"cvm_code": code, "metric": "yoy_growth", "fiscal_year": year, "base_metric": metric, "auto": True}
            )  # fmt: skip
    return extra


def is_auto(outcome: MetricOutcome) -> bool:
    return bool((outcome.get("request") or {}).get("auto"))


def _levels(outcomes: list[MetricOutcome]) -> dict[tuple[int, str, int], list[dict]]:
    found: dict[tuple[int, str, int], list[dict]] = {}
    for o in outcomes:
        request = o.get("request")
        if request and o.get("result") and request["metric"] != "yoy_growth":
            key = (*_target(request), request["fiscal_year"])
            found.setdefault(key, []).append(o["result"])
    return found


def visible(outcomes: list[MetricOutcome]) -> list[MetricOutcome]:
    """Drop the `auto` items that failed, and the `auto` growth when both levels are there: a
    percentage over a loss ("290%") says less than the two values."""
    levels = _levels(outcomes)
    shown = []
    for o in outcomes:
        if is_auto(o):
            if not o.get("result"):
                continue
            request = o["request"]
            year = request["fiscal_year"]
            if request["metric"] == "yoy_growth" and all(
                (*_target(request), y) in levels for y in (year, year - 1)
            ):
                continue
        shown.append(o)
    return shown


def next_quarter_end(year_end: date) -> date:
    """31/12/2025 -> 31/03/2026: the last day of the third month after the fiscal year."""
    years, month = divmod(year_end.month + 2, 12)
    year, month = year_end.year + years, month + 1
    return date(year, month, monthrange(year, month)[1])


def sentences_of(text: str) -> list[str]:
    return [s for s in _SENTENCE_END.split(text) if s.strip()]


def without_quarters(text: str) -> str:
    """`text` without the sentences that report only a quarter.

    A sentence that names the year, alone or with a quarter, stays. One that names no period
    ("Esse resultado reflete...") follows the sentence before it, also after a blank line: PDFs put
    one between a 4Q heading and its list, and stopping there showed 4Q figures of Copel, Cemig and
    Vale without their quarter. Mistakes lean to dropping. Only the prompt gets this text: `verify`
    checks the answer against the original passage."""
    kept: list[str] = []
    in_quarter = False
    for sentence in _SENTENCE_END.split(text):
        names_year = bool(_YEAR_PERIOD.search(_QUARTER_PERIOD.sub(" ", sentence)))
        names_quarter = bool(_QUARTER.search(sentence))
        if names_quarter and not names_year:
            if "|" not in sentence or len(sentence) > _PAGE_MARK:
                in_quarter = True
            continue
        if names_year:
            in_quarter = False
        if not in_quarter:
            kept.append(sentence)
    return "\n".join(kept)


def year_evidence(
    evidence: list[dict], outcomes: list[MetricOutcome], question: str
) -> list[dict]:
    """The evidence without results that do not cover the whole year asked.

    The model presented the first quarter's exchange gain as the cause of the year. `ref_date` is
    the end of the period or the delivery date, so annual results are dated from the year end to
    just before the next quarter ends. On that last day (31 March, the legal deadline) the date is
    ambiguous: a document delivered the same day is annual, since a quarter cannot be reported on
    the day it ends. With any other delivery date, or none, it is withheld: an answer without a
    cause is better than a quarter given as the cause. Other documents (a fact disclosed in May) stay, unless they
    report a quarter. The passages keep their numbers."""
    if not asks_about_the_year(question):
        return evidence
    year_ends = {
        date.fromisoformat(o["result"]["fiscal_year_end"][:10])
        for o in outcomes
        if o.get("result") and not is_auto(o)
    }
    if not year_ends:
        return evidence
    facts = [o["result"] for o in outcomes if o.get("result")]
    return [
        e
        for e in usable_for_year(evidence, year_ends)
        if not about_another_company(
            e["text"],
            [f for f in facts if e.get("cvm_code") in (None, f["cvm_code"])],
        )
    ]


def about_another_company(text: str, facts: list[dict]) -> bool:
    """True when the text states the metric in reais and every value is 10 times away from ours.

    Copel's filing gives the profit of its trading subsidiary (R$ 55 million; the group made R$ 2.7
    billion), and its name can be in a sentence about the quarter, which is removed. A subsidiary
    closer in size is not detected. `facts` are the values of the company that filed the passage.
    Only the total revenue is compared: the financial revenue or a segment's is a small part of it."""
    for metric, pattern in _STATED.items():
        ours = [abs(Decimal(f["value"])) for f in facts if f["metric"] == metric]
        ours = [value for value in ours if value]
        stated = [_reais(number, unit) for number, unit in pattern.findall(text)]
        if ours and stated and not any(
            o / _SAME_COMPANY <= s <= o * _SAME_COMPANY for o in ours for s in stated
        ):  # fmt: skip
            return True
    return False


def _reais(number: str, unit: str) -> Decimal:
    unit = unit.lower()
    if unit == "mil":
        scale = 10**3
    elif unit.startswith(("mil mi", "bi")):  # "mil milhões" is a billion
        scale = 10**9
    else:
        scale = 10**6
    return Decimal(number.rstrip(".").replace(".", "").replace(",", ".")) * scale


def usable_for_year(evidence: list[dict], year_ends: set[date]) -> list[dict]:
    """The passages (dicts with text, category, ref_date, delivered_at) that can explain those years."""

    def reports_results(e: dict) -> bool:
        return e.get("category") == RESULTS_CATEGORY or bool(_QUARTER.search(e["text"]))

    def covers_the_year(e: dict) -> bool:
        if not e.get("ref_date"):
            return True
        ref = date.fromisoformat(e["ref_date"][:10])
        same_day = (e.get("delivered_at") or "")[:10] == e["ref_date"][:10]
        return any(
            end <= ref < next_quarter_end(end)
            or (same_day and ref == next_quarter_end(end))
            for end in year_ends
        )

    def too_late(e: dict) -> bool:
        """After the next fiscal year ended it speaks of another year: a 2026 notice explained 2024."""
        if not e.get("ref_date"):
            return False
        ref = date.fromisoformat(e["ref_date"][:10])
        return all((ref.year - 1, ref.month, ref.day) > (end.year, end.month, end.day) for end in year_ends)  # fmt: skip

    usable = []
    for e in evidence:
        if not reports_results(e):
            if not too_late(e):
                usable.append(e)
        elif covers_the_year(e):
            text = without_quarters(e["text"])
            if text == e["text"] or len(text) >= _MIN_TEXT:
                usable.append({**e, "text": text})
    return usable


def direction(metric: str, before: Decimal, after: Decimal) -> str:
    """The change in words. A change of sign, or a deeper negative value, is named: "fell" alone
    does not say that equity went below zero."""
    if before == after:
        return "NÃO MUDOU"
    if metric == "net_income":
        if before < 0 <= after:
            return "MELHOROU, passou de prejuízo para lucro"
        if after < 0 <= before:
            return "PIOROU, passou de lucro para prejuízo"
        if before < 0 and after < 0:
            return (
                "MELHOROU, o prejuízo diminuiu"
                if after > before
                else "PIOROU, o prejuízo aumentou"
            )
    moved = "AUMENTOU" if after > before else "CAIU"
    if before < 0 <= after:
        return f"{moved}, passou de negativo para positivo"
    if after < 0 <= before:
        return f"{moved}, passou de positivo para negativo"
    if before < 0 and after < 0:
        return f"{moved}, ficou {'menos' if after > before else 'mais'} negativo"
    return moved


def _shown(metric: str, value: Decimal, unit: str) -> str:
    """ "prejuízo de R$ 7,04 bilhões" reads better than "prejuízo de -R$ 7,04 bilhões"."""
    if metric == "net_income" and value < 0:
        return f"prejuízo de {format_value(-value, unit)}"
    return format_value(value, unit)


def _pairs(before: list[dict], after: list[dict]) -> list[tuple[dict, dict]]:
    """Comparable values only: same scope, and the same share class when there are several (EPS)."""
    several = len(before) > 1 or len(after) > 1
    return [
        (b, a)
        for a in after
        for b in before
        if a["scope"] == b["scope"] and (not several or a["label"] == b["label"])
    ]


@dataclass(frozen=True)
class YearChange:
    metric: str
    before: dict  # the results of the two years
    after: dict

    @property
    def old(self) -> Decimal:
        return Decimal(self.before["value"])

    @property
    def new(self) -> Decimal:
        return Decimal(self.after["value"])

    def told(self) -> str:
        """ "aumentou de R$ 1,00 bilhão (2024) para R$ 2,00 bilhões (2025)"."""
        moved = direction(self.metric, self.old, self.new).lower()
        values = (
            f"{_shown(self.metric, Decimal(r['value']), r['unit'])} ({r['fiscal_year_end'][:4]})"
            for r in (self.before, self.after)
        )
        return f"{moved}{',' if ',' in moved else ''} de " + " para ".join(values)

    def explained_by(self, effect: str) -> bool:
        """A loss does not explain a rise: `effect` is "raised" or "lowered"."""
        return (effect == "raised") == (self.new > self.old)


def the_change(outcomes: list[MetricOutcome], question: str) -> YearChange | None:
    """The change, when the question is about one metric of one company in one year and both values
    are there. Anything else (two companies, no year before, EPS per class) is left to the model."""
    if not asks_about_the_year(question):
        return None
    asked = [o for o in outcomes if o.get("request") and not is_auto(o)]
    if any(not o.get("result") for o in asked):
        return None
    targets = _years_by_target([o["request"] for o in asked])
    if len(targets) != 1:
        return None
    (((code, metric), years),) = targets.items()
    if len(years) > 2 or max(years) - min(years) > 1:
        return None
    levels, year = _levels(outcomes), max(years)
    pairs = _pairs(
        levels.get((code, metric, year - 1), []), levels.get((code, metric, year), [])
    )
    if len(pairs) != 1 or Decimal(pairs[0][0]["value"]) == Decimal(
        pairs[0][1]["value"]
    ):
        return None
    return YearChange(metric, *pairs[0])


def change_lines(
    outcomes: list[MetricOutcome], labels: dict[str, str], question: str
) -> list[str]:
    if not asks_change(question):
        return []
    levels = _levels(outcomes)
    growth = {
        (*_target(o["request"]), o["request"]["fiscal_year"]): o["result"]
        for o in outcomes
        if o.get("request")
        and o.get("result")
        and o["request"]["metric"] == "yoy_growth"
    }
    asked = [o["request"] for o in outcomes if o.get("request") and not is_auto(o)]
    lines = []
    for (code, metric), years in _years_by_target(asked).items():
        for year in sorted(years):
            after = levels.get((code, metric, year), [])
            pairs = _pairs(levels.get((code, metric, year - 1), []), after)
            name = labels.get(metric, metric)
            for b, a in pairs:
                unit = a["unit"]
                old, new = Decimal(b["value"]), Decimal(a["value"])
                share_class = f" ({a['label']})" if len(pairs) > 1 else ""
                lines.append(
                    f"- {a['company_name']} | {name}{share_class}: {direction(metric, old, new)}, "
                    f"de {_shown(metric, old, unit)} (exercício {year - 1}) para {_shown(metric, new, unit)} (exercício {year})"
                )
            if pairs:
                continue
            rate = growth.get((code, metric, year))
            if rate:
                change = Decimal(rate["value"])
                moved = (
                    "NÃO MUDOU" if change == 0 else "AUMENTOU" if change > 0 else "CAIU"
                )
                lines.append(
                    f"- {rate['company_name']} | {name}: {moved} no exercício {year} em relação ao anterior"
                )
            elif after and len(years) == 1:
                lines.append(
                    f"- {after[0]['company_name']} | {name}: sem dado do exercício anterior, não diga se subiu ou caiu"
                )
    return lines
