"""Load the DFP document index (`dfp_cia_aberta_YYYY.csv`) into `dfp_document` (card F1-05).

The index has one row per submitted document. The statement CSVs have no ID_DOC and
join to it on (CD_CVM, DT_REFER, VERSAO).

Facts measured on the 2025 ZIP (they shaped this module):
  * 765 documents: VERSAO 1 = 675, 2 = 76, 3 = 14.
  * The statement files hold ONLY the highest version of each restated period, so the
    old values are gone from the data; only the old document entry stays in this index.
  * 5 companies in the index are missing from the registry (e.g. 80152): they get a
    stub `company` row, marked NOT_IN_REGISTRY, so the foreign key holds.

Source of the data: CVM, Portal Dados Abertos, ODbL license ("Fonte: CVM").
"""

import re
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import psycopg
from pydantic import BaseModel, ConfigDict, Field

from dupla_entrada.ingest.zip_reader import iter_rows

INDEX_NAME = re.compile(r"^dfp_cia_aberta_\d{4}\.csv$")
STUB_STATUS = "NOT_IN_REGISTRY"


class DocumentRecord(BaseModel):
    """One DFP document. English names follow spec table `dfp_document`."""

    model_config = ConfigDict(populate_by_name=True, frozen=True)

    doc_id: int = Field(validation_alias="ID_DOC")
    cvm_code: int = Field(validation_alias="CD_CVM", gt=0)
    ref_date: date = Field(validation_alias="DT_REFER")
    version: int = Field(validation_alias="VERSAO", ge=1)
    doc_category: str = Field(validation_alias="CATEG_DOC", min_length=1)
    received_at: date = Field(validation_alias="DT_RECEB")
    doc_link: str | None = Field(default=None, validation_alias="LINK_DOC")
    company_name: str = Field(validation_alias="DENOM_CIA", min_length=1)
    cnpj: str = Field(validation_alias="CNPJ_CIA", min_length=1)


@dataclass
class IndexStats:
    documents: int = 0
    written: int = 0  # inserted or changed documents; 0 on a second identical run
    stub_companies: int = 0
    aliases: int = 0


def find_index_csv(zip_path: Path) -> str:
    """The index is the member named `dfp_cia_aberta_YYYY.csv` (no statement code in it)."""
    with zipfile.ZipFile(zip_path) as archive:
        matches = [name for name in archive.namelist() if INDEX_NAME.match(name)]
    if len(matches) != 1:
        raise LookupError(f"expected one DFP index CSV in {zip_path}, got {matches}")
    return matches[0]


def iter_documents(zip_path: Path) -> list[DocumentRecord]:
    return [
        DocumentRecord.model_validate(row)
        for row in iter_rows(zip_path, find_index_csv(zip_path))
    ]


INSERT_STUB_COMPANY = """
INSERT INTO company (cvm_code, cnpj, legal_name, status)
VALUES (%s, %s, %s, %s) ON CONFLICT (cvm_code) DO NOTHING
"""
INSERT_ALIAS = """
INSERT INTO company_alias (cvm_code, alias, source) VALUES (%s, %s, 'dfp_name')
ON CONFLICT (cvm_code, alias) DO NOTHING
"""
UPSERT_DOCUMENT = """
INSERT INTO dfp_document (doc_id, cvm_code, ref_date, version, doc_category, received_at, doc_link)
VALUES (%(doc_id)s, %(cvm_code)s, %(ref_date)s, %(version)s, %(doc_category)s, %(received_at)s, %(doc_link)s)
ON CONFLICT (doc_id) DO UPDATE SET
    cvm_code = EXCLUDED.cvm_code, ref_date = EXCLUDED.ref_date, version = EXCLUDED.version,
    doc_category = EXCLUDED.doc_category, received_at = EXCLUDED.received_at, doc_link = EXCLUDED.doc_link
WHERE (dfp_document.cvm_code, dfp_document.ref_date, dfp_document.version, dfp_document.doc_category,
       dfp_document.received_at, dfp_document.doc_link)
      IS DISTINCT FROM
      (EXCLUDED.cvm_code, EXCLUDED.ref_date, EXCLUDED.version, EXCLUDED.doc_category,
       EXCLUDED.received_at, EXCLUDED.doc_link)
"""


def load_index(conn: psycopg.Connection, zip_path: Path) -> IndexStats:
    """Upsert the documents, stub companies and DFP-name aliases in one transaction."""
    records = iter_documents(zip_path)
    stats = IndexStats(documents=len(records))
    with conn.transaction(), conn.cursor() as cursor:
        for record in records:
            cursor.execute(
                INSERT_STUB_COMPANY,
                (record.cvm_code, record.cnpj, record.company_name, STUB_STATUS),
            )
            stats.stub_companies += cursor.rowcount
            cursor.execute(INSERT_ALIAS, (record.cvm_code, record.company_name))
            stats.aliases += cursor.rowcount
            cursor.execute(UPSERT_DOCUMENT, record.model_dump())
            stats.written += cursor.rowcount
    return stats


def main(zip_path: Path = Path("data/downloads/dfp_cia_aberta_2025.zip")) -> None:
    from dupla_entrada.config import settings
    from dupla_entrada.db.conn import get_conn

    with get_conn(settings.database_url) as conn:
        stats = load_index(conn, zip_path)
    print(
        f"documents={stats.documents} written={stats.written} "
        f"stub_companies={stats.stub_companies} new_aliases={stats.aliases}  (Fonte: CVM)"
    )


if __name__ == "__main__":
    import sys

    main(Path(sys.argv[1])) if len(sys.argv) > 1 else main()
