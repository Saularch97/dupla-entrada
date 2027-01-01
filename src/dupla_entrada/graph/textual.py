"""The textual branch as a SUBGRAPH with its own state (card F3-05, RN-24, RN-25).

    retrieve (hybrid, company filter) -> rerank (cross-encoder, top 5) -> audit (SQL class, when asked)
    -> grade_evidence (enough evidence? else the answer will be "inconclusivo")

Why a subgraph: it has private keys (`candidates`, `reranked`: 20 chunks of text each) that must not
bloat the parent state, it can be run and tested alone, and the main graph sees it as one node whose
only outputs are `evidence` and `evidence_ok`. State holds plain dicts (JSON-serialisable for the
checkpointer), never dataclasses.
"""

import re
from collections.abc import Callable
from dataclasses import asdict
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from dupla_entrada.rag.generate import MIN_SCORE, TOP_EVIDENCE, build_evidence
from dupla_entrada.rag.hybrid import Result
from dupla_entrada.rag.rerank import Reranked
from dupla_entrada.verify.injection import looks_like_injection

AUDIT_WORDS = re.compile(
    r"\b(auditor\w*|parecer|ressalva\w*|opini[aã]o)\b", re.IGNORECASE
)
OPINION_PT = {
    "unqualified": "SEM RESSALVA (opinião não modificada)",
    "qualified": "COM RESSALVA",
    "disclaimer": "NEGATIVA DE OPINIÃO (abstenção)",
    "adverse": "OPINIÃO ADVERSA",
}


class TextState(TypedDict, total=False):
    # shared with the parent graph
    question: str
    entities: list[dict]
    fiscal_years: list[int]
    evidence: list[dict]
    evidence_ok: bool
    # private to the subgraph
    candidates: list[dict]
    reranked: list[dict]
    audit_facts: list[dict]


def audit_requested(question: str) -> bool:
    return bool(AUDIT_WORDS.search(question))


def grade(
    reranked: list[dict], audit_facts: list[dict], min_score: float = MIN_SCORE
) -> bool:
    """Sufficient when the best passage clears the calibrated threshold, or SQL gave the audit class."""
    return bool(audit_facts) or bool(reranked and reranked[0]["score"] >= min_score)


def build_evidence_dicts(
    reranked: list[dict], audit_facts: list[dict], top: int = TOP_EVIDENCE
) -> list[dict]:
    """Audit facts first (they are exact), then passages; numbered from 1 for citation."""
    reranked = [r for r in reranked if not looks_like_injection(r["text"])]  # F3-12
    wrapped = [
        Reranked(
            Result(r["chunk_id"], 0.0, r["origin"], r["ref"], r["text"], r["metadata"]),
            r["score"],
            r["prior_rank"],
        )
        for r in reranked
    ]
    passages = build_evidence(wrapped, top)
    items = [dict(a) for a in audit_facts] + [
        {
            "chunk_id": e.chunk_id,
            "text": e.text,
            "link": e.link,
            "label": e.label,
            "category": r["metadata"].get("category"),
            "ref_date": r["metadata"].get("ref_date"),
            "delivered_at": r["metadata"].get("delivered_at"),
        }
        for e, r in zip(passages, reranked, strict=False)
    ]
    return [{"n": i, **item} for i, item in enumerate(items, start=1)]


def audit_fact(report: dict) -> dict:
    """Turn a `get_audit_report` result into one citable fact."""
    year = report["ref_date"][:4]
    text = f"O parecer do auditor independente sobre as demonstrações de {year} é: {OPINION_PT[report['opinion']]}."
    if report["passages"]:
        text += " Trecho da base para a opinião: " + report["passages"][0]["text"][:600]
    return {
        "chunk_id": f"audit:{report['cvm_code']}:{year}",
        "text": text,
        "link": "",
        "label": f"Parecer do auditor - {report['company_name']} - {year} (dados da CVM)",
    }


def textual_subgraph(
    find_candidates: Callable[[str, list[int]], list[Result]],
    rerank: Callable[[str, list[Result]], list[Reranked]],
    audit: Callable[[int, int], dict] | None = None,
    min_score: float = MIN_SCORE,
) -> CompiledStateGraph:
    """`find_candidates(question, cvm_codes)`, `rerank(question, candidates)` and `audit(cvm_code, year)`
    are injected, so the subgraph runs in tests without a database or an API key."""

    def retrieve(state: TextState) -> dict:
        codes = [e["cvm_code"] for e in state.get("entities", [])]
        found = find_candidates(state["question"], codes)
        return {"candidates": [asdict(r) for r in found]}

    def rerank_node(state: TextState) -> dict:
        candidates = [Result(**c) for c in state["candidates"]]
        ranked = rerank(state["question"], candidates) if candidates else []
        return {
            "reranked": [
                {**asdict(r.result), "score": r.score, "prior_rank": r.prior_rank}
                for r in ranked
            ]
        }

    def audit_node(state: TextState) -> dict:
        if audit is None or not audit_requested(state["question"]):
            return {"audit_facts": []}
        facts = []
        for entity in state.get("entities", []):
            for year in state.get("fiscal_years") or []:
                report = audit(entity["cvm_code"], year)
                if "error" not in report:
                    facts.append(audit_fact(report))
        return {"audit_facts": facts}

    def grade_evidence(state: TextState) -> dict:
        ranked, facts = state.get("reranked", []), state.get("audit_facts", [])
        ok = grade(ranked, facts, min_score)
        return {
            "evidence": build_evidence_dicts(ranked, facts) if ok else [],
            "evidence_ok": ok,
        }

    g = StateGraph(TextState)
    g.add_node("retrieve", retrieve)
    g.add_node("rerank", rerank_node)
    g.add_node("audit", audit_node)
    g.add_node("grade_evidence", grade_evidence)
    g.add_edge(START, "retrieve")
    g.add_edge("retrieve", "rerank")
    g.add_edge("rerank", "audit")
    g.add_edge("audit", "grade_evidence")
    g.add_edge("grade_evidence", END)
    return g.compile()


def db_textual_subgraph(database_url: str, embedder, reranker) -> CompiledStateGraph:
    """The subgraph wired to the real database, embedder and reranker."""
    import psycopg

    from dupla_entrada.rag.hybrid import configure_session
    from dupla_entrada.rag.search import candidates_for_companies
    from dupla_entrada.tools.core import get_audit_report

    def find(question: str, codes: list[int]) -> list[Result]:
        with psycopg.connect(database_url) as conn:
            configure_session(conn)
            return candidates_for_companies(conn, embedder, question, codes)

    def audit(cvm_code: int, year: int) -> dict:
        with psycopg.connect(database_url) as conn:
            return get_audit_report(conn, cvm_code, year)

    return textual_subgraph(
        find, lambda q, c: reranker.rerank(q, c, TOP_EVIDENCE), audit
    )
