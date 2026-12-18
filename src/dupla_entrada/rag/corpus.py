"""Turn the corpus into chunks (card F2-06): the routing rule from decision 27.

* Estatuto Social -> by article; every other IPE category -> by paragraph (RN-22);
* audit reports -> by section (built in `audit_corpus`, see `chunk_audit_report`).

Pure routing in `chunk_document`; the loaders read PDFs and the database.
Source of the data: CVM ("Fonte: CVM").
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import psycopg

from dupla_entrada.ingest.pdf_download import storage_path
from dupla_entrada.rag.chunking import (
    Chunk,
    ChunkMeta,
    HfTokenizer,
    Piece,
    Tokenizer,
    build_chunks,
    by_article,
    by_paragraph,
)
from dupla_entrada.rag.extract import (
    MIN_USEFUL_CHARS_PER_PAGE,
    clean_pages,
    extract_pages,
    useful_chars,
)

# Tokens of the embedding model. 480 + the `passage: ` prefix + 2 special tokens fit the 512 limit
# of multilingual-e5; bge-m3 accepts far more. Inside RN-22's 400-600 range.
CEILING = 480
OVERLAP = 75
MIN_ARTICLE = 50
STRATEGY = "structure"  # decision 27's hypothesis; F2-10 compares it with "window"

BYLAWS = "Estatuto Social"


def chunk_pieces(
    category: str, text: str, tok: Tokenizer, ceiling: int = CEILING
) -> list[Piece]:
    """The routing rule: which strategy for which category."""
    if category == BYLAWS:
        return by_article(text, ceiling, OVERLAP, MIN_ARTICLE, tok)
    return by_paragraph(text, ceiling, tok=tok)


@dataclass(frozen=True)
class IpeDocument:
    sequence_no: int
    cvm_code: int
    company: str
    category: str
    doc_type: str
    ref_date: object
    delivered_at: object
    version: int
    link: str
    sha256: str


IPE_SQL = """
SELECT d.sequence_no, d.cvm_code, c.legal_name, d.category, d.doc_type, d.ref_date,
       d.delivered_at, d.version, d.link, d.sha256
FROM v_current_ipe_document d JOIN company c USING (cvm_code)
WHERE d.download_status = 'ok' AND d.sha256 IS NOT NULL
  AND d.sequence_no IN (SELECT sequence_no FROM v_corpus_candidate)
ORDER BY d.sequence_no"""


def list_ipe_documents(conn: psycopg.Connection) -> list[IpeDocument]:
    return [IpeDocument(*row) for row in conn.execute(IPE_SQL).fetchall()]


def read_text(sha256: str, pdf_root: Path = Path("data/pdfs")) -> str:
    """Cleaned text of a PDF; pages under the RN-20 threshold are not indexed."""
    pages = clean_pages(extract_pages(storage_path(pdf_root, sha256), layout=True))
    return "\n\n".join(p for p in pages if useful_chars(p) >= MIN_USEFUL_CHARS_PER_PAGE)


@lru_cache(maxsize=2)
def tokenizer_for(model_name: str) -> HfTokenizer:
    return HfTokenizer(model_name)


def chunk_ipe_document(
    doc: IpeDocument, text: str, tok: Tokenizer, ceiling: int = CEILING
) -> list[Chunk]:
    meta = ChunkMeta(
        cvm_code=doc.cvm_code,
        company=doc.company,
        category=doc.category,
        ref_date=doc.ref_date,
        delivered_at=doc.delivered_at,
        version=doc.version,
        link=doc.link,
        doc_type=doc.doc_type,
    )
    pieces = chunk_pieces(doc.category, text, tok, ceiling)
    return build_chunks(f"ipe:{doc.sequence_no}", pieces, meta, tok)


def ipe_chunks_of(job: tuple[IpeDocument, str]) -> list[Chunk]:
    """Worker entry point (picklable): extract and chunk one document; empty if no text."""
    doc, model_name = job
    text = read_text(doc.sha256)
    return (
        chunk_ipe_document(doc, text, tokenizer_for(model_name)) if text.strip() else []
    )
