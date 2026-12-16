"""Load the IPE catalog (`ipe_cia_aberta_YYYY.csv`) into `ipe_document` (card F2-01, rule RN-18).

The catalog is the list of documents a company delivered to the CVM. This module only
indexes them; the PDFs are downloaded in F2-02.

Facts measured on the 2024-2026 files (they shaped this module, see sql/007):
  * `Protocolo_Entrega` is not a document key; `numSequencia` in the link is.
  * The protocol embeds the version, so removing those digits gives a key shared by all
    versions of one document.
  * `Codigo_CVM` has no leading zero here (the DFP has one): `int()` makes both match (F8).

Source of the data: CVM, Portal Dados Abertos, ODbL license ("Fonte: CVM").
"""

import json
import re
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import psycopg
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from dupla_entrada.ingest.zip_reader import iter_rows

# RN-18. The last one is a hypothesis (spec): its value is judged in the corpus budget.
USEFUL_CATEGORIES = (
    "Fato Relevante",
    "Comunicado ao Mercado",
    "Política de Dividendos",
    "Estatuto Social",
    "Dados Econômico-Financeiros",
)
IPE_NAME = re.compile(r"^ipe_cia_aberta_\d{4}\.csv$")
# 000906IPE 27032024 01 04537811-36: company, date, VERSION, id, check digits
PROTOCOL = re.compile(r"^(\d{6}IPE\d{8})(\d{2})(\d{8}-\d{2})$")


class IpeRecord(BaseModel):
    """One IPE document. English names follow spec table `ipe_document`."""

    model_config = ConfigDict(populate_by_name=True, frozen=True)

    cvm_code: int = Field(validation_alias="Codigo_CVM", gt=0)
    category: str = Field(validation_alias="Categoria", min_length=1)
    doc_type: str = Field(default="", validation_alias="Tipo")
    kind: str = Field(default="", validation_alias="Especie")
    subject: str = Field(default="", validation_alias="Assunto")
    ref_date: date | None = Field(default=None, validation_alias="Data_Referencia")
    delivered_at: date = Field(validation_alias="Data_Entrega")
    presentation: str = Field(validation_alias="Tipo_Apresentacao", min_length=1)
    delivery_protocol: str = Field(validation_alias="Protocolo_Entrega")
    version: int = Field(validation_alias="Versao", ge=1)
    link: str = Field(validation_alias="Link_Download", min_length=1)

    @field_validator("ref_date", mode="before")
    @classmethod
    def _empty_date_is_none(cls, value: Any) -> Any:
        return None if value == "" else value

    @property
    def sequence_no(self) -> int:
        return parse_sequence_no(self.link)

    @property
    def doc_key(self) -> str:
        return document_key(self.delivery_protocol, self.sequence_no)


# ---------------------------------------------------------------------------
# Pure logic (no network, no disk, no database)
# ---------------------------------------------------------------------------


def parse_sequence_no(link: str) -> int:
    """`numSequencia` of the download link: unique per document."""
    values = parse_qs(urlparse(link).query).get("numSequencia")
    if not values or not values[0].isdigit():
        raise ValueError(f"link has no numeric numSequencia: {link}")
    return int(values[0])


def document_key(protocol: str, sequence_no: int) -> str:
    """The protocol without its version digits: the same for every version of a document.

    A protocol that does not follow the pattern (e.g. empty) cannot be grouped, so the
    document stands alone under its own sequence number.
    """
    match = PROTOCOL.match(protocol)
    if match is None:
        return f"seq-{sequence_no}"
    return f"{match.group(1)}{match.group(3)}"


def is_useful(row: dict[str, str]) -> bool:
    return row.get("Categoria") in USEFUL_CATEGORIES


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


@dataclass
class ReadStats:
    read: int = 0  # every row of the file
    useful: int = 0  # rows in a useful category
    rejected: int = (
        0  # useful rows that failed validation (written to the rejects file)
    )


def find_catalog_csv(zip_path: Path) -> str:
    with zipfile.ZipFile(zip_path) as archive:
        matches = [name for name in archive.namelist() if IPE_NAME.match(name)]
    if len(matches) != 1:
        raise LookupError(f"expected one IPE CSV in {zip_path}, got {matches}")
    return matches[0]


def iter_records(
    rows: Iterable[dict[str, str]], stats: ReadStats, rejects_path: Path
) -> Iterator[IpeRecord]:
    """Validate the useful rows. Invalid ones go to `rejects_path`, never dropped silently."""
    rejects_file = None
    try:
        for line_number, row in enumerate(rows, start=2):  # line 1 is the header
            stats.read += 1
            if not is_useful(row):
                continue
            stats.useful += 1
            try:
                record = IpeRecord.model_validate(row)
                record.sequence_no  # noqa: B018 - fails here, not later, on a bad link
            except (ValidationError, ValueError) as error:
                stats.rejected += 1
                if rejects_file is None:
                    rejects_path.parent.mkdir(parents=True, exist_ok=True)
                    rejects_file = rejects_path.open("w", encoding="utf-8")
                rejects_file.write(
                    json.dumps(
                        {"line": line_number, "error": str(error), "row": row},
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                continue
            yield record
    finally:
        if rejects_file is not None:
            rejects_file.close()


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

UPSERT_DOCUMENT = """
INSERT INTO ipe_document (sequence_no, delivery_protocol, doc_key, version, cvm_code, category,
                          doc_type, kind, subject, ref_date, delivered_at, presentation, link)
VALUES (%(sequence_no)s, %(delivery_protocol)s, %(doc_key)s, %(version)s, %(cvm_code)s, %(category)s,
        %(doc_type)s, %(kind)s, %(subject)s, %(ref_date)s, %(delivered_at)s, %(presentation)s, %(link)s)
ON CONFLICT (sequence_no) DO UPDATE SET
    delivery_protocol = EXCLUDED.delivery_protocol, doc_key = EXCLUDED.doc_key,
    version = EXCLUDED.version, cvm_code = EXCLUDED.cvm_code, category = EXCLUDED.category,
    doc_type = EXCLUDED.doc_type, kind = EXCLUDED.kind, subject = EXCLUDED.subject,
    ref_date = EXCLUDED.ref_date, delivered_at = EXCLUDED.delivered_at,
    presentation = EXCLUDED.presentation, link = EXCLUDED.link
WHERE (ipe_document.delivery_protocol, ipe_document.doc_key, ipe_document.version,
       ipe_document.cvm_code, ipe_document.category, ipe_document.doc_type, ipe_document.kind,
       ipe_document.subject, ipe_document.ref_date, ipe_document.delivered_at,
       ipe_document.presentation, ipe_document.link)
      IS DISTINCT FROM
      (EXCLUDED.delivery_protocol, EXCLUDED.doc_key, EXCLUDED.version, EXCLUDED.cvm_code,
       EXCLUDED.category, EXCLUDED.doc_type, EXCLUDED.kind, EXCLUDED.subject, EXCLUDED.ref_date,
       EXCLUDED.delivered_at, EXCLUDED.presentation, EXCLUDED.link)
"""
# sha256, download_status, pages and useful_chars are not in the SET list on purpose:
# reloading the catalog must never reset the work of F2-02 and F2-03.


@dataclass
class LoadStats:
    read: int = 0
    useful: int = 0
    rejected: int = 0
    duplicates: int = 0  # same numSequencia seen again (files overlap)
    outside_universe: int = 0  # company without any DFP document
    written: int = 0  # inserted or changed; 0 on a second identical run


def universe_codes(conn: psycopg.Connection) -> set[int]:
    """Companies we can answer about: those with at least one DFP document (decision 18)."""
    return {
        code for (code,) in conn.execute("SELECT DISTINCT cvm_code FROM dfp_document")
    }


def load_catalog(
    conn: psycopg.Connection, zip_paths: Iterable[Path], rejects_dir: Path
) -> LoadStats:
    """Upsert the useful documents of the given yearly ZIPs in one transaction."""
    universe = universe_codes(conn)
    stats = LoadStats()
    seen: set[int] = set()
    batch: list[dict[str, Any]] = []
    for zip_path in zip_paths:
        read = ReadStats()
        rejects = rejects_dir / f"{find_catalog_csv(zip_path)}.rejects.jsonl"
        for record in iter_records(
            iter_rows(zip_path, find_catalog_csv(zip_path)), read, rejects
        ):
            if record.cvm_code not in universe:
                stats.outside_universe += 1
            elif record.sequence_no in seen:
                stats.duplicates += 1
            else:
                seen.add(record.sequence_no)
                batch.append(
                    record.model_dump()
                    | {"sequence_no": record.sequence_no, "doc_key": record.doc_key}
                )
        stats.read += read.read
        stats.useful += read.useful
        stats.rejected += read.rejected
    with conn.transaction(), conn.cursor() as cursor:
        for params in batch:
            cursor.execute(UPSERT_DOCUMENT, params)
            stats.written += cursor.rowcount
    return stats


def main(years: tuple[int, ...] = (2024, 2025, 2026)) -> None:
    from dupla_entrada.config import settings
    from dupla_entrada.db.conn import get_conn

    zips = [Path(f"data/downloads/ipe_cia_aberta_{year}.zip") for year in years]
    with get_conn(settings.database_url) as conn:
        stats = load_catalog(conn, zips, Path("data/rejects"))
    print(
        f"read={stats.read} useful={stats.useful} rejected={stats.rejected} "
        f"outside_universe={stats.outside_universe} duplicates={stats.duplicates} "
        f"written={stats.written}  (Fonte: CVM)"
    )


if __name__ == "__main__":
    main()
