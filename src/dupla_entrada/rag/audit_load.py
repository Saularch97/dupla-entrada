"""Load the audit reports into Postgres: SQL rows for the opinion class and chunks for the text
(card F2-11, RN-21). Idempotent: running twice changes nothing.

* `audit_report` gets every row of the DFP `parecer` file (the class comes from `TP_RELAT_AUD`).
* `chunk` gets the auditor's report, the audit committee summary and the fiscal council opinion,
  cleaned (F2-04), cut by section, with `opinion_type` as filterable metadata. The directors'
  declarations are in `audit_report` but never in `chunk`.

The file has no `CD_CVM`, only the CNPJ: it is mapped through (CNPJ, reference date) of the DFP
documents already loaded, and a row that cannot be mapped is counted and reported, never dropped
silently. Source of the data: CVM ("Fonte: CVM").
"""

import csv
import io
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import psycopg

from dupla_entrada.rag.audit_data import (
    DELIMITER,
    ENCODING,
    KIND_BY_TYPE,
    OPINION_BY_SOURCE,
    read_reports,
)
from dupla_entrada.rag.audit_text import Vocabulary, clean_text, sectionize
from dupla_entrada.rag.chunking import (
    Chunk,
    ChunkMeta,
    Tokenizer,
    build_chunks,
    by_section,
)

CSV_NAME = "dfp_cia_aberta_parecer_2025.csv"
AUDITOR_TYPE = "Relatório do Auditor Independente"
CEILING = 480
OVERLAP = 75
CATEGORY_BY_KIND = {
    "auditor_report": AUDITOR_TYPE,
    "audit_committee": "Relatório do Comitê de Auditoria",
    "fiscal_council": "Parecer do Conselho Fiscal",
}

KeyMap = dict[
    tuple[str, date], tuple[int, str]
]  # (cnpj, ref_date) -> (cvm_code, legal_name)

MAP_SQL = """
SELECT co.cnpj, d.ref_date, min(d.cvm_code), min(co.legal_name), count(DISTINCT d.cvm_code)
FROM dfp_document d JOIN company co USING (cvm_code)
GROUP BY co.cnpj, d.ref_date"""


def company_map(conn: psycopg.Connection) -> KeyMap:
    """Only unambiguous keys: a (CNPJ, date) that belongs to two companies is left out."""
    return {
        (cnpj, ref): (cvm, name)
        for cnpj, ref, cvm, name, n in conn.execute(MAP_SQL).fetchall()
        if n == 1
    }


@dataclass(frozen=True)
class SourceRow:
    cnpj: str
    ref_date: date
    version: int
    report_type: str
    item_no: int
    opinion: str | None
    text: str


def read_rows(zip_path: Path) -> list[SourceRow]:
    rows = []
    with zipfile.ZipFile(zip_path) as z, z.open(CSV_NAME) as raw:
        for r in csv.DictReader(
            io.TextIOWrapper(raw, encoding=ENCODING), delimiter=DELIMITER
        ):
            report_type = r["TP_PARECER_DECL"]
            opinion = (
                OPINION_BY_SOURCE.get(r["TP_RELAT_AUD"])
                if KIND_BY_TYPE.get(report_type) == "auditor_report"
                else None
            )
            rows.append(
                SourceRow(
                    r["CNPJ_CIA"],
                    date.fromisoformat(r["DT_REFER"]),
                    int(r["VERSAO"]),
                    report_type,
                    int(r["NUM_ITEM_PARECER_DECL"]),
                    opinion,
                    r["TXT_PARECER_DECL"],
                )
            )
    return rows


UPSERT = """
INSERT INTO audit_report (cvm_code, ref_date, version, report_type, item_no, audit_opinion_type, text)
VALUES (%s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (cvm_code, ref_date, version, report_type, item_no)
DO UPDATE SET audit_opinion_type = EXCLUDED.audit_opinion_type, text = EXCLUDED.text"""


def load_rows(conn: psycopg.Connection, rows: list[SourceRow]) -> tuple[int, int]:
    """Upsert the mappable rows. Returns (loaded, unmapped)."""
    keys = company_map(conn)
    mapped = [(keys.get((r.cnpj, r.ref_date)), r) for r in rows]
    data = [
        (m[0], r.ref_date, r.version, r.report_type, r.item_no, r.opinion, r.text)
        for m, r in mapped
        if m is not None
    ]
    with conn.cursor() as cur:
        cur.executemany(UPSERT, data)
    conn.commit()
    return len(data), len(rows) - len(data)


def audit_chunks(
    conn: psycopg.Connection, zip_path: Path, vocab: Vocabulary, tok: Tokenizer
) -> list[Chunk]:
    """Chunks of the current auditor / committee / fiscal council reports, one origin each."""
    keys = company_map(conn)
    chunks: list[Chunk] = []
    for report in read_reports(zip_path):
        key = (report.cnpj, date.fromisoformat(report.ref_date))
        if key not in keys:
            continue
        cvm_code, name = keys[key]
        # sections are found on the raw text (headings glued to the next word), then cleaned
        sections, _ = sectionize(report.text)
        pieces = by_section(
            [(s.name, clean_text(s.text, vocab)) for s in sections],
            CEILING,
            OVERLAP,
            tok,
        )
        meta = ChunkMeta(
            cvm_code=cvm_code,
            company=name,
            category=CATEGORY_BY_KIND[report.kind],
            ref_date=key[1],
            delivered_at=None,
            version=report.version,
            link="",
            doc_type=report.kind,
            opinion_type=report.opinion_type,
        )
        origin = f"audit:{cvm_code}:{report.ref_date}:{report.kind}"
        chunks += build_chunks(origin, pieces, meta, tok)
    return chunks
