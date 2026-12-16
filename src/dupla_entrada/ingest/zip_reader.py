"""Read CVM CSVs inside a ZIP, row by row (card F1-02).

Facts from the spec: the CSVs are Latin-1, separated by `;` (F1), money values
are text with 10 decimals, `ESCALA_MOEDA` is `MIL` or `UNIDADE` (F2), and each
account appears twice per document, `ÚLTIMO` and `PENÚLTIMO` (F3).

Rule: no `float` ever touches a monetary value. Values stay text until they
become `Decimal`.

Source of the data: CVM, Portal Dados Abertos, ODbL license ("Fonte: CVM").
"""

import csv
import io
import json
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

ENCODING = "latin-1"
DELIMITER = ";"


class Scale(StrEnum):
    """`ESCALA_MOEDA`: how many reais one unit of `VL_CONTA` is worth."""

    UNIT = "UNIDADE"
    THOUSAND = "MIL"


SCALE_FACTOR = {Scale.UNIT: Decimal(1), Scale.THOUSAND: Decimal(1000)}


class PeriodOrder(StrEnum):
    """`ORDEM_EXERC`: the latest period of the document or the previous one."""

    LAST = "ÚLTIMO"
    PREVIOUS = "PENÚLTIMO"


class AccountRow(BaseModel):
    """One account line of a statement. English names follow spec table `dfp_account`."""

    model_config = ConfigDict(populate_by_name=True, frozen=True)

    cvm_code: int = Field(validation_alias="CD_CVM")
    ref_date: date = Field(validation_alias="DT_REFER")
    version: int = Field(validation_alias="VERSAO")
    period_order: PeriodOrder = Field(validation_alias="ORDEM_EXERC")
    account_code: str = Field(validation_alias="CD_CONTA", min_length=1)
    column_name: str = Field(
        default="", validation_alias="COLUNA_DF"
    )  # only DMPL has it
    account_name: str = Field(validation_alias="DS_CONTA")
    original_value: Decimal = Field(validation_alias="VL_CONTA")
    scale: Scale = Field(validation_alias="ESCALA_MOEDA")
    period_start: date | None = Field(default=None, validation_alias="DT_INI_EXERC")
    fiscal_year_end: date = Field(validation_alias="DT_FIM_EXERC")
    is_fixed_account: bool = Field(validation_alias="ST_CONTA_FIXA")

    @field_validator("original_value", mode="before")
    @classmethod
    def _value_must_be_text(cls, value: Any) -> Any:
        """Reject a float before it can lose precision. CSV always gives text."""
        if isinstance(value, float):
            # ValueError on purpose: Pydantic turns it into a ValidationError (a reject).
            raise ValueError("monetary values must be text or Decimal, never float")  # noqa: TRY004
        return value

    @field_validator("is_fixed_account", mode="before")
    @classmethod
    def _parse_s_or_n(cls, value: Any) -> Any:
        if value == "S":
            return True
        if value == "N":
            return False
        raise ValueError(f"expected 'S' or 'N', got {value!r}")

    @field_validator("period_start", mode="before")
    @classmethod
    def _empty_date_is_none(cls, value: Any) -> Any:
        return None if value == "" else value

    @property
    def effective_scale(self) -> Scale:
        """Per-share accounts (3.99 and children) are in reais even when the file says MIL (F1-09)."""
        if self.account_code == "3.99" or self.account_code.startswith("3.99."):
            return Scale.UNIT
        return self.scale

    @property
    def value_brl(self) -> Decimal:
        """Value in reais: the original value times the effective scale. Exact, no float."""
        return self.original_value * SCALE_FACTOR[self.effective_scale]


@dataclass
class ReadStats:
    """Counts for one reading run: read = valid + rejected."""

    read: int = 0
    valid: int = 0
    rejected: int = 0


def find_csv_name(zip_path: Path, fragment: str) -> str:
    """Return the one member whose name contains `fragment`.

    The CSV names change with the year (`..._DRE_con_2025.csv`), so callers
    look for `DRE_con` instead of hard-coding the full name.
    """
    with zipfile.ZipFile(zip_path) as archive:
        matches = [name for name in archive.namelist() if fragment in name]
    if len(matches) != 1:
        raise LookupError(
            f"expected exactly one CSV with {fragment!r} in {zip_path}, got {matches}"
        )
    return matches[0]


def iter_rows(zip_path: Path, csv_name: str) -> Iterator[dict[str, str]]:
    """Yield the rows of one CSV inside a ZIP, one at a time (constant memory).

    The ZIP member is decompressed as a stream: the file is never fully in memory.
    """
    with zipfile.ZipFile(zip_path) as archive, archive.open(csv_name) as raw:
        text = io.TextIOWrapper(raw, encoding=ENCODING, newline="")
        yield from csv.DictReader(text, delimiter=DELIMITER)


def validate_row(row: dict[str, str]) -> tuple[AccountRow | None, list[str]]:
    """Pure: return the parsed row, or None plus the list of error messages."""
    if None in row:  # csv.DictReader stores extra fields under the key None
        return None, ["row has more fields than the header (columns may be shifted)"]
    try:
        return AccountRow.model_validate(row), []
    except ValidationError as error:
        return None, [
            f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()
        ]


def iter_account_rows(
    rows: Iterable[dict[str, str]], stats: ReadStats, rejects_path: Path
) -> Iterator[AccountRow]:
    """Validate raw rows. Invalid ones go to `rejects_path` (JSON Lines), never dropped silently.

    The rejects file is created only if there is at least one rejected row.
    """
    rejects_file = None
    try:
        for line_number, row in enumerate(rows, start=2):  # line 1 is the header
            stats.read += 1
            account, errors = validate_row(row)
            if account is None:
                stats.rejected += 1
                if rejects_file is None:
                    rejects_path.parent.mkdir(parents=True, exist_ok=True)
                    rejects_file = rejects_path.open("w", encoding="utf-8")
                record = {
                    "line": line_number,
                    "errors": errors,
                    "row": {str(key): value for key, value in row.items()},
                }
                rejects_file.write(json.dumps(record, ensure_ascii=False) + "\n")
                continue
            stats.valid += 1
            yield account
    finally:
        if rejects_file is not None:
            rejects_file.close()


def main(
    zip_path: Path, fragment: str = "DRE_con", rejects_path: Path | None = None
) -> None:
    """Print the first 5 valid rows of a statement and the counts."""
    csv_name = find_csv_name(zip_path, fragment)
    stats = ReadStats()
    rejects = rejects_path or Path("data/rejects") / f"{csv_name}.rejects.jsonl"
    print(f"Reading {csv_name} (Fonte: CVM)")
    for index, account in enumerate(
        iter_account_rows(iter_rows(zip_path, csv_name), stats, rejects)
    ):
        if index < 5:
            print(account.model_dump_json())
    print(f"read={stats.read} valid={stats.valid} rejected={stats.rejected}")


if __name__ == "__main__":
    import sys

    main(Path(sys.argv[1]), *sys.argv[2:3])
