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
from datetime import date
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from dupla_entrada.graph.change import (
    RESULTS_CATEGORY,
    asks_about_the_year,
    next_quarter_end,
    usable_for_year,
)
from dupla_entrada.rag.generate import MIN_SCORE, TOP_EVIDENCE, build_evidence
from dupla_entrada.rag.hybrid import Result
from dupla_entrada.rag.rerank import Reranked
from dupla_entrada.verify.injection import looks_like_injection

AUDIT_WORDS = re.compile(
    r"\b(auditor\w*|parecer|ressalva\w*|opini[aã]o)\b", re.IGNORECASE
)
_DEBT = re.compile(r"\bd[ií]vidas?\b|\bendividamento\b", re.IGNORECASE)
_ALIKE = 300  # letters and digits compared to call two passages the same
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


# to look for the reason of a change: that step only copies sentences, so more text does not hurt
CHANGE_EVIDENCE = 10


def passages_for(question: str) -> int:
    return CHANGE_EVIDENCE if asks_about_the_year(question) else TOP_EVIDENCE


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
            "cvm_code": r["metadata"].get("cvm_code"),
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


def search_text(question: str, companies: list[str], years: list[int]) -> str:
    """What to search for. Filings have a section on debt, but a question about its change scored below
    the threshold (decision 71): ask for that section in the words the filings use."""
    if not (asks_about_the_year(question) and _DEBT.search(question)):
        return question
    of = f" da {' e da '.join(companies)}" if companies else ""
    when = f" em {' e '.join(map(str, years))}" if years else ""
    return (
        f"Endividamento{of}{when}: dívida bruta, empréstimos e financiamentos, "
        "debêntures, captações e amortizações no ano"
    )


def annual_candidates(
    found: list[Result], annual: list[Result], year_ends: set[date]
) -> list[Result]:
    """Both searches without duplicates, minus what cannot explain the year: a quarter's passage
    would take one of the 5 places and be withheld later. The same filing can be stored twice
    (two deliveries), so passages that start alike count once. The texts stay as stored."""
    unique = {r.chunk_id: r for r in [*found, *annual]}
    rows = [{**r.metadata, "id": r.chunk_id, "text": r.text} for r in unique.values()]
    # after the filter, so that a quarter's copy never replaces the annual one
    alike: dict[tuple, Result] = {}
    for row in usable_for_year(rows, year_ends):
        start = re.sub(r"\W+", "", row["text"])[:_ALIKE].lower()
        alike.setdefault((row.get("cvm_code"), start), unique[row["id"]])
    return list(alike.values())


def textual_subgraph(
    find_candidates: Callable[[str, list[int]], list[Result]],
    rerank: Callable[[str, list[Result]], list[Reranked]],
    audit: Callable[[int, int], dict] | None = None,
    min_score: float = MIN_SCORE,
    find_annual: Callable[[str, list[int], list[int]], tuple[list[Result], set[date]]]
    | None = None,
) -> CompiledStateGraph:
    """`find_annual(question, cvm_codes, years)` gives the annual results and the fiscal year ends;
    it is used only for a question about the change of a year. `find_candidates(question, cvm_codes)`, `rerank(question, candidates)` and `audit(cvm_code, year)`
    are injected, so the subgraph runs in tests without a database or an API key."""

    def text_of(state: TextState) -> str:
        names = [e["name"] for e in state.get("entities", []) if e.get("name")]
        return search_text(state["question"], names, state.get("fiscal_years") or [])

    def retrieve(state: TextState) -> dict:
        codes = [e["cvm_code"] for e in state.get("entities", [])]
        found = find_candidates(state["question"], codes)
        if find_annual is not None and codes and asks_about_the_year(state["question"]):
            years = state.get("fiscal_years") or []
            annual, year_ends = find_annual(text_of(state), codes, years)
            if year_ends:
                found = annual_candidates(found, annual, year_ends)
        return {"candidates": [asdict(r) for r in found]}

    def rerank_node(state: TextState) -> dict:
        candidates = [Result(**c) for c in state["candidates"]]
        ranked = rerank(text_of(state), candidates) if candidates else []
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
            "evidence": build_evidence_dicts(
                ranked, facts, passages_for(state["question"])
            )
            if ok
            else [],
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

    from dupla_entrada.rag.filters import Filters
    from dupla_entrada.rag.hybrid import configure_session
    from dupla_entrada.rag.search import candidates, candidates_for_companies
    from dupla_entrada.tools.core import get_audit_report, list_periods

    def find(question: str, codes: list[int]) -> list[Result]:
        with psycopg.connect(database_url) as conn:
            configure_session(conn)
            return candidates_for_companies(conn, embedder, question, codes)

    def find_annual(
        question: str, codes: list[int], years: list[int]
    ) -> tuple[list[Result], set[date]]:
        found: list[Result] = []
        all_ends: set[date] = set()
        with psycopg.connect(database_url) as conn:
            configure_session(conn)
            for code in codes:
                # the tool decorator returns a dict, {"error": ...} for an unknown company
                periods = list_periods(conn, code).get("periods", [])
                known = [date.fromisoformat(p["fiscal_year_end"]) for p in periods]
                # no year in the question: the latest one, as plan_metrics does
                ends = [e for e in known if e.year in years] if years else known[:1]
                for end in ends:
                    filters = Filters(
                        cvm_code=code,
                        category=RESULTS_CATEGORY,
                        ref_date_from=end,
                        ref_date_to=next_quarter_end(end),
                    )
                    found += candidates(conn, embedder, question, filters)
                all_ends.update(ends)
        return found, all_ends

    def audit(cvm_code: int, year: int) -> dict:
        with psycopg.connect(database_url) as conn:
            return get_audit_report(conn, cvm_code, year)

    return textual_subgraph(
        find,
        lambda q, c: reranker.rerank(q, c, CHANGE_EVIDENCE),
        audit,
        find_annual=find_annual,
    )
