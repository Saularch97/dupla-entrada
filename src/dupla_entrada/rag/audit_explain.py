"""RAG only to explain a modified opinion, citing the passage (card F2-11, E5).

The CLASS of the opinion is never found here: it comes from SQL (`v_current_audit_opinion`). This
module answers "why?" for a qualified, disclaimer or adverse opinion: hybrid search restricted to
that company's auditor report of that fiscal year, reranked, top passages with their chunk id
and section. Used by the `get_audit_report` tool when asked to explain. Source: CVM ("Fonte: CVM").
"""

from datetime import date

import psycopg

from dupla_entrada.rag.audit_load import AUDITOR_TYPE
from dupla_entrada.rag.embed import Embedder
from dupla_entrada.rag.filters import Filters
from dupla_entrada.rag.hybrid import hybrid_search_sql
from dupla_entrada.rag.rerank import Reranker
from dupla_entrada.tools.schemas import Passage

QUERY = "Qual o motivo da ressalva ou da abstenção de opinião do auditor? Base para a opinião."
CANDIDATES = 20
BASIS = ("basis_for_opinion",)  # the section where the auditor states the reason


def explain_opinion(
    conn: psycopg.Connection,
    embedder: Embedder,
    reranker: Reranker,
    cvm_code: int,
    ref_date: date,
    top: int = 3,
) -> list[Passage]:
    vector = embedder.encode([QUERY], "query")[0]
    candidates: list = []
    # The reason lives in "Base para opinião com ressalva". Search only there; a report whose
    # layout the sectioner did not understand has no such section, so search the whole report.
    for sections in (BASIS, None):
        filters = Filters(
            cvm_code=cvm_code,
            category=AUDITOR_TYPE,
            ref_date_from=ref_date,
            ref_date_to=ref_date,
            sections=sections,
        )
        candidates = hybrid_search_sql(conn, QUERY, vector, filters, CANDIDATES)
        if candidates:
            break
    return [
        Passage(
            chunk_id=r.result.chunk_id,
            origin=r.result.origin,
            section=r.result.ref,
            text=r.result.text,
            score=r.score,
        )
        for r in reranker.rerank(QUERY, candidates, top)
    ]
