"""Load the CVM company registry into `company` and `company_alias` (card F1-04).

Privacy (RN-03, LGPD data minimization): the file has 47 columns, mostly contact data
and persons in charge. We read ONLY the columns in WHITELIST; everything else is
dropped before it reaches any other code. `AUDITOR` is not in the list on purpose:
it mixes audit firms with individual auditors, and CNPJ_AUDITOR cannot tell them apart.

Source of the data: CVM, Portal Dados Abertos, ODbL license ("Fonte: CVM").
"""

import csv
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import psycopg
from pydantic import BaseModel, ConfigDict, Field, field_validator

ENCODING = "latin-1"
DELIMITER = ";"

# A whitelist (not a blacklist): a new column the CVM adds tomorrow stays out by default.
WHITELIST = ("CD_CVM", "CNPJ_CIA", "DENOM_SOCIAL", "DENOM_COMERC", "SIT", "SETOR_ATIV")

BANK_SECTOR = "Bancos"  # RN-08


class RegistryConflictError(Exception):
    """Two rows of the same company disagree on a column we keep."""


class CompanyRecord(BaseModel):
    """One company, with English names from spec table `company`."""

    model_config = ConfigDict(populate_by_name=True, frozen=True)

    cvm_code: int = Field(validation_alias="CD_CVM", gt=0)
    cnpj: str = Field(validation_alias="CNPJ_CIA", min_length=1)
    legal_name: str = Field(validation_alias="DENOM_SOCIAL", min_length=1)
    trade_name: str | None = Field(default=None, validation_alias="DENOM_COMERC")
    status: str | None = Field(default=None, validation_alias="SIT")
    sector: str | None = Field(default=None, validation_alias="SETOR_ATIV")

    @field_validator("trade_name", "status", "sector", mode="before")
    @classmethod
    def _empty_is_none(cls, value: str | None) -> str | None:
        return None if value is None or value.strip() == "" else value.strip()

    @property
    def plan_type(self) -> str | None:
        return derive_plan_type(self.sector)


@dataclass
class LoadStats:
    read: int = 0
    companies: int = 0
    written: int = 0  # inserted or changed; 0 on a second identical run
    aliases: int = 0


# ---------------------------------------------------------------------------
# Pure logic
# ---------------------------------------------------------------------------


def derive_plan_type(sector: str | None) -> str | None:
    """RN-08: 'bank' for the sector `Bancos`, 'non_financial' otherwise.

    An empty sector gives None (unknown) instead of a guess: 6 companies in the
    sample have no sector, and a wrong plan type would select the wrong accounts.
    """
    if sector is None:
        return None
    return "bank" if sector == BANK_SECTOR else "non_financial"


def dedupe(records: Iterable[CompanyRecord]) -> list[CompanyRecord]:
    """One record per `cvm_code`. The 107 repeats differ only in TP_MERC (not kept),
    so after the whitelist they are identical. If they ever disagree, fail loudly.
    """
    by_code: dict[int, CompanyRecord] = {}
    for record in records:
        previous = by_code.setdefault(record.cvm_code, record)
        if previous != record:
            raise RegistryConflictError(
                f"cvm_code {record.cvm_code} has conflicting rows: {previous} vs {record}"
            )
    return list(by_code.values())


def aliases_of(record: CompanyRecord) -> list[tuple[str, str]]:
    """(alias, source) pairs: the legal name and, if different, the trade name."""
    pairs = [(record.legal_name, "legal_name")]
    if record.trade_name and record.trade_name != record.legal_name:
        pairs.append((record.trade_name, "trade_name"))
    return pairs


# ---------------------------------------------------------------------------
# I/O
# ---------------------------------------------------------------------------


def iter_registry(csv_path: Path) -> Iterator[CompanyRecord]:
    """Stream the registry, keeping only the whitelisted columns."""
    with csv_path.open(encoding=ENCODING, newline="") as file:
        for row in csv.DictReader(file, delimiter=DELIMITER):
            yield CompanyRecord.model_validate(
                {column: row[column] for column in WHITELIST}
            )


UPSERT_COMPANY = """
INSERT INTO company (cvm_code, cnpj, legal_name, trade_name, sector, status, plan_type)
VALUES (%(cvm_code)s, %(cnpj)s, %(legal_name)s, %(trade_name)s, %(sector)s, %(status)s, %(plan_type)s)
ON CONFLICT (cvm_code) DO UPDATE SET
    cnpj = EXCLUDED.cnpj, legal_name = EXCLUDED.legal_name, trade_name = EXCLUDED.trade_name,
    sector = EXCLUDED.sector, status = EXCLUDED.status, plan_type = EXCLUDED.plan_type
WHERE (company.cnpj, company.legal_name, company.trade_name, company.sector, company.status, company.plan_type)
      IS DISTINCT FROM
      (EXCLUDED.cnpj, EXCLUDED.legal_name, EXCLUDED.trade_name, EXCLUDED.sector, EXCLUDED.status, EXCLUDED.plan_type)
"""  # the WHERE makes a second identical run write nothing (idempotent)

INSERT_ALIAS = """
INSERT INTO company_alias (cvm_code, alias, source) VALUES (%s, %s, %s)
ON CONFLICT (cvm_code, alias) DO NOTHING
"""


def load_registry(conn: psycopg.Connection, csv_path: Path) -> LoadStats:
    """Upsert companies and their aliases in one transaction."""
    stats = LoadStats()
    records = list(iter_registry(csv_path))
    stats.read = len(records)
    companies = dedupe(records)
    stats.companies = len(companies)

    with conn.transaction(), conn.cursor() as cursor:
        for record in companies:
            cursor.execute(
                UPSERT_COMPANY, {**record.model_dump(), "plan_type": record.plan_type}
            )
            stats.written += cursor.rowcount
            for alias, source in aliases_of(record):
                cursor.execute(INSERT_ALIAS, (record.cvm_code, alias, source))
                stats.aliases += cursor.rowcount
    return stats


def main(csv_path: Path = Path("data/samples/cad_cia_aberta.csv")) -> None:
    from dupla_entrada.config import settings
    from dupla_entrada.db.conn import get_conn

    with get_conn(settings.database_url) as conn:
        stats = load_registry(conn, csv_path)
    print(
        f"read={stats.read} companies={stats.companies} "
        f"written={stats.written} new_aliases={stats.aliases}  (Fonte: CVM)"
    )


if __name__ == "__main__":
    import sys

    main(Path(sys.argv[1])) if len(sys.argv) > 1 else main()
