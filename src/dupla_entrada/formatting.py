"""Display of numbers in pt-BR (pure). The only place that rounds a value for the reader.

1234567.89 -> "R$ 1,23 milhão". Ratios become percentages. The exact Decimal stays in the tool result.
"""

from decimal import ROUND_HALF_UP, Decimal

_SCALES = (
    (Decimal(10) ** 12, "trilhão", "trilhões"),
    (Decimal(10) ** 9, "bilhão", "bilhões"),
    (Decimal(10) ** 6, "milhão", "milhões"),
)


def pt_number(value: Decimal, places: int = 2) -> str:
    """12345.678 -> '12.345,68' (dot for thousands, comma for decimals)."""
    rounded = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    text = f"{rounded:,.{places}f}"
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


def format_brl(value: Decimal) -> str:
    sign = "-" if value < 0 else ""
    magnitude = abs(value)
    for factor, singular, plural in _SCALES:
        if magnitude >= factor:
            scaled = (magnitude / factor).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            return f"{sign}R$ {pt_number(scaled)} {singular if scaled == 1 else plural}"
    return f"{sign}R$ {pt_number(magnitude)}"


def format_value(value: Decimal, unit: str) -> str:
    if unit == "ratio":
        return f"{pt_number(value * 100)}%"
    if unit == "BRL_per_share":
        return f"R$ {pt_number(value)} por ação"
    return format_brl(value)
