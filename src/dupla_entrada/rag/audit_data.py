"""Read the audit reports from the DFP `parecer` CSV and build the word vocabulary (card F2-04).

Source of the data: CVM ("Fonte: CVM").
"""

import csv
import io
import json
import subprocess
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from dupla_entrada.rag.audit_text import Vocabulary, reassemble, word_counts
from dupla_entrada.rag.extract import extract_pages

ENCODING = "latin-1"
DELIMITER = ";"

# RN-21: index these three kinds, never the directors' declarations (boilerplate).
KIND_BY_TYPE = {
    "Relatório do Auditor Independente": "auditor_report",
    "Relatório Resumido do Comitê de Auditoria (estatutário, previsto em regulamentação específica da CVM)": "audit_committee",
    "Parecer ou Relatório Resumido, se houver, do Comitê de Auditoria (estatutário ou não)": "audit_committee",
    "Parecer do Conselho Fiscal ou Órgão Equivalente": "fiscal_council",
}

OPINION_BY_SOURCE = {
    "Sem Ressalva": "unqualified",
    "Com Ressalva": "qualified",
    "Negativa de Opinião": "disclaimer",
    "Adverso": "adverse",
}


@dataclass(frozen=True)
class AuditReport:
    cnpj: str
    ref_date: str
    version: int
    kind: str  # auditor_report | audit_committee | fiscal_council
    opinion_type: str | None  # from TP_RELAT_AUD, only for the auditor's report
    text: str  # fragments joined, still raw


def read_reports(
    zip_path: Path, csv_name: str = "dfp_cia_aberta_parecer_2025.csv"
) -> list[AuditReport]:
    """Current version only (highest `VERSAO` per company and reference date)."""
    groups: dict[tuple[str, str, int, str], list[tuple[int, str]]] = defaultdict(list)
    opinion: dict[tuple[str, str, int, str], str | None] = {}
    with zipfile.ZipFile(zip_path) as z, z.open(csv_name) as raw:
        for row in csv.DictReader(
            io.TextIOWrapper(raw, encoding=ENCODING), delimiter=DELIMITER
        ):
            kind = KIND_BY_TYPE.get(row["TP_PARECER_DECL"])
            if kind is None:
                continue
            key = (row["CNPJ_CIA"], row["DT_REFER"], int(row["VERSAO"]), kind)
            groups[key].append(
                (int(row["NUM_ITEM_PARECER_DECL"]), row["TXT_PARECER_DECL"])
            )
            opinion[key] = (
                OPINION_BY_SOURCE.get(row["TP_RELAT_AUD"])
                if kind == "auditor_report"
                else None
            )
    latest: dict[tuple[str, str, str], int] = {}
    for cnpj, ref, version, kind in groups:
        latest[(cnpj, ref, kind)] = max(version, latest.get((cnpj, ref, kind), 0))
    return [
        AuditReport(
            cnpj,
            ref,
            version,
            kind,
            opinion[(cnpj, ref, version, kind)],
            reassemble(frags),
        )
        for (cnpj, ref, version, kind), frags in sorted(groups.items())
        if version == latest[(cnpj, ref, kind)]
    ]


# ---------------------------------------------------------------------------
# Vocabulary from the IPE PDFs already downloaded (no new download)
# ---------------------------------------------------------------------------


def _count_pdf(pdf: Path) -> Counter[str]:
    try:
        return word_counts(extract_pages(pdf, layout=True))
    except (
        subprocess.SubprocessError,
        OSError,
    ):  # a broken PDF just contributes nothing
        return Counter()


def build_vocabulary(
    pdfs: list[Path], min_count: int = 5, workers: int = 16
) -> Vocabulary:
    total: Counter[str] = Counter()
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for counts in pool.map(_count_pdf, pdfs, chunksize=8):
            total.update(counts)
    return Vocabulary.from_counts({w: n for w, n in total.items() if n >= min_count})


def save_vocabulary(vocab: Vocabulary, path: Path) -> None:
    path.write_text(
        json.dumps(dict(vocab.counts), ensure_ascii=False), encoding="utf-8"
    )


def load_vocabulary(path: Path) -> Vocabulary:
    return Vocabulary.from_counts(json.loads(path.read_text(encoding="utf-8")))
